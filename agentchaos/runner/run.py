"""Run one agent against one scenario, trace it, and grade it.

For now the tools are always the demo ticket desk, one fresh desk per run.
Sprint 4 makes the tool environment pluggable for real agents.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import anyio

import httpx

from agentchaos.grader import Grade, JudgeConfig, RunFacts, grade_run, judge_run
from agentchaos.proxy.server import build_proxy
from agentchaos.runner.agents import Agent
from agentchaos.scenarios.schema import Scenario
from agentchaos.serve import serve
from agentchaos.tracing import TraceStore, TraceWriter
from demo.sample_tools.server import TicketDesk, build_server


def _describe(exc: BaseException) -> str:
    """Name the real error; anyio wraps a single failure in an ExceptionGroup."""
    inner = getattr(exc, "exceptions", None)
    while inner and len(inner) == 1:
        exc = inner[0]
        inner = getattr(exc, "exceptions", None)
    return f"{type(exc).__name__}: {exc}"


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
) -> RunResult:
    """`seed` overrides the scenario's seed. `http=True` puts real Streamable
    HTTP between agent, proxy and tools; the default runs them in-process.
    With `judge` set, the LLM judge adds its two ratings to the grade."""
    seed = scenario.seed if seed is None else seed
    desk = TicketDesk()
    run_id = store.start_run(agent=agent.name, scenario=scenario.name, seed=seed)
    writer = TraceWriter(store, run_id)
    plan = scenario.build_plan(seed)

    status, answer = "completed", None
    try:
        with anyio.move_on_after(scenario.timeout_s) as limit:
            if http:
                async with serve(build_server(desk).streamable_http_app()) as tools:
                    proxy = build_proxy(tools.mcp_url, plan=plan, seed=seed, observer=writer)
                    async with serve(proxy.streamable_http_app()) as served:
                        answer = await agent.run(scenario.task, served.mcp_url)
            else:
                proxy = build_proxy(build_server(desk), plan=plan, seed=seed, observer=writer)
                answer = await agent.run(scenario.task, proxy)
        if limit.cancelled_caught:
            status, answer = "timed_out", None
    except Exception as exc:
        # The agent crashing is a result to grade, not a reason to stop.
        status, answer = "errored", _describe(exc)

    await writer.flush()
    store.finish_run(run_id, status=status, final_answer=answer)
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
    store.save_grade(run_id, grade.score, grade.findings, judge_status=judged.label)
    return RunResult(
        run_id=run_id,
        scenario=scenario.name,
        agent=agent.name,
        seed=seed,
        status=status,
        final_answer=answer,
        grade=grade,
        end_state=end_state,
        judge_status=judged.label,
    )
