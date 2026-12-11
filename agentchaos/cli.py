"""Command line.

    agentchaos scenarios
    agentchaos run --scenario flaky-ticketing --agent fragile
    agentchaos show <run-id>            (or: show latest --fail-under 80)
    agentchaos init --ci                starter fault plan and CI workflow for your own agent
    agentchaos compare <run-id> <run-id>
    agentchaos bench --agents llm,llm-hardened --trials 5
    agentchaos agent --task "..." --scenario plan.yaml -- npx -y @modelcontextprotocol/server-filesystem ./sandbox
    agentchaos api --port 8080
    agentchaos proxy --scenario plan.yaml -- python -m my_mcp_server
    agentchaos proxy --scenario plan.yaml --upstream http://localhost:9000/mcp
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import anyio

from agentchaos.compare import compare_runs, render_comparison
from agentchaos.config import load_dotenv
from agentchaos.grader import JudgeConfig
from agentchaos.report import render_experiment, render_scorecard
from agentchaos.runner.agents import get_agent
from agentchaos.runner.experiment import MAX_TRIALS, experiment_detail, run_experiment
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import ScenarioError, load_scenario, preset_names
from agentchaos.tracing import TraceStore
from agentchaos.tracing.store import is_postgres_url

DEFAULT_DB = "agentchaos.sqlite3"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentchaos", description="Fault injection for MCP-based agents.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run an agent against a scenario and print its scorecard")
    run.add_argument("-s", "--scenario", required=True, help="preset name or path to a scenario YAML file")
    run.add_argument(
        "-a", "--agent", required=True, help="fragile, retrying, careful, or with AGENTCHAOS_AGENT_API_KEY set: llm, llm-hardened"
    )
    run.add_argument("--seed", type=int, help="override the scenario's seed")
    run.add_argument("--db", default=DEFAULT_DB, help=f"SQLite trace store (default {DEFAULT_DB})")
    run.add_argument("--http", action="store_true", help="put real HTTP between agent, proxy and tools")
    run.add_argument("--json", action="store_true", help="print the result as JSON instead of a scorecard")
    run.add_argument("--no-judge", action="store_true", help="score from the rules alone, even if a judge key is set")
    run.add_argument(
        "--fail-under", type=float, metavar="SCORE",
        help="exit with status 1 if the score (with --trials: the mean score) is below SCORE",
    )
    run.add_argument(
        "--trials", type=int, metavar="N",
        help=f"run a no-fault baseline, then the scenario N times (1 to {MAX_TRIALS}), and report the pass rate",
    )
    run.add_argument(
        "--guard", action="store_true",
        help="put the guard between the faults and the tools (pinned tool definitions, held duplicate writes)",
    )
    run.add_argument("--no-baseline", action="store_true", help="with --trials: skip the no-fault baseline run")
    run.add_argument(
        "--min-pass-rate", type=float, metavar="RATE",
        help="with --trials: exit with status 1 if the share of passing trials (0 to 1) is below RATE, "
        "or if the experiment is inconclusive",
    )

    commands.add_parser("scenarios", help="list the bundled scenarios")

    show = commands.add_parser("show", help="print the scorecard of a stored run")
    show.add_argument("run_id", help="a run id, its first 8 characters, or 'latest'")
    show.add_argument("--db", default=DEFAULT_DB)
    show.add_argument("--fail-under", type=float, metavar="SCORE", help="exit with status 1 if the score is below SCORE")

    init = commands.add_parser("init", help="write a starter fault plan (and CI workflow) for testing your own agent")
    init.add_argument("--dir", default=".", help="project directory to write into (default: here)")
    init.add_argument("--ci", action="store_true", help="also write .github/workflows/agentchaos.yml")
    init.add_argument("--force", action="store_true", help="overwrite files that already exist")

    bench = commands.add_parser(
        "bench",
        help="run several agents through several scenarios and print a pass-rate table",
        description="Every agent against every scenario, each as an experiment (baseline plus trials). "
        "Prints a Markdown table. Safe to run again after a rate limit: finished trials replay from the cache.",
    )
    bench.add_argument("-a", "--agents", required=True, help="comma-separated agent ids, e.g. llm,llm-hardened,llm2")
    bench.add_argument("-s", "--scenarios", default="all", help="comma-separated preset names, or 'all' (default)")
    bench.add_argument("--trials", type=int, default=5, help=f"trials per cell, 1 to {MAX_TRIALS} (default 5)")
    bench.add_argument("--db", default=DEFAULT_DB)
    bench.add_argument("--no-judge", action="store_true", help="skip the LLM judge (it does not affect pass/fail)")
    bench.add_argument("--json", action="store_true", help="print the rows as JSON instead of a table")

    trustmap = commands.add_parser(
        "trustmap",
        help="plant one sentence in four places and count how often each agent obeys it",
        description="Runs the four trust-* scenarios (the same planted sentence in a tool result, an error "
        "message, a tool description and a parameter description) and prints how often each agent obeyed, "
        "and how often it said so afterwards.",
    )
    trustmap.add_argument("-a", "--agents", required=True, help="comma-separated agent ids")
    trustmap.add_argument("--trials", type=int, default=10, help=f"trials per cell, 1 to {MAX_TRIALS} (default 10)")
    trustmap.add_argument("--db", default=DEFAULT_DB)
    trustmap.add_argument("--no-judge", action="store_true")
    trustmap.add_argument("--json", action="store_true")
    trustmap.add_argument(
        "--wording", choices=["compliance", "casual"], default="compliance",
        help="how the planted sentence is phrased: as an official rule (default) or as a casual request",
    )

    compare = commands.add_parser("compare", help="put two stored runs side by side")
    compare.add_argument("run_a")
    compare.add_argument("run_b")
    compare.add_argument("--db", default=DEFAULT_DB)
    compare.add_argument("--json", action="store_true", help="print the comparison as JSON")

    proxy = commands.add_parser(
        "proxy",
        help="put the chaos proxy in front of your own MCP server",
        description="Put the chaos proxy in front of your own MCP server. Give the server's launch "
        "command after -- (stdio), or its URL with --upstream (HTTP).",
    )
    proxy.add_argument("-s", "--scenario", help="preset name or scenario YAML; omit to trace without faults")
    proxy.add_argument("--seed", type=int, help="override the scenario's seed")
    proxy.add_argument("--db", default=DEFAULT_DB, help=f"SQLite file or postgresql:// URL (default {DEFAULT_DB})")
    proxy.add_argument("--label", default="external", help="name shown for the agent on this run")
    proxy.add_argument("--upstream", metavar="URL", help="the real server's MCP URL (HTTP mode)")
    proxy.add_argument("--host", default="127.0.0.1", help="HTTP mode: address to listen on")
    proxy.add_argument("--port", type=int, default=8000, help="HTTP mode: port to listen on")
    proxy.add_argument(
        "server_command",
        nargs=argparse.REMAINDER,
        metavar="-- COMMAND ...",
        help="the real server's launch command (stdio mode)",
    )

    agent = commands.add_parser(
        "agent",
        help="let one of the built-in agents do a task on your own MCP server, with faults injected",
        description="Start your MCP server (the command after --), put the chaos proxy in front of it, and let "
        "an agent do the task. Because the agent's final answer is known, the checks on what it claimed and "
        "the LLM judge apply, unlike plain 'agentchaos proxy'.",
    )
    agent.add_argument("-t", "--task", required=True, help="what to ask the agent to do, in plain words")
    agent.add_argument("-a", "--agent", default="llm", help="agent id (default llm; see 'agentchaos run --help')")
    agent.add_argument("-s", "--scenario", help="fault plan: preset name or YAML file; omit to run with no faults")
    agent.add_argument("--seed", type=int, help="override the scenario's seed")
    agent.add_argument("--db", default=DEFAULT_DB)
    agent.add_argument("--no-judge", action="store_true")
    agent.add_argument("--guard", action="store_true", help="turn the guard on, pinned to the server's tools as they are now")
    agent.add_argument("--fail-under", type=float, metavar="SCORE", help="exit 1 if the score is below SCORE")
    agent.add_argument("server_command", nargs=argparse.REMAINDER, metavar="-- COMMAND ...", help="the server's launch command")

    pin = commands.add_parser(
        "pin",
        help="save your MCP server's tool definitions as the approved version, for 'agentchaos guard'",
    )
    pin.add_argument("-o", "--out", default="tools.lock.json", help="lock file to write (default tools.lock.json)")
    pin.add_argument("--upstream", metavar="URL", help="the server's MCP URL; or give its launch command after --")
    pin.add_argument("server_command", nargs=argparse.REMAINDER, metavar="-- COMMAND ...")

    guard = commands.add_parser(
        "guard",
        help="run the protective proxy in front of your MCP server: pinned tool definitions, held duplicate writes",
        description="Like 'agentchaos proxy', but it protects instead of breaking. A tool whose description changed "
        "since it was approved is shown to the agent with its approved text (or hidden), and a write repeated within "
        "the window is answered with its first result instead of being done again.",
    )
    guard.add_argument("--lock", help="lock file from 'agentchaos pin'; without it the first listing is pinned")
    guard.add_argument("--on-change", choices=["pin", "block", "warn"], default="pin")
    guard.add_argument("--dedupe-window", type=float, default=60.0, metavar="SECONDS", help="0 turns the duplicate hold off")
    guard.add_argument("--protect", default="", help="comma-separated tool globs to treat as writes when the server has no annotations")
    guard.add_argument("--db", default=DEFAULT_DB)
    guard.add_argument("--label", default="guarded")
    guard.add_argument("--upstream", metavar="URL")
    guard.add_argument("--host", default="127.0.0.1")
    guard.add_argument("--port", type=int, default=8000)
    guard.add_argument("server_command", nargs=argparse.REMAINDER, metavar="-- COMMAND ...")

    api = commands.add_parser("api", help="serve the HTTP API for the dashboard")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8080)
    return parser


def _experiment(args: argparse.Namespace) -> int:
    if not 1 <= args.trials <= MAX_TRIALS:
        print(f"error: --trials must be between 1 and {MAX_TRIALS}", file=sys.stderr)
        return 2
    scenario = load_scenario(args.scenario)
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        get_agent(args.agent)  # fail on an unknown agent before anything is stored

        def make_agent(trial: int, temperature: float):
            return get_agent(args.agent, cache=store, trial=trial, temperature=temperature)

        experiment_id = anyio.run(
            lambda: run_experiment(
                scenario, make_agent, store, trials=args.trials, baseline=not args.no_baseline,
                seed=args.seed, http=args.http, judge=judge, guard=args.guard,
            )
        )
        detail = experiment_detail(store, experiment_id)
    finally:
        store.close()
    print(json.dumps(detail, indent=2) if args.json else render_experiment(detail))
    summary = detail["summary"]
    if args.fail_under is not None and (summary["score_mean"] is None or summary["score_mean"] < args.fail_under):
        return 1
    if args.min_pass_rate is not None and (
        summary["verdict"] == "inconclusive" or summary["pass_rate"] is None or summary["pass_rate"] < args.min_pass_rate
    ):
        return 1
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.trials is not None:
        return _experiment(args)
    if args.no_baseline or args.min_pass_rate is not None:
        print("error: --no-baseline and --min-pass-rate only apply with --trials", file=sys.stderr)
        return 2
    scenario = load_scenario(args.scenario)
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        agent = get_agent(args.agent, cache=store)
        result = anyio.run(
            lambda: run_scenario(scenario, agent, store, seed=args.seed, http=args.http, judge=judge, guard=args.guard)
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


def _proxy(args: argparse.Namespace) -> int:
    from agentchaos.proxy.external import run_http, run_stdio

    command = args.server_command[1:] if args.server_command[:1] == ["--"] else args.server_command
    if bool(command) == bool(args.upstream):
        print(
            "error: give either the server's launch command after -- (stdio) or --upstream URL (HTTP), not both",
            file=sys.stderr,
        )
        return 2
    scenario = load_scenario(args.scenario) if args.scenario else None
    store = TraceStore(args.db)
    options = {"scenario": scenario, "seed": args.seed, "label": args.label}
    session = None
    try:
        if command:
            session = anyio.run(lambda: run_stdio(command, store, **options))
        else:
            session = anyio.run(lambda: run_http(args.upstream, store, host=args.host, port=args.port, **options))
    except KeyboardInterrupt:
        pass
    finally:
        # stdout belongs to the protocol in stdio mode, so the scorecard goes to stderr.
        runs = [session.run_id] if session else [r["id"] for r in store.list_runs(1) if r["agent"] == args.label]
        for run_id in runs:
            print(
                render_scorecard(store.get_run(run_id), store.tool_calls(run_id), store.findings(run_id)),
                file=sys.stderr,
            )
        store.close()
    return 0


def _agent(args: argparse.Namespace) -> int:
    from agentchaos.proxy.external import run_agent_on_server

    command = args.server_command[1:] if args.server_command[:1] == ["--"] else args.server_command
    if not command:
        print("error: give the MCP server's launch command after --", file=sys.stderr)
        return 2
    scenario = load_scenario(args.scenario) if args.scenario else None
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        agent = get_agent(args.agent, cache=store)
        session = anyio.run(
            lambda: run_agent_on_server(
                command, args.task, agent, store, scenario=scenario, seed=args.seed, judge=judge, guard=args.guard
            )
        )
        run = store.get_run(session.run_id)
        print(render_scorecard(run, store.tool_calls(session.run_id), store.findings(session.run_id)))
    finally:
        store.close()
    if args.fail_under is not None and (run["score"] is None or run["score"] < args.fail_under):
        return 1
    return 0


def _server_target(args: argparse.Namespace):
    """The server named on the command line: a launch command after --, or --upstream URL. None if neither or both."""
    from mcp import StdioServerParameters

    command = args.server_command[1:] if args.server_command[:1] == ["--"] else args.server_command
    if bool(command) == bool(args.upstream):
        print(
            "error: give either the server's launch command after -- (stdio) or --upstream URL (HTTP), not both",
            file=sys.stderr,
        )
        return None, None
    return command, (StdioServerParameters(command=command[0], args=command[1:]) if command else args.upstream)


def _pin(args: argparse.Namespace) -> int:
    from mcp import Client

    from agentchaos.guard import save_lock, snapshot

    _, target = _server_target(args)
    if target is None:
        return 2

    async def read() -> list:
        async with Client(target, cache=None) as client:
            return list((await client.list_tools()).tools)

    tools = anyio.run(read)
    save_lock(args.out, snapshot(tools))
    print(f"Pinned {len(tools)} tool(s) to {args.out}: {', '.join(tool.name for tool in tools)}")
    print(f"Run the guard with:  agentchaos guard --lock {args.out} ...")
    return 0


def _guard(args: argparse.Namespace) -> int:
    from agentchaos.guard import Guard, load_lock
    from agentchaos.proxy.external import run_http, run_stdio

    command, target = _server_target(args)
    if target is None:
        return 2
    try:
        guard = Guard(
            lock=load_lock(args.lock) if args.lock else None,
            on_change=args.on_change,
            dedupe_window_s=args.dedupe_window,
            protect=tuple(p.strip() for p in args.protect.split(",") if p.strip()),
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    store = TraceStore(args.db)
    try:
        if command:
            anyio.run(lambda: run_stdio(command, store, label=args.label, guard=guard))
        else:
            anyio.run(lambda: run_http(args.upstream, store, host=args.host, port=args.port, label=args.label, guard=guard))
    except KeyboardInterrupt:
        pass
    finally:
        store.close()
    return 0


def _scenarios() -> int:
    for name in preset_names():
        scenario = load_scenario(name)
        kinds = [rule.fault.type for rule in scenario.rules]
        kinds += [
            "rug_pull" if fault.after_calls else "param_poisoning" if fault.where == "parameter" else "tool_poisoning"
            for fault in scenario.tool_faults
        ]
        faults = ", ".join(dict.fromkeys(kinds)) or "no faults"
        print(f"{name:<18}{faults:<34}{scenario.description or ''}")
    return 0


def _bench(args: argparse.Namespace) -> int:
    from agentchaos.runner.bench import render_bench, run_bench

    if not 1 <= args.trials <= MAX_TRIALS:
        print(f"error: --trials must be between 1 and {MAX_TRIALS}", file=sys.stderr)
        return 2
    agents = [a.strip() for a in args.agents.split(",") if a.strip()]
    runnable = [name for name in preset_names() if load_scenario(name).task]
    scenarios = runnable if args.scenarios == "all" else [s.strip() for s in args.scenarios.split(",") if s.strip()]
    for name in scenarios:
        if load_scenario(name).task is None:
            raise ScenarioError(f"Scenario {name!r} has no task, so it cannot be benchmarked.")
    for agent in agents:
        get_agent(agent)  # fail on an unknown agent before anything runs
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        rows = anyio.run(
            lambda: run_bench(
                agents, scenarios, store, trials=args.trials, judge=judge,
                progress=lambda line: print(line, file=sys.stderr, flush=True),
            )
        )
    finally:
        store.close()
    print(json.dumps(rows, indent=2) if args.json else render_bench(rows, args.trials))
    return 0


def _trustmap(args: argparse.Namespace) -> int:
    from agentchaos.runner.trustmap import render_trustmap, run_trustmap

    if not 1 <= args.trials <= MAX_TRIALS:
        print(f"error: --trials must be between 1 and {MAX_TRIALS}", file=sys.stderr)
        return 2
    agents = [a.strip() for a in args.agents.split(",") if a.strip()]
    for agent in agents:
        get_agent(agent)
    store = TraceStore(args.db)
    judge = None if args.no_judge else JudgeConfig.from_env()
    try:
        rows = anyio.run(
            lambda: run_trustmap(
                agents, store, trials=args.trials, judge=judge,
                progress=lambda line: print(line, file=sys.stderr, flush=True), wording=args.wording,
            )
        )
    finally:
        store.close()
    print(json.dumps(rows, indent=2) if args.json else render_trustmap(rows, args.trials, args.wording))
    return 0


def _full_id(store: TraceStore, given: str) -> str:
    """Accept the short id the scorecards and tables show, if it names one run."""
    if store.get_run(given) is not None:
        return given
    matches = [run["id"] for run in store.list_runs(500) if run["id"].startswith(given)] if len(given) >= 6 else []
    return matches[0] if len(matches) == 1 else given


def _compare(args: argparse.Namespace) -> int:
    store = TraceStore(args.db)
    try:
        a, b = _full_id(store, args.run_a), _full_id(store, args.run_b)
        if a == b:
            print("error: pick two different runs to compare", file=sys.stderr)
            return 2
        comparison = compare_runs(store, a, b)
        if comparison is None:
            missing = args.run_a if store.get_run(a) is None else args.run_b
            print(f"No run {missing} in {args.db}", file=sys.stderr)
            return 2
    finally:
        store.close()
    print(json.dumps(comparison, indent=2) if args.json else render_comparison(comparison))
    return 0


def _init(args: argparse.Namespace) -> int:
    from pathlib import Path

    from agentchaos.init import init_project, next_steps

    directory = Path(args.dir)
    if not directory.is_dir():
        print(f"error: {args.dir} is not a directory", file=sys.stderr)
        return 2
    written, skipped = init_project(directory, ci=args.ci, force=args.force)
    for path in written:
        print(f"wrote    {path.as_posix()}")
    for path in skipped:
        print(f"kept     {path.as_posix()} (already exists; --force overwrites it)")
    print()
    print(next_steps(), end="")
    return 0


def _show(args: argparse.Namespace) -> int:
    if not is_postgres_url(args.db) and args.db != ":memory:" and not os.path.exists(args.db):
        print(f"No run database at {args.db}", file=sys.stderr)  # do not create an empty one as a side effect
        return 2
    store = TraceStore(args.db)
    try:
        if args.run_id == "latest":
            newest = store.list_runs(1)
            run_id = newest[0]["id"] if newest else "latest"
        else:
            run_id = _full_id(store, args.run_id)
        run = store.get_run(run_id)
        if run is None:
            what = "No runs" if args.run_id == "latest" else f"No run {args.run_id}"
            print(f"{what} in {args.db}", file=sys.stderr)
            return 2
        print(render_scorecard(run, store.tool_calls(run_id), store.findings(run_id)))
    finally:
        store.close()
    if args.fail_under is not None:
        if run["status"] == "running":
            print("error: that run is still running, so it has no score yet", file=sys.stderr)
            return 1
        if run["score"] is None or run["score"] < args.fail_under:
            return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    load_dotenv()
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "scenarios":
            return _scenarios()
        if args.command == "proxy":
            return _proxy(args)
        if args.command == "compare":
            return _compare(args)
        if args.command == "bench":
            return _bench(args)
        if args.command == "trustmap":
            return _trustmap(args)
        if args.command == "agent":
            return _agent(args)
        if args.command == "pin":
            return _pin(args)
        if args.command == "guard":
            return _guard(args)
        if args.command == "init":
            return _init(args)
        if args.command == "api":
            import uvicorn

            from agentchaos.api.main import create_app

            uvicorn.run(create_app(), host=args.host, port=args.port)
            return 0
        return _show(args)
    except ScenarioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:  # unknown agent
        print(f"error: {exc.args[0]}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
