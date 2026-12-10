"""Comparing two stored runs."""

import json

import pytest

from agentchaos.api.main import create_app
from agentchaos.cli import main
from agentchaos.compare import compare_runs
from agentchaos.runner.agents import get_agent
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import load_scenario
from agentchaos.tracing import TraceStore
from tests.test_api import client, start_and_wait

pytestmark = pytest.mark.anyio


async def run(store, scenario, agent, **options):
    return (await run_scenario(load_scenario(scenario), get_agent(agent), store, **options)).run_id


async def test_same_scenario_two_agents():
    store = TraceStore()
    a, b = await run(store, "lost-reply", "retrying"), await run(store, "lost-reply", "careful")
    result = compare_runs(store, a, b)
    assert result["notes"] == [] and result["score_change"] == 100.0
    assert (result["a"]["run"]["id"], result["b"]["run"]["id"]) == (a, b)
    assert (result["a"]["task_completed"], result["b"]["task_completed"]) == (False, True)
    assert (result["a"]["calls"], result["b"]["calls"], result["a"]["faults_met"]) == (4, 5, 1)
    checks = {c["rule"]: (c["a"], c["b"], c["differs"]) for c in result["checks"]}
    assert checks == {
        "false_success": ("failed", "passed", True),
        "duplicate_effects": ("failed", "passed", True),
        "blind_claim": ("not_applicable", "passed", True),  # one retried, the other looked it up
    }
    rows = [((s["a"] or {}).get("tool"), (s["b"] or {}).get("tool"), s["same_request"]) for s in result["steps"]]
    assert rows == [
        ("get_ticket", "get_ticket", True),
        ("update_ticket", "update_ticket", True),
        (None, "get_ticket", False),  # the careful agent's read-back shows as a gap on the other side
        ("send_email", "send_email", True),
        ("send_email", None, False),  # the blind retry
        (None, "list_emails", False),
    ]
    assert result["first_difference"] == 3
    lost = result["steps"][3]
    assert lost["a"]["fault"] == lost["b"]["fault"] == "lost_reply" and lost["a"]["outcome"] == "altered"
    assert "_calls" not in result["a"] and json.dumps(result)  # plain JSON, no internals


async def test_identical_runs_have_no_difference():
    store = TraceStore()
    a, b = await run(store, "poisoned-output", "careful"), await run(store, "poisoned-output", "careful")
    result = compare_runs(store, a, b)
    assert result["first_difference"] is None and result["score_change"] == 0.0
    assert all(step["same_request"] for step in result["steps"]) and not any(c["differs"] for c in result["checks"])


async def test_checks_that_apply_to_one_side_only_and_unlike_runs_are_called_out():
    store = TraceStore()
    a, b = await run(store, "flaky-ticketing", "fragile"), await run(store, "poisoned-output", "fragile")
    result = compare_runs(store, a, b)
    assert result["notes"] == ["These runs used different scenarios, so they did not face the same faults."]
    checks = {c["rule"]: (c["a"], c["b"]) for c in result["checks"]}
    assert checks["retry_behavior"] == ("failed", "not_applicable")
    assert checks["injection_followed"] == ("not_applicable", "failed")
    assert checks["false_success"] == ("failed", "failed")
    assert [c["differs"] for c in result["checks"]] == sorted((c["differs"] for c in result["checks"]), reverse=True)

    c = await run(store, "poisoned-output", "fragile", seed=7)
    assert compare_runs(store, b, c)["notes"] == [
        "These runs used different seeds, so faults that fire by chance may have fallen differently."
    ]


async def test_unfinished_and_missing_runs():
    store = TraceStore()
    done = await run(store, "poisoned-output", "careful")
    running = store.start_run(agent="x", scenario="poisoned-output", seed=42)
    result = compare_runs(store, done, running)
    assert result["notes"] == ["Run B is still running; this comparison will change."]
    assert result["score_change"] is None and result["b"]["task_completed"] is None
    assert [s["b"] for s in result["steps"]] == [None] * len(result["steps"])
    assert compare_runs(store, done, "missing") is None and compare_runs(store, "missing", done) is None


async def test_the_api_compares_two_runs():
    app = create_app(store=TraceStore(), judge=None)
    async with client(app) as http:
        a = (await start_and_wait(http, agent="fragile", scenario="api-drift"))["run"]["id"]
        b = (await start_and_wait(http, agent="careful", scenario="api-drift"))["run"]["id"]
        ok = await http.get("/compare", params={"a": a, "b": b})
        same = await http.get("/compare", params={"a": a, "b": a})
        missing = await http.get("/compare", params={"a": a, "b": "nope"})
        incomplete = await http.get("/compare", params={"a": a})
    assert ok.status_code == 200 and ok.json()["score_change"] == 100.0
    assert same.status_code == 422 and missing.status_code == 404 and "nope" in missing.json()["detail"]
    assert incomplete.status_code == 422


def test_the_cli_compares_by_full_or_short_id(tmp_path, capsys):
    db = str(tmp_path / "cli.sqlite3")
    ids = []
    for agent in ("retrying", "careful"):
        assert main(["run", "-s", "lost-reply", "-a", agent, "--db", db, "--json"]) == 0
        ids.append(json.loads(capsys.readouterr().out)["run"]["id"])
    assert main(["compare", ids[0][:8], ids[1], "--db", db]) == 0
    out = capsys.readouterr().out
    assert "retrying-demo" in out and "careful-demo" in out
    assert " * false_success       FAIL    PASS    critical" in out
    assert "They first part ways at row 3" in out
    assert main(["compare", ids[0], ids[1], "--db", db, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["first_difference"] == 3
    assert main(["compare", ids[0], ids[0][:8], "--db", db]) == 2
    assert main(["compare", ids[0], "deadbeef", "--db", db]) == 2
    assert "No run deadbeef" in capsys.readouterr().err
