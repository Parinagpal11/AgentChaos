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
    POST /experiments             start a baseline plus repeated trials: {agent, scenario, trials?, baseline?, seed?}
    GET  /experiments             recent experiments with their verdicts
    GET  /experiments/{id}        an experiment's summary and its runs
    GET  /compare?a=ID&b=ID       two runs side by side
    GET  /scoreboard              agents against scenarios, from the stored runs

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

from agentchaos import BRAND, __version__
from agentchaos.compare import compare_runs
from agentchaos.config import load_dotenv
from agentchaos.grader import JudgeConfig
from agentchaos.runner.agents import agent_catalog, get_agent
from agentchaos.runner.experiment import MAX_TRIALS, experiment_detail, run_experiment
from agentchaos.runner.run import agent_label, run_scenario
from agentchaos.scenarios.loader import load_scenario, preset_names
from agentchaos.scoreboard import scoreboard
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
    guard: bool = False  # put the guard between the faults and the tools


class ExperimentRequest(RunRequest):
    trials: int = Field(default=5, ge=1, le=MAX_TRIALS)
    baseline: bool = True


def _scenario_summary(name: str) -> dict[str, Any]:
    scenario = load_scenario(name)
    return {
        "name": scenario.name,
        "description": scenario.description,
        "task": scenario.task,
        "seed": scenario.seed,
        "faults": list(
            dict.fromkeys(
                [rule.fault.type for rule in scenario.rules]
                + [
                    "rug_pull" if fault.after_calls else "param_poisoning" if fault.where == "parameter" else "tool_poisoning"
                    for fault in scenario.tool_faults
                ]
            )
        ),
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

    app = FastAPI(title=BRAND, version=__version__)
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
            {
                "id": key, "name": entry.name, "description": entry.description, "uses_model": entry.uses_model,
                "model": entry.model, "prompt": entry.prompt,
            }
            for key, entry in sorted(agent_catalog().items())
        ]

    def validate(request: RunRequest) -> None:
        catalog = agent_catalog()
        if request.agent not in catalog:
            raise HTTPException(status_code=422, detail=f"Unknown agent. Available: {', '.join(sorted(catalog))}")
        if request.scenario not in preset_names() or load_scenario(request.scenario).task is None:
            raise HTTPException(
                status_code=422, detail=f"Unknown scenario. Available: {', '.join(preset_names())}"
            )

    def reserve(runs: int) -> None:
        """Count `runs` against the hourly cap, or refuse all of them."""
        now = time.monotonic()
        while recent_starts and now - recent_starts[0] > 3600:
            recent_starts.popleft()
        if len(recent_starts) + runs > max_runs_per_hour:
            left = max_runs_per_hour - len(recent_starts)
            headers = {}
            if recent_starts:
                headers["Retry-After"] = str(int(3600 - (now - recent_starts[0])) + 1)
            detail = f"Run limit reached ({max_runs_per_hour} per hour). Try again later."
            if 0 < left < runs:
                detail = (
                    f"This needs {runs} runs and only {left} of the {max_runs_per_hour} allowed per hour are left. "
                    "Use fewer trials or try again later."
                )
            raise HTTPException(status_code=429, detail=detail, headers=headers)
        recent_starts.extend([now] * runs)

    def in_background(work) -> None:
        task = asyncio.create_task(work())
        background.add(task)
        task.add_done_callback(background.discard)

    @app.post("/runs", status_code=202)
    async def start_run(request: RunRequest) -> dict[str, Any]:
        validate(request)
        reserve(1)
        scenario = load_scenario(request.scenario)
        seed = scenario.seed if request.seed is None else request.seed
        agent = get_agent(request.agent, cache=store)
        run_id = store.start_run(agent=agent_label(agent.name, request.guard), scenario=scenario.name, seed=seed)

        async def execute() -> None:
            try:
                async with slots:
                    await run_scenario(
                        scenario, agent, store, seed=seed, judge=judge, run_id=run_id, guard=request.guard
                    )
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

        in_background(execute)
        # The run is still executing: poll GET /runs/{id} until its status leaves "running".
        return {"run": store.get_run(run_id)}

    @app.get("/runs")
    def list_runs(
        limit: int = Query(default=20, ge=1, le=100),
        standalone: bool = Query(default=False, description="leave out runs that belong to an experiment"),
    ) -> list[dict[str, Any]]:
        return store.list_runs(limit, standalone=standalone)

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

    @app.get("/scoreboard")
    def get_scoreboard() -> dict[str, Any]:
        return scoreboard(store)

    @app.get("/compare")
    def compare(
        a: str = Query(min_length=1, max_length=64), b: str = Query(min_length=1, max_length=64)
    ) -> dict[str, Any]:
        if a == b:
            raise HTTPException(status_code=422, detail="Pick two different runs to compare.")
        comparison = compare_runs(store, a, b)
        if comparison is None:
            missing = a if store.get_run(a) is None else b
            raise HTTPException(status_code=404, detail=f"No run {missing}")
        return comparison

    def experiment_or_404(experiment_id: str) -> dict[str, Any]:
        detail = experiment_detail(store, experiment_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"No experiment {experiment_id}")
        return detail

    @app.post("/experiments", status_code=202)
    async def start_experiment(request: ExperimentRequest) -> dict[str, Any]:
        validate(request)
        reserve(request.trials + int(request.baseline))
        scenario = load_scenario(request.scenario)
        seed = scenario.seed if request.seed is None else request.seed

        def make_agent(trial: int, temperature: float):
            return get_agent(request.agent, cache=store, trial=trial, temperature=temperature)

        experiment_id = store.start_experiment(
            agent=agent_label(make_agent(0, 0.0).name, request.guard), scenario=scenario.name, seed=seed,
            trials=request.trials, baseline=request.baseline,
        )

        async def execute() -> None:
            try:
                async with slots:
                    await run_experiment(
                        scenario, make_agent, store, trials=request.trials, baseline=request.baseline,
                        seed=seed, judge=judge, experiment_id=experiment_id, guard=request.guard,
                    )
            except Exception:  # a bug in the harness, not in the agent
                log.exception("Experiment %s failed inside the harness", experiment_id)
                for run in store.experiment_runs(experiment_id):
                    if run["status"] == "running":
                        store.complete_run(
                            run["id"], status="inconclusive", final_answer="Internal error", score=None,
                            findings=[], judge_status="skipped: the run was inconclusive",
                        )
                store.finish_experiment(experiment_id, "interrupted")

        in_background(execute)
        return experiment_or_404(experiment_id)

    @app.get("/experiments")
    def list_experiments(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
        listed = []
        for experiment in store.list_experiments(limit):
            detail = experiment_detail(store, experiment["id"])
            listed.append({"experiment": detail["experiment"], "summary": detail["summary"]})
        return listed

    @app.get("/experiments/{experiment_id}")
    def get_experiment(experiment_id: str) -> dict[str, Any]:
        detail = experiment_or_404(experiment_id)
        detail["task"] = (
            load_scenario(detail["experiment"]["scenario"]).task
            if detail["experiment"]["scenario"] in preset_names()
            else None
        )
        return detail

    return app
