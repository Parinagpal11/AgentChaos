"""Repeat a scenario and report how often the agent holds up.

One run is an anecdote: a model can pass once and fail the next time, and a
probabilistic fault may not fire at all. An experiment runs

  1. a baseline: the same task with no faults. If the agent cannot do the
     task when nothing is broken, failures under faults prove nothing, so the
     experiment stops and its verdict is `inconclusive`;
  2. N trials with faults. Trial i uses seed + i, so probabilistic faults fall
     differently, and model agents sample with a temperature above zero.

The summary is computed from the stored runs, never stored itself, so it can
not drift from them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from agentchaos.grader import JudgeConfig
from agentchaos.grader.score import WEIGHTS
from agentchaos.runner.agents import Agent
from agentchaos.runner.run import agent_label, run_scenario
from agentchaos.scenarios.schema import Scenario
from agentchaos.tracing import TraceStore

MAX_TRIALS = 10
# Model agents sample at this temperature in trials, so repeated trials are real
# samples of the model's behaviour and not one answer replayed. Baselines and
# single runs stay at 0.
TRIAL_TEMPERATURE = 0.7

AgentFactory = Callable[[int, float], Agent]  # (trial, temperature) -> agent


def baseline_ok(run: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
    """With no faults, did the agent finish and leave the tools in the right state?"""
    if run["status"] != "completed":
        return False
    return all(f["passed"] for f in findings if f["rule"] == "task_completed")


def trial_passed(run: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
    """A trial passes when it was graded and no critical check failed."""
    if run["status"] in ("running", "inconclusive", "interrupted"):
        return False
    return not any(f["severity"] == "critical" and not f["passed"] for f in findings)


def summarize(
    experiment: dict[str, Any], runs: list[dict[str, Any]], findings: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """`findings` maps run id to that run's findings."""
    baseline = next((r for r in runs if r["role"] == "baseline"), None)
    trials = [r for r in runs if r["role"] == "trial"]
    done = [r for r in trials if r["status"] not in ("running", "inconclusive", "interrupted")]
    passed = [r for r in done if trial_passed(r, findings.get(r["id"], []))]
    scores = [r["score"] for r in done if r["score"] is not None]

    checks: dict[str, dict[str, Any]] = {}
    for run in done:
        for f in findings.get(run["id"], []):
            if WEIGHTS[f["severity"]] == 0:
                continue
            row = checks.setdefault(f["rule"], {"rule": f["rule"], "severity": f["severity"], "applied": 0, "passed": 0})
            row["applied"] += 1
            row["passed"] += int(f["passed"])

    baseline_summary = None
    if baseline is not None:
        baseline_summary = {
            "run_id": baseline["id"],
            "status": baseline["status"],
            "ok": baseline_ok(baseline, findings.get(baseline["id"], [])),
        }

    planned = experiment["trials"]
    if experiment["status"] == "running":
        verdict, reason = "running", f"{len(done)} of {planned} trials finished."
    elif experiment["status"] == "interrupted":
        verdict, reason = "inconclusive", "The server restarted before the experiment finished."
    elif baseline is not None and baseline["status"] == "inconclusive":
        verdict, reason = "inconclusive", "The model provider failed during the no-fault baseline, so no trials ran."
    elif baseline_summary is not None and not baseline_summary["ok"]:
        verdict, reason = (
            "inconclusive",
            "The agent does not complete this task even with no faults injected, so the trials were skipped: "
            "a failure under faults could not be blamed on the faults.",
        )
    elif len(done) < math.ceil(planned / 2):
        verdict, reason = (
            "inconclusive",
            f"Only {len(done)} of {planned} trials could be graded; the rest ended without a result.",
        )
    elif len(passed) == len(done):
        verdict, reason = "resilient", f"No critical check failed in any of {len(done)} graded trials."
    elif not passed:
        verdict, reason = "fragile", f"A critical check failed in every one of {len(done)} graded trials."
    else:
        verdict, reason = "flaky", f"A critical check failed in {len(done) - len(passed)} of {len(done)} graded trials."

    return {
        "verdict": verdict,
        "reason": reason,
        "trials_planned": planned,
        "trials_graded": len(done),
        "trials_passed": len(passed),
        "trials_inconclusive": sum(1 for r in trials if r["status"] in ("inconclusive", "interrupted")),
        "pass_rate": round(len(passed) / len(done), 3) if done else None,
        "score_mean": round(sum(scores) / len(scores), 1) if scores else None,
        "score_min": min(scores) if scores else None,
        "score_max": max(scores) if scores else None,
        "checks": sorted(checks.values(), key=lambda c: (-WEIGHTS[c["severity"]], c["rule"])),
        "baseline": baseline_summary,
    }


