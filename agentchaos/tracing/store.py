"""SQLite trace store: `runs` and `tool_calls`, per the project doc's data model.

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
from typing import Any, Literal

from mcp import types

from agentchaos.proxy.server import ToolCallRecord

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
