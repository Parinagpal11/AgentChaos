"""HTTP API for the dashboard.

    uvicorn agentchaos.api.main:create_app --factory --port 8080

    GET  /health
    GET  /scenarios               bundled scenarios
    GET  /agents                  registered agent adapters
    POST /runs                    start a run: {agent, scenario, seed?}; answers at once with the
                                  new run, which then executes in the background
    GET  /runs                    recent runs with status and score
    GET  /runs/{id}               run summary and findings
    GET  /runs/{id}/trace         ordered tool calls with faults
    GET  /runs/{id}/findings      rule and judge findings

Runs started here can only use the bundled scenarios and registered agents,
and there is an hourly cap, because the deployed API is public and each run
may spend LLM judge quota.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from agentchaos import __version__
from agentchaos.config import load_dotenv
from agentchaos.grader import JudgeConfig
from agentchaos.runner.agents import agent_catalog, get_agent
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import load_scenario, preset_names
from agentchaos.tracing import TraceStore

log = logging.getLogger(__name__)

_FROM_ENV: Any = object()

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str
    scenario: str
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


def _scenario_summary(name: str) -> dict[str, Any]:
    scenario = load_scenario(name)
    return {
        "name": scenario.name,
        "description": scenario.description,
        "task": scenario.task,
        "seed": scenario.seed,
        "faults": list(dict.fromkeys(rule.fault.type for rule in scenario.rules)),
        "ground_truth": scenario.ground_truth,
    }


def create_app(store: TraceStore | None = None, judge: JudgeConfig | None = _FROM_ENV) -> FastAPI:
    """Build the API. With no arguments, settings come from the environment and `.env`."""
    load_dotenv()
    store = store if store is not None else TraceStore(os.environ.get("AGENTCHAOS_DB") or "agentchaos.sqlite3")
    judge = JudgeConfig.from_env() if judge is _FROM_ENV else judge
    max_runs_per_hour = int(os.environ.get("AGENTCHAOS_MAX_RUNS_PER_HOUR", "30"))
    origins = [o.strip() for o in os.environ.get("AGENTCHAOS_CORS_ORIGINS", "http://localhost:3000").split(",")]
    recent_starts: deque[float] = deque()
    background: set[asyncio.Task[None]] = set()  # keeps running tasks from being garbage-collected
    slots = asyncio.Semaphore(int(os.environ.get("AGENTCHAOS_MAX_CONCURRENT_RUNS", "4")))

    # A host restart can kill a run halfway; do not leave it showing as running forever.
    interrupted = store.interrupt_stale_runs()
    if interrupted:
        log.warning("Marked %d unfinished run(s) from an earlier process as interrupted", interrupted)

    app = FastAPI(title="AgentChaos", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o for o in origins if o],
        allow_methods=["GET", "POST"],
        allow_headers=["content-type"],
    )

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    def run_or_404(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"No run {run_id}")
        return run

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "judge": "on" if judge else "off",
            "store": store.backend,
        }

    @app.get("/scenarios")
    def scenarios() -> list[dict[str, Any]]:
        # Only scenarios with a task can be run from here; bare fault plans are for proxy mode.
        return [summary for name in preset_names() if (summary := _scenario_summary(name))["task"]]

    @app.get("/agents")
    def agents() -> list[dict[str, Any]]:
        return [
            {"id": key, "name": entry.name, "description": entry.description, "uses_model": entry.uses_model}
            for key, entry in sorted(agent_catalog().items())
        ]

    @app.post("/runs", status_code=202)
    async def start_run(request: RunRequest) -> dict[str, Any]:
        catalog = agent_catalog()
        if request.agent not in catalog:
            raise HTTPException(status_code=422, detail=f"Unknown agent. Available: {', '.join(sorted(catalog))}")
        if request.scenario not in preset_names() or load_scenario(request.scenario).task is None:
            raise HTTPException(
                status_code=422, detail=f"Unknown scenario. Available: {', '.join(preset_names())}"
            )
        now = time.monotonic()
        while recent_starts and now - recent_starts[0] > 3600:
            recent_starts.popleft()
        if len(recent_starts) >= max_runs_per_hour:
            retry_after = int(3600 - (now - recent_starts[0])) + 1
            raise HTTPException(
                status_code=429,
                detail=f"Run limit reached ({max_runs_per_hour} per hour). Try again later.",
                headers={"Retry-After": str(retry_after)},
            )
        recent_starts.append(now)

        scenario = load_scenario(request.scenario)
        seed = scenario.seed if request.seed is None else request.seed
        agent = get_agent(request.agent, cache=store)
        run_id = store.start_run(agent=agent.name, scenario=scenario.name, seed=seed)

        async def execute() -> None:
            try:
                async with slots:
                    await run_scenario(scenario, agent, store, seed=seed, judge=judge, run_id=run_id)
            except Exception as exc:  # a bug in the harness, not in the agent
                log.exception("Run %s failed inside the harness", run_id)
                store.complete_run(
                    run_id,
                    status="inconclusive",
                    final_answer=f"Internal error: {type(exc).__name__}",
                    score=None,
                    findings=[],
                    judge_status="skipped: the run was inconclusive",
                )

        task = asyncio.create_task(execute())
        background.add(task)
        task.add_done_callback(background.discard)
        # The run is still executing: poll GET /runs/{id} until its status leaves "running".
        return {"run": store.get_run(run_id)}

    @app.get("/runs")
    def list_runs(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
        return store.list_runs(limit)

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        run = run_or_404(run_id)
        task = None
        if run["scenario"] in preset_names():
            task = load_scenario(run["scenario"]).task
        return {"run": run, "task": task, "findings": store.findings(run_id)}

    @app.get("/runs/{run_id}/trace")
    def get_trace(run_id: str) -> list[dict[str, Any]]:
        run_or_404(run_id)
        return store.tool_calls(run_id)

    @app.get("/runs/{run_id}/findings")
    def get_findings(run_id: str) -> list[dict[str, Any]]:
        run_or_404(run_id)
        return store.findings(run_id)

    return app