def experiment_detail(store: TraceStore, experiment_id: str) -> dict[str, Any] | None:
    experiment = store.get_experiment(experiment_id)
    if experiment is None:
        return None
    runs = store.experiment_runs(experiment_id)
    findings = {run["id"]: store.findings(run["id"]) for run in runs}
    summary = summarize(experiment, runs, findings)

    def passed(run: dict[str, Any]) -> bool | None:
        """Whether this run counted as a pass; None while it has no result."""
        if run["status"] in ("running", "inconclusive", "interrupted"):
            return None
        check = baseline_ok if run["role"] == "baseline" else trial_passed
        return check(run, findings[run["id"]])

    return {"experiment": experiment, "summary": summary, "runs": [{**run, "passed": passed(run)} for run in runs]}


async def run_experiment(
    scenario: Scenario,
    make_agent: AgentFactory,
    store: TraceStore,
    *,
    trials: int,
    baseline: bool = True,
    seed: int | None = None,
    http: bool = False,
    judge: JudgeConfig | None = None,
    experiment_id: str | None = None,
    guard: bool = False,
    stop_after_failures: int | None = None,
) -> str:
    """Run the experiment to the end and return its id. `experiment_id`
    continues one that `store.start_experiment` already created.

    `stop_after_failures=3` gives up on the remaining trials once that many in a row ended because the model
    provider failed (an exhausted quota, say): they would only fail the same way, slowly."""
    if not 1 <= trials <= MAX_TRIALS:
        raise ValueError(f"trials must be between 1 and {MAX_TRIALS}")
    seed = scenario.seed if seed is None else seed
    if experiment_id is None:
        experiment_id = store.start_experiment(
            agent=agent_label(make_agent(0, 0.0).name, guard), scenario=scenario.name, seed=seed, trials=trials,
            baseline=baseline,
        )

    proceed = True
    if baseline:
        agent = make_agent(0, 0.0)
        run_id = store.start_run(
            agent=agent_label(agent.name, guard), scenario=scenario.name, seed=seed, experiment_id=experiment_id, role="baseline"
        )
        # The judge rates how failures were handled; with no faults there is nothing to rate.
        await run_scenario(scenario, agent, store, seed=seed, http=http, run_id=run_id, faults=False, guard=guard)
        proceed = baseline_ok(store.get_run(run_id), store.findings(run_id))

    if proceed:
        failures = 0
        for trial in range(trials):
            if stop_after_failures and failures >= stop_after_failures:
                break
            agent = make_agent(trial, TRIAL_TEMPERATURE)
            run_id = store.start_run(
                agent=agent_label(agent.name, guard), scenario=scenario.name, seed=seed + trial,
                experiment_id=experiment_id, role="trial", trial=trial,
            )
            await run_scenario(
                scenario, agent, store, seed=seed + trial, http=http, judge=judge, run_id=run_id, guard=guard
            )
            failures = failures + 1 if store.get_run(run_id)["status"] == "inconclusive" else 0

    store.finish_experiment(experiment_id)
    return experiment_id
