"""Command line.

    agentchaos scenarios
    agentchaos run --scenario flaky-ticketing --agent fragile
    agentchaos show <run-id>
    agentchaos api --port 8080
"""

from __future__ import annotations

import argparse
import json
import sys

import anyio

from agentchaos.config import load_dotenv
from agentchaos.grader import JudgeConfig
from agentchaos.report import render_scorecard
from agentchaos.runner.agents import AGENTS, get_agent
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import ScenarioError, load_scenario, preset_names
from agentchaos.tracing import TraceStore

DEFAULT_DB = "agentchaos.sqlite3"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentchaos", description="Fault injection for MCP-based agents.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run an agent against a scenario and print its scorecard")
    run.add_argument("-s", "--scenario", required=True, help="preset name or path to a scenario YAML file")
    run.add_argument("-a", "--agent", required=True, choices=sorted(AGENTS))
    run.add_argument("--seed", type=int, help="override the scenario's seed")
    run.add_argument("--db", default=DEFAULT_DB, help=f"SQLite trace store (default {DEFAULT_DB})")
    run.add_argument("--http", action="store_true", help="put real HTTP between agent, proxy and tools")
    run.add_argument("--json", action="store_true", help="print the result as JSON instead of a scorecard")
    run.add_argument("--no-judge", action="store_true", help="score from the rules alone, even if a judge key is set")
    run.add_argument("--fail-under", type=float, metavar="SCORE", help="exit with status 1 if the score is below SCORE")

    commands.add_parser("scenarios", help="list the bundled scenarios")

    show = commands.add_parser("show", help="print the scorecard of a stored run")
    show.add_argument("run_id")
    show.add_argument("--db", default=DEFAULT_DB)

    api = commands.add_parser("api", help="serve the HTTP API for the dashboard")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8080)
    return parser


def _run(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        result = anyio.run(
            lambda: run_scenario(
                scenario, get_agent(args.agent), store, seed=args.seed, http=args.http, judge=judge
            )
        )
        run, calls, findings = (
            store.get_run(result.run_id),
            store.tool_calls(result.run_id),
            store.findings(result.run_id),
        )
    finally:
        store.close()
    if args.json:
        print(json.dumps({"run": run, "tool_calls": calls, "findings": findings, "end_state": result.end_state}, indent=2))
    else:
        print(render_scorecard(run, calls, findings))
    score = result.grade.score
    if args.fail_under is not None and (score is None or score < args.fail_under):
        return 1
    return 0


def _scenarios() -> int:
    for name in preset_names():
        scenario = load_scenario(name)
        faults = ", ".join(dict.fromkeys(rule.fault.type for rule in scenario.rules)) or "no faults"
        print(f"{name:<18}{faults:<34}{scenario.description or ''}")
    return 0


def _show(args: argparse.Namespace) -> int:
    store = TraceStore(args.db)
    try:
        run = store.get_run(args.run_id)
        if run is None:
            print(f"No run {args.run_id} in {args.db}", file=sys.stderr)
            return 2
        print(render_scorecard(run, store.tool_calls(args.run_id), store.findings(args.run_id)))
    finally:
        store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    load_dotenv()
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "scenarios":
            return _scenarios()
        if args.command == "api":
            import uvicorn

            from agentchaos.api.main import create_app

            uvicorn.run(create_app(), host=args.host, port=args.port)
            return 0
        return _show(args)
    except ScenarioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
