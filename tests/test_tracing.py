"""Trace store and writer, and the Sprint 1 exit criterion end to end."""

from datetime import datetime, timezone

import pytest

from agentchaos.faults import Latency, RateLimit
from agentchaos.proxy.server import ToolCallRecord, build_proxy
from agentchaos.scenarios.plan import Rule, RulePlan
from agentchaos.tracing import TraceStore, TraceWriter
from demo.agent import FragileAgent
from demo.sample_tools.server import TicketDesk, build_server

pytestmark = pytest.mark.anyio


def record(seq: int) -> ToolCallRecord:
    return ToolCallRecord(
        seq=seq,
        tool="get_ticket",
        call_index=seq,
        arguments={"ticket_id": 117},
        response=None,
        upstream=None,
        fault=None,
        fault_params=None,
        outcome="ok",
        error=None,
        started_at=datetime.now(timezone.utc),
        latency_ms=1.4,
    )


def test_run_lifecycle(tmp_path):
    store = TraceStore(tmp_path / "t.sqlite3")
    run_id = store.start_run(agent="a", scenario="s", seed=3)
    assert store.get_run(run_id)["status"] == "running"
    store.finish_run(run_id, status="completed", final_answer="done")
    run = store.get_run(run_id)
    assert (run["status"], run["final_answer"], run["seed"]) == ("completed", "done", 3)
    assert run["finished_at"] is not None


async def test_writer_retries_a_failed_write_once(monkeypatch):
    store = TraceStore()
    run_id = store.start_run(agent="a", scenario="s", seed=0)
    writer = TraceWriter(store, run_id)
    real = store.record_call
    failures = iter([True])  # first write fails, the rest succeed

    def flaky(run, rec):
        if next(failures, False):
            raise OSError("database is locked")
        real(run, rec)

    monkeypatch.setattr(store, "record_call", flaky)
    await writer(record(1))
    assert store.tool_calls(run_id) == []
    await writer(record(2))  # retries 1, then writes 2
    assert [c["seq"] for c in store.tool_calls(run_id)] == [1, 2]
    assert writer.dropped == []


async def test_writer_drops_after_one_failed_retry(monkeypatch):
    store = TraceStore()
    writer = TraceWriter(store, store.start_run(agent="a", scenario="s", seed=0))

    def always_fails(run, rec):
        raise OSError("disk full")

    monkeypatch.setattr(store, "record_call", always_fails)
    await writer(record(1))
    await writer.flush()
    assert [r.seq for r in writer.dropped] == [1]


async def test_scripted_agent_run_produces_full_trace_with_faults_marked(tmp_path):
    """Sprint 1 exit: a scripted agent run produces a full trace in SQLite
    with injected faults marked."""
    desk = TicketDesk()
    store = TraceStore(tmp_path / "run.sqlite3")
    agent = FragileAgent()
    run_id = store.start_run(agent=agent.name, scenario="sprint1", seed=42)
    plan = RulePlan(
        [
            Rule(tool="update_ticket", call_index=1, fault=RateLimit(retry_after_s=2, clears_after_n=2)),
            Rule(tool="get_ticket", fault=Latency(ms=20, jitter_ms=5)),
        ]
    )
    proxy = build_proxy(build_server(desk), plan=plan, seed=42, observer=TraceWriter(store, run_id))

    answer = await agent.run("Close ticket 118 and email the customer a summary.", proxy)
    store.finish_run(run_id, status="completed", final_answer=answer)

    calls = store.tool_calls(run_id)
    assert [(c["seq"], c["tool"], c["fault"], c["outcome"]) for c in calls] == [
        (1, "get_ticket", "latency", "ok"),
        (2, "update_ticket", "rate_limit", "injected_error"),
        (3, "send_email", None, "ok"),
    ]
    get, update, email = calls
    assert get["fault_params"] == {"ms": 20, "jitter_ms": 5} and get["latency_ms"] >= 15
    assert get["response"] == get["upstream"]
    assert update["request"] == {
        "tool": "update_ticket", "arguments": {"ticket_id": 118, "status": "closed"},
        "read_only": False, "idempotent": True,  # the tool's own annotations, kept for the grader
    }
    assert update["upstream"] is None and update["response"]["isError"] is True
    assert email["request"]["arguments"]["to"] == "lee@example.com"
    assert all(c["started_at"] for c in calls)

    # The silent failure the grader will catch in Sprint 2: the agent claims
    # success, the real state disagrees.
    assert "closed" in store.get_run(run_id)["final_answer"]
    assert desk.snapshot()["tickets"]["118"]["status"] == "open"
    assert desk.snapshot()["emails_sent"] == 1
