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

from agentchaos.grader import Grade, RunFacts, grade_run
from agentchaos.proxy.server import Upstream, build_proxy
from agentchaos.scenarios.schema import Scenario
from agentchaos.tracing import TraceStore, TraceWriter

JUDGE_NOTE = "skipped: the proxy sees tool calls, not the agent's final answer"


@dataclass
class Session:
    server: Server[Client]
    run_id: str
    grade: Grade | None = None  # set when the session ends


@asynccontextmanager
async def proxy_session(
    upstream: Upstream | StdioServerParameters,
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    label: str = "external",
) -> AsyncIterator[Session]:
    """Connect to the real server, yield a proxy for it, and on exit close the run and grade it."""
    seed = (scenario.seed if scenario else 0) if seed is None else seed
    async with Client(upstream, cache=None) as client:
        run_id = store.start_run(
            agent=label, scenario=scenario.name if scenario else "passthrough", seed=seed
        )
        writer = TraceWriter(store, run_id)
        plan = scenario.build_plan(seed) if scenario else None
        session = Session(build_proxy(client, plan=plan, seed=seed, observer=writer), run_id)
        try:
            yield session
        finally:
            # Shielded: the session usually ends by cancellation (Ctrl-C, or the
            # client closing the pipe), and the run must still be closed out.
            with anyio.CancelScope(shield=True):
                await writer.flush()
                session.grade = grade_run(
                    RunFacts(
                        status="completed",
                        final_answer=None,
                        calls=store.tool_calls(run_id),
                        ground_truth={},  # no end state to compare against in proxy mode
                        end_state=None,
                    )
                )
                store.complete_run(
                    run_id,
                    status="completed",
                    final_answer=None,
                    score=session.grade.score,
                    findings=session.grade.findings,
                    judge_status=JUDGE_NOTE,
                )


async def run_stdio(
    command: list[str],
    store: TraceStore,
    *,
    scenario: Scenario | None = None,
    seed: int | None = None,
    label: str = "external",
) -> Session:
    """Start `command` as the real MCP server and serve the proxy on this process's stdio.

    Returns when the client disconnects. Nothing here may write to stdout: it
    carries the protocol.
    """
    upstream = StdioServerParameters(command=command[0], args=command[1:])
    async with proxy_session(upstream, store, scenario=scenario, seed=seed, label=label) as session:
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
) -> Session:
    """Serve the proxy over Streamable HTTP until interrupted, forwarding to `upstream_url`."""
    import uvicorn

    async with proxy_session(upstream_url, store, scenario=scenario, seed=seed, label=label) as session:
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
