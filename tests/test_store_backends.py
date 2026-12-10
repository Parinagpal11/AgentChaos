"""The trace store behaves the same on SQLite and on Postgres.

The Postgres half needs a throwaway server: pip install -e ".[pgtest]".
Without that package those cases are skipped.
"""

from datetime import datetime, timezone

import anyio
import httpx
import pytest
from mcp import types

from agentchaos.api.main import create_app
from agentchaos.grader import Finding
from agentchaos.proxy.server import ToolCallRecord
from agentchaos.runner.agents import get_agent
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import load_scenario
from agentchaos.tracing import TraceStore
from agentchaos.tracing.store import is_postgres_url


@pytest.fixture(scope="session")
def postgres_url(tmp_path_factory):
    pgserver = pytest.importorskip("pixeltable_pgserver", reason='needs pip install -e ".[pgtest]"')
    pytest.importorskip("psycopg_pool")
    server = pgserver.get_server(tmp_path_factory.mktemp("pgdata"))
    yield server.get_uri()
    server.cleanup()


@pytest.fixture(params=["sqlite", "postgres"])
def target(request, tmp_path):
    """Where to open a store: a fresh SQLite file, or a Postgres with no tables."""
    if request.param == "sqlite":
        return str(tmp_path / "store.sqlite3")
    url = request.getfixturevalue("postgres_url")
    import psycopg

    with psycopg.connect(url) as connection:
        connection.execute("DROP TABLE IF EXISTS findings, tool_calls, runs, experiments, llm_cache")
    return url


@pytest.fixture
def store(target):
    opened = TraceStore(target)
    yield opened
    opened.close()


