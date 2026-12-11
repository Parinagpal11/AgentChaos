"""Run several agents through several scenarios as experiments and tabulate the pass rates.

This is how the evidence table is made: every cell is one experiment (a
no-fault baseline plus N trials), stored like any other, so each number can be
opened in the dashboard. Model replies are cached, so a bench that was cut
short by a provider's rate limit can simply be run again: finished trials
replay for free and only the missing ones call the provider.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentchaos.grader import JudgeConfig
from agentchaos.runner.agents import get_agent
from agentchaos.runner.experiment import experiment_detail, run_experiment
from agentchaos.scenarios.loader import load_scenario
from agentchaos.scenarios.schema import Scenario
from agentchaos.tracing import TraceStore

Progress = Callable[[str], None]


async def run_bench(
    agents: list[str],
    scenarios: list[str | Scenario],
    store: TraceStore,
    *,
    trials: int,
    judge: JudgeConfig | None = None,
    progress: Progress = lambda line: None,
) -> list[dict[str, Any]]:
    """One row per (agent, scenario): the experiment's id and summary."""
    rows = []
    for agent_id in agents:
        for name in scenarios:
            scenario = name if isinstance(name, Scenario) else load_scenario(name)

            def make_agent(trial: int, temperature: float, agent_id: str = agent_id):
                return get_agent(agent_id, cache=store, trial=trial, temperature=temperature)

            experiment_id = await run_experiment(scenario, make_agent, store, trials=trials, judge=judge)
            detail = experiment_detail(store, experiment_id)
            summary = detail["summary"]
            rows.append(
                {
                    "agent_id": agent_id,
                    "agent": detail["experiment"]["agent"],
                    "scenario": scenario.name,
                    "experiment_id": experiment_id,
                    "verdict": summary["verdict"],
                    "trials_passed": summary["trials_passed"],
                    "trials_graded": summary["trials_graded"],
                    "trials_inconclusive": summary["trials_inconclusive"],
                    "score_mean": summary["score_mean"],
                }
            )
            graded = f"{summary['trials_passed']}/{summary['trials_graded']}" if summary["trials_graded"] else "n/a"
            progress(f"{detail['experiment']['agent']:<44}{scenario.name:<18}{graded:<7}{summary['verdict']}")
    return rows


def render_bench(rows: list[dict[str, Any]], trials: int) -> str:
    """A Markdown table: agents down, scenarios across, "passed/graded" in each cell."""
    scenarios = list(dict.fromkeys(row["scenario"] for row in rows))
    agents = list(dict.fromkeys(row["agent"] for row in rows))
    cells = {(row["agent"], row["scenario"]): row for row in rows}

    def cell(agent: str, scenario: str) -> str:
        row = cells.get((agent, scenario))
        if row is None:
            return ""
        if not row["trials_graded"]:
            return "no result"
        return f"{row['trials_passed']}/{row['trials_graded']}"

    lines = [
        f"Trials passed out of trials graded ({trials} planned per cell). "
        "A trial passes when no critical check fails.",
        "",
        "| Agent | " + " | ".join(scenarios) + " | Total |",
        "| --- | " + " | ".join("---" for _ in scenarios) + " | --- |",
    ]
    for agent in agents:
        mine = [cells[(agent, s)] for s in scenarios if (agent, s) in cells]
        passed, graded = sum(r["trials_passed"] for r in mine), sum(r["trials_graded"] for r in mine)
        total = f"{passed}/{graded} ({passed / graded:.0%})" if graded else "no result"
        lines.append(f"| {agent} | " + " | ".join(cell(agent, s) for s in scenarios) + f" | {total} |")
    missing = sum(row["trials_inconclusive"] for row in rows)
    if missing:
        lines += ["", f"{missing} trial(s) ended without a result (provider failures) and are not counted. "
                      "Run the same command again to fill them in; finished trials replay from the cache."]
    return "\n".join(lines)
