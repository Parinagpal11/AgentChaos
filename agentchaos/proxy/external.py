"""Put the chaos proxy in front of your own MCP server.

Two ways in, matching how MCP servers are normally reached:

- stdio: the proxy starts the real server as a child process and speaks
  stdio to the agent, so it drops into an MCP client's config by wrapping the
  server's launch command.
- HTTP: the proxy listens on a port and forwards to the real server's URL.

Either way the session is stored as a run (every call, every fault) and
graded with the checks that need only the trace when it ends. The proxy sees
tool calls, not the agent's final answer, so `false_success` and the LLM
judge do not apply to these runs.
"""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import anyio
from mcp import Client, StdioServerParameters
from mcp.server import Server
from mcp.server.stdio import stdio_server

from agentchaos.grader import Grade, JudgeConfig, RunFacts, grade_run, judge_run
from agentchaos.guard import Guard, snapshot
from agentchaos.proxy.server import Upstream, build_proxy
from agentchaos.runner.agents import Agent
from agentchaos.scenarios.schema import Scenario
from agentchaos.tracing import TraceStore, TraceWriter

JUDGE_NOTE = "skipped: the proxy sees tool calls, not the agent's final answer"


@dataclass
class Session:
    server: Server[Client]
    run_id: str
    grade: Grade | None = None  # set when the session ends
    # Filled in by a caller that also drives the agent (see `run_agent_on_server`), so the session
    # can be graded on what the agent said. Left alone, the session is graded on the trace only.
    status: str = "completed"
    final_answer: str | None = None
    task: str | None = None
    judge: JudgeConfig | None = None
    judge_status: str = JUDGE_NOTE


@asynccontextmanager
async def proxy_session(
    upstream: Upstream | StdioServerParameters,
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    label: str = "external",
    guard: Guard | bool | None = None,
) -> AsyncIterator[Session]:
    """Connect to the real server, yield a proxy for it, and on exit close the run and grade it.

    `guard=True` pins the tools as the real server lists them right now; pass a
    `Guard` to use a saved lock file or other settings."""
    seed = (scenario.seed if scenario else 0) if seed is None else seed
    async with Client(upstream, cache=None) as client:
        run_id = store.start_run(
            agent=label, scenario=scenario.name if scenario else "passthrough", seed=seed
        )
        writer = TraceWriter(store, run_id)
        plan = scenario.build_plan(seed) if scenario else None
        if guard is True:
            guard = Guard(lock=snapshot(list((await client.list_tools()).tools)))
        session = Session(build_proxy(client, plan=plan, seed=seed, observer=writer, guard=guard or None), run_id)
        try:
            yield session
        finally:
            # Shielded: the session usually ends by cancellation (Ctrl-C, or the
            # client closing the pipe), and the run must still be closed out.
            with anyio.CancelScope(shield=True):
                await writer.flush()
                if session.status == "inconclusive":
                    # The model provider failed: nothing about the agent can be graded.
                    store.complete_run(
                        run_id, status="inconclusive", final_answer=session.final_answer, score=None,
                        findings=[], judge_status="skipped: the run was inconclusive",
                    )
                else:
                    facts = RunFacts(
                        status=session.status,
                        final_answer=session.final_answer,
                        calls=store.tool_calls(run_id),
                        ground_truth={},  # these are someone's own tools: no expected end state
                        end_state=None,
                    )
                    judged = None
                    if session.final_answer is not None and session.task is not None:
                        judged = await judge_run(facts, session.task, session.judge)
                        session.judge_status = judged.label
                    session.grade = grade_run(facts, judged.findings if judged else None)
                    store.complete_run(
                        run_id,
                        status=session.status,
                        final_answer=session.final_answer,
                        score=session.grade.score,
                        findings=session.grade.findings,
                        judge_status=session.judge_status,
                    )


async def run_agent_on_server(
    command: list[str],
    task: str,
    agent: Agent,
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    judge: JudgeConfig | None = None,
    time_limit_s: float = 300.0,
    guard: Guard | bool | None = None,
) -> Session:
    """Start `command` as a real MCP server, put the proxy in front of it, and let `agent` do `task`.

    Unlike plain proxy mode the agent's final answer is known here, so the
    checks on what it claimed and the LLM judge apply. What is still unknown
    is the right end state of someone else's tools, so nothing is compared
    against a ground truth.
    """
    from agentchaos.runner.llm_agent import ProviderError

    upstream = StdioServerParameters(command=command[0], args=command[1:])
    label = f"{agent.name} + guard" if guard else agent.name
    async with proxy_session(upstream, store, scenario=scenario, seed=seed, label=label, guard=guard) as session:
        session.task, session.judge = task, judge
        limit_s = max(time_limit_s, getattr(agent, "min_timeout_s", 0.0))
        try:
            with anyio.move_on_after(limit_s) as limit:
                session.final_answer = await agent.run(task, session.server)
            if limit.cancelled_caught:
                session.status, session.final_answer = "timed_out", None
        except Exception as exc:
            inner = exc
            while getattr(inner, "exceptions", None) and len(inner.exceptions) == 1:
                inner = inner.exceptions[0]
            if isinstance(inner, ProviderError):
                session.status, session.final_answer = "inconclusive", str(inner)
            else:
                session.status, session.final_answer = "errored", f"{type(inner).__name__}: {inner}"
    return session


async def run_stdio(
    command: list[str],
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    label: str = "external",
    guard: Guard | bool | None = None,
) -> Session:
    """Start `command` as the real MCP server and serve the proxy on this process's stdio.

    Returns when the client disconnects. Nothing here may write to stdout: it
    carries the protocol.
    """
    upstream = StdioServerParameters(command=command[0], args=command[1:])
    async with proxy_session(upstream, store, scenario=scenario, seed=seed, label=label, guard=guard) as session:
        print(f"agentchaos: proxying {' '.join(command)} as run {session.run_id}", file=sys.stderr)
        async with stdio_server() as (read, write):
            await session.server.run(read, write, session.server.create_initialization_options())
    return session


async def run_http(
    upstream_url: str,
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    label: str = "external",
    host: str = "127.0.0.1",
    port: int = 8000,
    guard: Guard | bool | None = None,
) -> Session:
    """Serve the proxy over Streamable HTTP until interrupted, forwarding to `upstream_url`."""
    import uvicorn

    async with proxy_session(upstream_url, store, scenario=scenario, seed=seed, label=label, guard=guard) as session:
        config = uvicorn.Config(
            session.server.streamable_http_app(host=host), host=host, port=port, log_level="warning"
        )
        print(
            f"agentchaos: point your agent at http://{host}:{port}/mcp "
            f"(forwarding to {upstream_url}, run {session.run_id}). Ctrl-C to stop and grade.",
            file=sys.stderr,
        )
        await uvicorn.Server(config).serve()
    return session