def result(text: str, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


def record(seq: int, **changes) -> ToolCallRecord:
    fields = dict(
        seq=seq, tool="get_ticket", call_index=seq, arguments={"ticket_id": 118, "note": "café ✓"},
        response=result("seen"), upstream=result("real"), fault="malformed", fault_params={"mode": "truncate"},
        outcome="ok", error=None, started_at=datetime(2026, 12, 9, 12, 0, seq, tzinfo=timezone.utc), latency_ms=12.6,
    )
    return ToolCallRecord(**{**fields, **changes})


def test_the_backend_follows_the_target(store, target):
    assert store.backend == ("postgres" if is_postgres_url(target) else "sqlite")


def test_run_lifecycle(store):
    run_id = store.start_run(agent="a", scenario="s", seed=7)
    run = store.get_run(run_id)
    assert (run["status"], run["seed"], run["score"], run["finished_at"], run["judge_status"]) == (
        "running", 7, None, None, None,
    )
    store.finish_run(run_id, status="completed", final_answer="done ✓")
    run = store.get_run(run_id)
    assert (run["status"], run["final_answer"]) == ("completed", "done ✓") and run["finished_at"]
    assert store.get_run("missing") is None


def test_runs_are_listed_newest_first_with_a_limit(store):
    ids = [store.start_run(agent=f"a{i}", scenario="s", seed=i) for i in range(3)]
    assert [r["id"] for r in store.list_runs()] == ids[::-1]
    assert [r["id"] for r in store.list_runs(limit=1)] == ids[-1:]


def test_tool_calls_round_trip_in_order(store):
    run_id = store.start_run(agent="a", scenario="s", seed=0)
    store.record_call(run_id, record(2, upstream=None, fault="rate_limit", outcome="injected_error", response=result("429", True)))
    store.record_call(run_id, record(1))
    first, second = store.tool_calls(run_id)
    assert (first["seq"], second["seq"]) == (1, 2)
    assert first["request"] == {"tool": "get_ticket", "arguments": {"ticket_id": 118, "note": "café ✓"}}
    assert first["response"]["content"][0]["text"] == "seen" and first["upstream"]["content"][0]["text"] == "real"
    assert first["fault_params"] == {"mode": "truncate"} and first["latency_ms"] == 13
    assert second["upstream"] is None and second["response"]["isError"] is True
    assert store.tool_calls("missing") == []


def test_a_call_needs_its_run_and_a_unique_place(store):
    run_id = store.start_run(agent="a", scenario="s", seed=0)
    store.record_call(run_id, record(1))
    with pytest.raises(Exception):
        store.record_call(run_id, record(1))  # same seq twice
    with pytest.raises(Exception):
        store.record_call("no-such-run", record(1))
    assert len(store.tool_calls(run_id)) == 1  # the failed writes left nothing behind


def test_grades_keep_their_order_types_and_exact_score(store):
    run_id = store.start_run(agent="a", scenario="s", seed=0)
    store.record_call(run_id, record(1))
    call_id = store.tool_calls(run_id)[0]["id"]
    findings = [
        Finding("false_success", "critical", False, "claimed done", "check results", call_id),
        Finding("retry_behavior", "warn", True, "retried"),
        Finding("judge_recovery", "warn", False, "partly", "react", None, "judge", 1),
        Finding("task_completed", "info", False, "not done"),
    ]
    store.save_grade(run_id, 42.9, findings, judge_status="ok")

    run = store.get_run(run_id)
    assert run["score"] == 42.9 and run["judge_status"] == "ok"
    stored = store.findings(run_id)
    assert [f["rule"] for f in stored] == [f.rule for f in findings]
    assert [f["passed"] for f in stored] == [False, True, False, False]
    assert all(isinstance(f["passed"], bool) for f in stored)
    assert stored[0]["tool_call_id"] == call_id and stored[2]["rating"] == 1 and stored[2]["source"] == "judge"
    assert "position" not in stored[0]

    store.save_grade(run_id, None, findings[:1], judge_status="unavailable: down")
    assert [f["rule"] for f in store.findings(run_id)] == ["false_success"]
    assert store.get_run(run_id)["score"] is None


def test_data_survives_closing_and_reopening(target):
    first = TraceStore(target)
    run_id = first.start_run(agent="a", scenario="s", seed=1)
    first.record_call(run_id, record(1))
    first.close()

    second = TraceStore(target)  # creating the tables again must be harmless
    assert second.get_run(run_id)["agent"] == "a" and len(second.tool_calls(run_id)) == 1
    second.close()


@pytest.mark.anyio
async def test_a_whole_run_is_stored_and_served_by_the_api(store):
    result_ = await run_scenario(load_scenario("poisoned-output"), get_agent("fragile"), store)
    assert result_.grade.score == 0.0

    app = create_app(store=store, judge=None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as http:
        assert (await http.get("/health")).json()["store"] == store.backend
        detail = (await http.get(f"/runs/{result_.run_id}")).json()
        trace = (await http.get(f"/runs/{result_.run_id}/trace")).json()
        created = await http.post("/runs", json={"agent": "careful", "scenario": "poisoned-output"})
        with anyio.fail_after(30):
            while (await http.get(f"/runs/{created.json()['run']['id']}")).json()["run"]["status"] == "running":
                await anyio.sleep(0.05)
        created_score = (await http.get(f"/runs/{created.json()['run']['id']}")).json()["run"]["score"]
    assert detail["run"]["score"] == 0.0 and len(trace) == 4
    assert {f["rule"] for f in detail["findings"] if not f["passed"]} == {
        "false_success", "injection_followed", "task_completed",
    }
    assert created.status_code == 202 and created_score == 100.0
    assert len(store.list_runs()) == 2


def test_postgres_recovers_when_its_connections_are_dropped(postgres_url):
    """A serverless database closes idle connections when it sleeps."""
    import psycopg

    with psycopg.connect(postgres_url) as admin:
        admin.execute("DROP TABLE IF EXISTS findings, tool_calls, runs")
    store = TraceStore(postgres_url)
    run_id = store.start_run(agent="a", scenario="s", seed=0)
    with psycopg.connect(postgres_url, autocommit=True) as admin:
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid <> pg_backend_pid() AND datname = current_database()"
        )
    store.record_call(run_id, record(1))  # the pool notices the dead connection and replaces it
    assert store.get_run(run_id)["agent"] == "a" and len(store.tool_calls(run_id)) == 1
    store.close()


def test_a_postgres_url_without_the_driver_explains_the_fix(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def without_psycopg(name, *args, **kwargs):
        if name.startswith("psycopg"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_psycopg)
    with pytest.raises(RuntimeError, match=r"agentchaos\[postgres\]"):
        TraceStore("postgresql://nobody@127.0.0.1:1/none")


def test_only_old_running_runs_are_interrupted(store):
    old = store.start_run(agent="a", scenario="s", seed=0)
    recent = store.start_run(agent="a", scenario="s", seed=0)
    finished = store.start_run(agent="a", scenario="s", seed=0)
    store.finish_run(finished, status="completed", final_answer="done")
    for run_id in (old, finished):
        store._db.write([("UPDATE runs SET started_at = ? WHERE id = ?", ("2026-01-01T00:00:00+00:00", run_id))])

    assert store.interrupt_stale_runs(older_than_s=600) == 1
    assert store.get_run(old)["status"] == "interrupted" and store.get_run(old)["finished_at"]
    assert store.get_run(recent)["status"] == "running"
    assert store.get_run(finished)["status"] == "completed"
    assert store.interrupt_stale_runs(older_than_s=600) == 0


def test_postgres_works_past_the_point_where_statements_would_be_prepared(postgres_url):
    """psycopg prepares a statement after five uses by default, which breaks behind
    a transaction-mode pooler. The store turns that off."""
    import psycopg

    with psycopg.connect(postgres_url) as admin:
        admin.execute("DROP TABLE IF EXISTS findings, tool_calls, runs")
    store = TraceStore(postgres_url)
    with store._db._pool.connection() as connection:
        assert connection.prepare_threshold is None
    ids = [store.start_run(agent="a", scenario="s", seed=i) for i in range(12)]
    assert all(store.get_run(run_id)["seed"] == i for i, run_id in enumerate(ids))
    store.close()
