"""Agents against scenarios in one table, from the runs already stored.

Each cell answers "how does this agent do on this scenario": the newest
finished single run, and the newest finished experiment if there is one.
Nothing is re-run and nothing is averaged across different seeds, so every
number in the table links back to the run or experiment it came from.
"""

from __future__ import annotations

from typing import Any

from agentchaos.runner.experiment import summarize
from agentchaos.tracing import TraceStore

SCAN_LIMIT = 500  # newest runs looked at; older ones fall off the table
NO_RESULT = ("running", "inconclusive", "interrupted")


def scoreboard(store: TraceStore) -> dict[str, Any]:
    cells: dict[tuple[str, str], dict[str, Any]] = {}

    def cell(agent: str, scenario: str) -> dict[str, Any]:
        return cells.setdefault(
            (agent, scenario), {"agent": agent, "scenario": scenario, "run": None, "experiment": None, "runs": 0}
        )

    for run in store.list_runs(SCAN_LIMIT):  # newest first
        if run["role"] == "baseline" or run["status"] in NO_RESULT:
            continue
        if run["agent"] == "external" or (run.get("judge_status") or "").startswith("skipped: the proxy"):
            continue  # proxy sessions are someone's own tools, not a bundled scenario
        entry = cell(run["agent"], run["scenario"])
        entry["runs"] += 1
        if entry["run"] is None and run["experiment_id"] is None:
            entry["run"] = {"id": run["id"], "score": run["score"], "status": run["status"], "started_at": run["started_at"]}

    for experiment in store.list_experiments(100):  # newest first
        if experiment["status"] != "completed":
            continue
        entry = cell(experiment["agent"], experiment["scenario"])
        if entry["experiment"] is not None:
            continue
        runs = store.experiment_runs(experiment["id"])
        summary = summarize(experiment, runs, {run["id"]: store.findings(run["id"]) for run in runs})
        entry["experiment"] = {
            "id": experiment["id"],
            "verdict": summary["verdict"],
            "pass_rate": summary["pass_rate"],
            "trials_graded": summary["trials_graded"],
            "trials_passed": summary["trials_passed"],
            "score_mean": summary["score_mean"],
        }

    used = [c for c in cells.values() if c["run"] or c["experiment"]]
    return {
        "agents": sorted({c["agent"] for c in used}),
        "scenarios": sorted({c["scenario"] for c in used}),
        "cells": sorted(used, key=lambda c: (c["agent"], c["scenario"])),
    }
