"""SQLite trace store: `runs`, `tool_calls` and `findings`, per the project doc's data model.

JSON columns are TEXT here; Sprint 3 moves to Postgres (jsonb) for the
deployed build. Timestamps are ISO 8601 UTC strings.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Literal

from mcp import types

from agentchaos.proxy.server import ToolCallRecord

if TYPE_CHECKING:
    from agentchaos.grader.rules import Finding

log = logging.getLogger(__name__)

RunStatus = Literal["running", "completed", "timed_out", "errored"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id            TEXT PRIMARY KEY,
    agent         TEXT NOT NULL,
    scenario      TEXT NOT NULL,
    seed          INTEGER NOT NULL,
    status        TEXT NOT NULL,
    final_answer  TEXT,
    score         REAL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs(id),
    seq           INTEGER NOT NULL,
    tool          TEXT NOT NULL,
    call_index    INTEGER NOT NULL,
    request       TEXT,
    response      TEXT,
    upstream      TEXT,
    fault         TEXT,
    fault_params  TEXT,
    latency_ms    INTEGER NOT NULL,
    outcome       TEXT NOT NULL,
    error         TEXT,
    started_at    TEXT NOT NULL,
    UNIQUE (run_id, seq)
);
CREATE INDEX IF NOT EXISTS tool_calls_run ON tool_calls (run_id, seq);
CREATE TABLE IF NOT EXISTS findings (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs(id),
    tool_call_id  TEXT REFERENCES tool_calls(id),
    source        TEXT NOT NULL,
    rule          TEXT NOT NULL,
    severity      TEXT NOT NULL,
    passed        INTEGER NOT NULL,
    detail        TEXT NOT NULL,
    suggestion    TEXT
);
CREATE INDEX IF NOT EXISTS findings_run ON findings (run_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, types.CallToolResult):
        value = value.model_dump(mode="json", by_alias=True, exclude_none=True)
    return json.dumps(value)


def _load(value: str | None) -> Any:
    return None if value is None else json.loads(value)


class TraceStore:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        # Columns added after the first release; older database files gain them here.
        self._ensure_column("runs", "judge_status", "TEXT")
        self._ensure_column("findings", "rating", "INTEGER")

    def _ensure_column(self, table: str, column: str, declaration: str) -> None:
        existing = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            with self._db:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")

    def close(self) -> None:
        self._db.close()

    # runs

    def start_run(self, *, agent: str, scenario: str, seed: int) -> str:
        run_id = str(uuid.uuid4())
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO runs (id, agent, scenario, seed, status, started_at) VALUES (?, ?, ?, ?, 'running', ?)",
                (run_id, agent, scenario, seed, _now()),
            )
        return run_id

    def finish_run(self, run_id: str, *, status: RunStatus, final_answer: str | None = None) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE runs SET status = ?, final_answer = ?, finished_at = ? WHERE id = ?",
                (status, final_answer, _now(), run_id),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    # grading

    def save_grade(
        self,
        run_id: str,
        score: float | None,
        findings: Iterable[Finding],
        judge_status: str | None = None,
    ) -> None:
        """Store a run's score, findings and judge status, replacing any earlier grade."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM findings WHERE run_id = ?", (run_id,))
            self._db.executemany(
                """INSERT INTO findings
                       (id, run_id, tool_call_id, source, rule, severity, passed, detail, suggestion, rating)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (str(uuid.uuid4()), run_id, f.tool_call_id, f.source, f.rule, f.severity,
                     int(f.passed), f.detail, f.suggestion, f.rating)
                    for f in findings
                ],
            )
            self._db.execute(
                "UPDATE runs SET score = ?, judge_status = ? WHERE id = ?", (score, judge_status, run_id)
            )

    def findings(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM findings WHERE run_id = ? ORDER BY rowid", (run_id,)).fetchall()
        return [{**dict(row), "passed": bool(row["passed"])} for row in rows]

    # tool calls

    def record_call(self, run_id: str, record: ToolCallRecord) -> None:
        with self._lock, self._db:
            self._db.execute(
                """INSERT INTO tool_calls (id, run_id, seq, tool, call_index, request, response, upstream,
                       fault, fault_params, latency_ms, outcome, error, started_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(uuid.uuid4()),
                    run_id,
                    record.seq,
                    record.tool,
                    record.call_index,
                    _dump({"tool": record.tool, "arguments": record.arguments}),
                    _dump(record.response),
                    _dump(record.upstream),
                    record.fault,
                    _dump(record.fault_params),
                    round(record.latency_ms),
                    record.outcome,
                    record.error,
                    record.started_at.isoformat(),
                ),
            )

    def tool_calls(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM tool_calls WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
        calls = []
        for row in rows:
            call = dict(row)
            for column in ("request", "response", "upstream", "fault_params"):
                call[column] = _load(call[column])
            calls.append(call)
        return calls


class TraceWriter:
    """Proxy observer that writes each call to the store.

    If a write fails the record is kept in memory and retried once, on the
    next call or on `flush()`. A record that fails twice is dropped and logged,
    so tracing trouble never blocks the agent.
    """

    def __init__(self, store: TraceStore, run_id: str) -> None:
        self.store = store
        self.run_id = run_id
        self._pending: list[ToolCallRecord] = []
        self.dropped: list[ToolCallRecord] = []

    async def __call__(self, record: ToolCallRecord) -> None:
        retrying, self._pending = self._pending, []
        for old in retrying:
            self._write(old, retry=True)
        self._write(record, retry=False)

    async def flush(self) -> None:
        retrying, self._pending = self._pending, []
        for old in retrying:
            self._write(old, retry=True)

    def _write(self, record: ToolCallRecord, *, retry: bool) -> None:
        try:
            self.store.record_call(self.run_id, record)
        except Exception:
            if retry:
                log.exception("Dropping trace for call %s after retry", record.seq)
                self.dropped.append(record)
            else:
                log.warning("Trace write failed for call %s; will retry once", record.seq, exc_info=True)
                self._pending.append(record)
