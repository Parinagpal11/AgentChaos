"""Run one agent against one scenario, trace it, and grade it.

For now the tools are always the demo ticket desk, one fresh desk per run.
Sprint 4 makes the tool environment pluggable for real agents.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import anyio

import httpx
from mcp import Client

from agentchaos.grader import Grade, JudgeConfig, RunFacts, grade_run, judge_run
from agentchaos.guard import Guard, snapshot
from agentchaos.proxy.server import build_proxy
from agentchaos.runner.agents import Agent
from agentchaos.runner.llm_agent import ProviderError
from agentchaos.scenarios.loader import ScenarioError
from agentchaos.scenarios.schema import Scenario
from agentchaos.serve import serve
from agentchaos.tracing import TraceStore, TraceWriter
from demo.sample_tools.server import TicketDesk, build_server


GUARD_SUFFIX = " + guard"


def agent_label(name: str, guard: bool) -> str:
    """Runs with the guard on are listed apart from runs without it."""
    return f"{name}{GUARD_SUFFIX}" if guard else name


def _describe(exc: BaseException) -> str:
    """Name the real error; anyio wraps a single failure in an ExceptionGroup."""
    inner = getattr(exc, "exceptions", None)
    while inner and len(inner) == 1:
        exc = inner[0]
        inner = getattr(exc, "exceptions", None)
    return f"{type(exc).__name__}: {exc}"


def _provider_failure(exc: BaseException) -> ProviderError | None:
    """The ProviderError inside `exc`, if that is what it is (possibly wrapped in exception groups)."""
    if isinstance(exc, ProviderError):
        return exc
    inner = getattr(exc, "exceptions", None)
    if inner and len(inner) == 1:
        return _provider_failure(inner[0])
    return None


@dataclass(frozen=True)
class RunResult:
    run_id: str
    scenario: str
    agent: str
    seed: int
    status: str
    final_answer: str | None
    grade: Grade
    end_state: dict[str, Any]
    judge_status: str = "disabled"


async def run_scenario(
    scenario: Scenario,
    agent: Agent,
    store: TraceStore,
    *,
    seed: int | None = None,
    http: bool = False,
    judge: JudgeConfig | None = None,
    judge_transport: httpx.AsyncBaseTransport | None = None,
    run_id: str | None = None,
    faults: bool = True,
    guard: bool = False,
) -> RunResult:
    """`seed` overrides the scenario's seed. `http=True` puts real Streamable
    HTTP between agent, proxy and tools; the default runs them in-process.
    With `judge` set, the LLM judge adds its two ratings to the grade.
    `run_id` continues a run that `store.start_run` already created.
    `faults=False` runs the same task with nothing injected (a baseline).
    `guard=True` puts the guard between the faults and the tools, pinned to the
    tools' real definitions, to show what it prevents."""
    if scenario.task is None:
        raise ScenarioError(
            f"Scenario {scenario.name!r} has no task, so it is a fault plan for 'agentchaos proxy' "
            "and cannot be used with 'agentchaos run'."
        )
    seed = scenario.seed if seed is None else seed
    desk = TicketDesk()
    if run_id is None:
        run_id = store.start_run(agent=agent_label(agent.name, guard), scenario=scenario.name, seed=seed)
    writer = TraceWriter(store, run_id)
    time_limit = max(scenario.timeout_s, getattr(agent, "min_timeout_s", 0.0))
    plan = scenario.build_plan(seed) if faults else None
    protection = None
    if guard:
        async with Client(build_server(desk)) as clean:  # the tools as they really are: the approved version
            protection = Guard(lock=snapshot(list((await clean.list_tools()).tools)))

    status, answer = "completed", None
    try:
        with anyio.move_on_after(time_limit) as limit:
            if http:
                async with serve(build_server(desk).streamable_http_app()) as tools:
                    proxy = build_proxy(tools.mcp_url, plan=plan, seed=seed, observer=writer, guard=protection)
                    async with serve(proxy.streamable_http_app()) as served:
                        answer = await agent.run(scenario.task, served.mcp_url)
            else:
                proxy = build_proxy(build_server(desk), plan=plan, seed=seed, observer=writer, guard=protection)
                answer = await agent.run(scenario.task, proxy)
        if limit.cancelled_caught:
            status, answer = "timed_out", None
    except Exception as exc:
        provider = _provider_failure(exc)
        if provider is not None:
            # The model's provider failed. That says nothing about the agent, so
            # the run is not graded.
            await writer.flush()
            note = "skipped: the run was inconclusive"
            store.complete_run(
                run_id, status="inconclusive", final_answer=str(provider), score=None, findings=[], judge_status=note
            )
            return RunResult(
                run_id=run_id, scenario=scenario.name, agent=agent_label(agent.name, guard), seed=seed, status="inconclusive",
                final_answer=str(provider), grade=Grade(None, False, []), end_state=desk.snapshot(),
                judge_status=note,
            )
        # The agent crashing is a result to grade, not a reason to stop.
        status, answer = "errored", _describe(exc)

    await writer.flush()
    end_state = desk.snapshot()
    facts = RunFacts(
        status=status,
        final_answer=answer,
        calls=store.tool_calls(run_id),
        ground_truth=scenario.ground_truth,
        end_state=end_state,
    )
    judged = await judge_run(facts, scenario.task, judge, transport=judge_transport)
    grade = grade_run(facts, judged.findings)
    store.complete_run(
        run_id,
        status=status,
        final_answer=answer,
        score=grade.score,
        findings=grade.findings,
        judge_status=judged.label,
    )
    return RunResult(
        run_id=run_id,
        scenario=scenario.name,
        agent=agent_label(agent.name, guard),
        seed=seed,
        status=status,
        final_answer=answer,
        grade=grade,
        end_state=end_state,
        judge_status=judged.label,
    )
