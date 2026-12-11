"""`agentchaos bench`: agents by scenarios as experiments, tabulated."""

import json

import pytest

from agentchaos.cli import main
from agentchaos.runner.bench import render_bench, run_bench
from agentchaos.scoreboard import scoreboard
from agentchaos.tracing import TraceStore

pytestmark = pytest.mark.anyio


async def test_every_cell_is_a_stored_experiment():
    store = TraceStore()
    lines = []
    rows = await run_bench(["retrying", "careful"], ["lost-reply", "poisoned-output"], store, trials=2, progress=lines.append)
    assert [(r["agent_id"], r["scenario"], r["trials_passed"], r["trials_graded"], r["verdict"]) for r in rows] == [
        ("retrying", "lost-reply", 0, 2, "fragile"),
        ("retrying", "poisoned-output", 2, 2, "resilient"),
        ("careful", "lost-reply", 2, 2, "resilient"),
        ("careful", "poisoned-output", 2, 2, "resilient"),
    ]
    assert len(lines) == 4 and "retrying-demo" in lines[0] and "0/2" in lines[0]
    assert {e["id"] for e in store.list_experiments()} == {r["experiment_id"] for r in rows}
    board = {(c["agent"], c["scenario"]): c["experiment"]["trials_passed"] for c in scoreboard(store)["cells"]}
    assert board[("retrying-demo", "lost-reply")] == 0 and board[("careful-demo", "lost-reply")] == 2

    table = render_bench(rows, 2)
    assert "| Agent | lost-reply | poisoned-output | Total |" in table
    assert "| retrying-demo | 0/2 | 2/2 | 2/4 (50%) |" in table and "| careful-demo | 2/2 | 2/2 | 4/4 (100%) |" in table
    assert "ended without a result" not in table


def test_the_table_reports_cells_and_trials_without_a_result():
    rows = [
        {"agent": "m", "scenario": "a", "trials_passed": 1, "trials_graded": 2, "trials_inconclusive": 1},
        {"agent": "m", "scenario": "b", "trials_passed": 0, "trials_graded": 0, "trials_inconclusive": 3},
    ]
    table = render_bench(rows, 3)
    assert "| m | 1/2 | no result | 1/2 (50%) |" in table
    assert "4 trial(s) ended without a result" in table and "Run the same command again" in table


def test_the_cli_runs_a_bench(tmp_path, capsys):
    db = str(tmp_path / "bench.sqlite3")
    assert main(["bench", "-a", "fragile,careful", "-s", "api-drift", "--trials", "1", "--db", db, "--no-judge"]) == 0
    captured = capsys.readouterr()
    assert "| fragile-demo | 0/1 | 0/1 (0%) |" in captured.out and "| careful-demo | 1/1 | 1/1 (100%) |" in captured.out
    assert "fragile-demo" in captured.err  # progress goes to stderr, the table to stdout
    assert main(["bench", "-a", "careful", "-s", "api-drift", "--trials", "1", "--db", db, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["verdict"] == "resilient"
    assert main(["bench", "-a", "nobody", "--db", db]) == 2
    assert main(["bench", "-a", "careful", "-s", "nope", "--db", db]) == 2
    assert main(["bench", "-a", "careful", "--trials", "99", "--db", db]) == 2
    assert len(TraceStore(db).list_experiments()) == 3  # the refused ones started nothing
