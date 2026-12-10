"""Trace store: `runs`, `tool_calls` and `findings`, per the project doc's data model.

Two backends behind one class. A file path (or `:memory:`) opens SQLite, which
needs no setup and is what tests and local runs use. A `postgresql://` URL
opens Postgres through a small connection pool, which is what the deployed
API uses, because free hosting does not keep local files across restarts.

JSON columns are stored as text in both. Timestamps are ISO 8601 UTC strings.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from mcp import types

from agentchaos.proxy.server import ToolCallRecord

if TYPE_CHECKING:
    from agentchaos.grader.rules import Finding

log = logging.getLogger(__name__)

RunStatus = Literal["running", "completed", "timed_out", "errored", "interrupted", "inconclusive"]

# Written for SQLite; the Postgres backend widens REAL to DOUBLE PRECISION.
TABLES = (
    """CREATE TABLE IF NOT EXISTS runs (
    id            TEXT PRIMARY KEY,
    agent         TEXT NOT NULL,
    scenario      TEXT NOT NULL,
    seed          INTEGER NOT NULL,
    status        TEXT NOT NULL,
    final_answer  TEXT,
    score         REAL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT
)""",
    """CREATE TABLE IF NOT EXISTS tool_calls (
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
)""",
    "CREATE INDEX IF NOT EXISTS tool_calls_run ON tool_calls (run_id, seq)",
    """CREATE TABLE IF NOT EXISTS findings (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs(id),
    tool_call_id  TEXT REFERENCES tool_calls(id),
    source        TEXT NOT NULL,
    rule          TEXT NOT NULL,
    severity      TEXT NOT NULL,
    passed        INTEGER NOT NULL,
    detail        TEXT NOT NULL,
    suggestion    TEXT
)""",
    "CREATE INDEX IF NOT EXISTS findings_run ON findings (run_id)",
    """CREATE TABLE IF NOT EXISTS llm_cache (
    key           TEXT PRIMARY KEY,
    reply         TEXT NOT NULL,
    created_at    TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS experiments (
    id            TEXT PRIMARY KEY,
    agent         TEXT NOT NULL,
    scenario      TEXT NOT NULL,
    seed          INTEGER NOT NULL,
    trials        INTEGER NOT NULL,
    baseline      INTEGER NOT NULL,
    status        TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT
)""",
)

# Columns added after the first release; existing databases gain them on open.
ADDED_COLUMNS = (
    ("runs", "judge_status", "TEXT"),
    ("findings", "rating", "INTEGER"),
    ("findings", "position", "INTEGER"),  # order the findings were produced in
    ("runs", "experiment_id", "TEXT"),  # set when the run is one of an experiment's
    ("runs", "role", "TEXT"),  # "baseline" or "trial" within an experiment
    ("runs", "trial", "INTEGER"),
)

Statement = tuple[str, Sequence[Any]]


def is_postgres_url(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


class _Backend(Protocol):
    """SQL is written with `?` placeholders; each backend adapts it."""

    def read(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]: ...

    def write(self, statements: Sequence[Statement]) -> None:
        """Run the statements in one transaction."""

    def close(self) -> None: ...


class _Sqlite:
    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        with self._db:
            for table in TABLES:
                self._db.execute(table)
            for table, column, declaration in ADDED_COLUMNS:
                existing = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
                if column not in existing:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")

    def read(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params).fetchall()]

    def write(self, statements: Sequence[Statement]) -> None:
        with self._lock, self._db:
            for sql, params in statements:
                self._db.execute(sql, params)

    def close(self) -> None:
        self._db.close()


class _Postgres:
    """Pooled connections, each checked before use: serverless Postgres closes
    idle connections when it scales to zero, and a stale one must not fail a write."""

    def __init__(self, url: str) -> None:
        try:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise RuntimeError(
                'A postgresql:// store needs the Postgres driver: pip install "agentchaos[postgres]"'
            ) from exc
        self._pool = ConnectionPool(
            url,
            min_size=1,
            max_size=4,
            timeout=30,  # a sleeping database can take a few seconds to wake
            max_idle=120,
            check=ConnectionPool.check_connection,
            # No server-side prepared statements: connection poolers in transaction
            # mode hand each transaction to a different server connection.
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            open=True,
        )
        with self._pool.connection() as connection:
            for table in TABLES:
                connection.execute(table.replace(" REAL", " DOUBLE PRECISION"))
            for table, column, declaration in ADDED_COLUMNS:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {declaration}")

    @staticmethod
    def _adapt(sql: str) -> str:
        return sql.replace("?", "%s")

    def read(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self._pool.connection() as connection:
            return connection.execute(self._adapt(sql), params).fetchall()

    def write(self, statements: Sequence[Statement]) -> None:
        with self._pool.connection() as connection:  # commits on exit, rolls back on error
            for sql, params in statements:
                connection.execute(self._adapt(sql), params)

    def close(self) -> None:
        self._pool.close()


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
    def __init__(self, target: str | Path = ":memory:") -> None:
        """`target` is a SQLite file path, `:memory:`, or a `postgresql://` URL."""
        target = str(target)
        self.backend = "postgres" if is_postgres_url(target) else "sqlite"
        self._db: _Backend = _Postgres(target) if self.backend == "postgres" else _Sqlite(target)

    def close(self) -> None:
        self._db.close()

    # runs

    def start_run(
        self,
        *,
        agent: str,
        scenario: str,
        seed: int,
        experiment_id: str | None = None,
        role: Literal["baseline", "trial"] | None = None,
        trial: int | None = None,
    ) -> str:
        run_id = str(uuid.uuid4())
        self._db.write(
            [
                (
                    "INSERT INTO runs (id, agent, scenario, seed, status, started_at, experiment_id, role, trial) "
                    "VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?)",
                    (run_id, agent, scenario, seed, _now(), experiment_id, role, trial),
                )
            ]
        )
        return run_id

    # experiments: one no-fault baseline run plus repeated trials of a scenario

    def start_experiment(self, *, agent: str, scenario: str, seed: int, trials: int, baseline: bool) -> str:
        experiment_id = str(uuid.uuid4())
        self._db.write(
            [
                (
                    "INSERT INTO experiments (id, agent, scenario, seed, trials, baseline, status, started_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'running', ?)",
                    (experiment_id, agent, scenario, seed, trials, int(baseline), _now()),
                )
            ]
        )
        return experiment_id

    def finish_experiment(self, experiment_id: str, status: Literal["completed", "interrupted"] = "completed") -> None:
        self._db.write(
            [("UPDATE experiments SET status = ?, finished_at = ? WHERE id = ?", (status, _now(), experiment_id))]
        )

    @staticmethod
    def _experiment(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "baseline": bool(row["baseline"])}

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        rows = self._db.read("SELECT * FROM experiments WHERE id = ?", (experiment_id,))
        return self._experiment(rows[0]) if rows else None

    def list_experiments(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._db.read("SELECT * FROM experiments ORDER BY started_at DESC LIMIT ?", (limit,))
        return [self._experiment(row) for row in rows]

    def experiment_runs(self, experiment_id: str) -> list[dict[str, Any]]:
        """The baseline first, then the trials in order."""
        return self._db.read(
            "SELECT * FROM runs WHERE experiment_id = ? ORDER BY role, trial, started_at", (experiment_id,)
        )

    def finish_run(self, run_id: str, *, status: RunStatus, final_answer: str | None = None) -> None:
        self._db.write(
            [
                (
                    "UPDATE runs SET status = ?, final_answer = ?, finished_at = ? WHERE id = ?",
                    (status, final_answer, _now(), run_id),
                )
            ]
        )

    def interrupt_stale_runs(self, older_than_s: float = 600) -> int:
        """Close out runs left as `running` by a process that died mid-run.

        Only runs older than `older_than_s` are touched, so a run that another
        process is still working on is left alone. Returns how many were closed.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=older_than_s)).isoformat()
        stale = self._db.read("SELECT id FROM runs WHERE status = 'running' AND started_at < ?", (cutoff,))
        if stale:
            self._db.write(
                [
                    (
                        "UPDATE runs SET status = 'interrupted', finished_at = ? WHERE id = ? AND status = 'running'",
                        (_now(), row["id"]),
                    )
                    for row in stale
                ]
            )
        # An experiment is stale once it has no run that is still in progress.
        self._db.write(
            [
                (
                    "UPDATE experiments SET status = 'interrupted', finished_at = ? WHERE status = 'running' "
                    "AND started_at < ? AND id NOT IN "
                    "(SELECT experiment_id FROM runs WHERE status = 'running' AND experiment_id IS NOT NULL)",
                    (_now(), cutoff),
                )
            ]
        )
        return len(stale)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._db.read("SELECT * FROM runs WHERE id = ?", (run_id,))
        return rows[0] if rows else None

    def list_runs(self, limit: int = 20, *, standalone: bool = False) -> list[dict[str, Any]]:
        """Newest first. `standalone=True` leaves out runs that belong to an experiment."""
        where = "WHERE experiment_id IS NULL " if standalone else ""
        return self._db.read(f"SELECT * FROM runs {where}ORDER BY started_at DESC LIMIT ?", (limit,))

    # grading

    def complete_run(
        self,
        run_id: str,
        *,
        status: RunStatus,
        final_answer: str | None,
        score: float | None,
        findings: Iterable[Finding],
        judge_status: str | None = None,
    ) -> None:
        """Close a run and store its grade in one transaction.

        Anyone polling the run sees it as running until its score and findings
        are there too, never a finished run with the grade still missing.
        """
        self._db.write(
            [
                (
                    "UPDATE runs SET status = ?, final_answer = ?, finished_at = ? WHERE id = ?",
                    (status, final_answer, _now(), run_id),
                ),
                *self._grade_statements(run_id, score, findings, judge_status),
            ]
        )

    def save_grade(
        self,
        run_id: str,
        score: float | None,
        findings: Iterable[Finding],
        judge_status: str | None = None,
    ) -> None:
        """Store a run's score, findings and judge status, replacing any earlier grade."""
        self._db.write(self._grade_statements(run_id, score, findings, judge_status))

    @staticmethod
    def _grade_statements(
        run_id: str, score: float | None, findings: Iterable[Finding], judge_status: str | None
    ) -> list[Statement]:
        statements: list[Statement] = [("DELETE FROM findings WHERE run_id = ?", (run_id,))]
        for position, f in enumerate(findings):
            statements.append(
                (
                    """INSERT INTO findings
                           (id, run_id, tool_call_id, source, rule, severity, passed, detail, suggestion, rating, position)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (str(uuid.uuid4()), run_id, f.tool_call_id, f.source, f.rule, f.severity,
                     int(f.passed), f.detail, f.suggestion, f.rating, position),
                )
            )
        statements.append(("UPDATE runs SET score = ?, judge_status = ? WHERE id = ?", (score, judge_status, run_id)))
        return statements

    def findings(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._db.read("SELECT * FROM findings WHERE run_id = ? ORDER BY position, id", (run_id,))
        return [{key: (bool(value) if key == "passed" else value) for key, value in row.items() if key != "position"} for row in rows]

    # cached model replies (see agentchaos.runner.llm_agent)

    def cache_get(self, key: str) -> str | None:
        rows = self._db.read("SELECT reply FROM llm_cache WHERE key = ?", (key,))
        return rows[0]["reply"] if rows else None

    def cache_put(self, key: str, reply: str) -> None:
        self._db.write(
            [
                (
                    "INSERT INTO llm_cache (key, reply, created_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (key) DO UPDATE SET reply = excluded.reply",
                    (key, reply, _now()),
                )
            ]
        )

    # tool calls

    def record_call(self, run_id: str, record: ToolCallRecord) -> None:
        self._db.write(
            [
                (
                    """INSERT INTO tool_calls (id, run_id, seq, tool, call_index, request, response, upstream,
                           fault, fault_params, latency_ms, outcome, error, started_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(uuid.uuid4()),
                        run_id,
                        record.seq,
                        record.tool,
                        record.call_index,
                        _dump({"tool": record.tool, "arguments": record.arguments, **record.hints}),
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
            ]
        )

    def tool_calls(self, run_id: str) -> list[dict[str, Any]]:
        calls = self._db.read("SELECT * FROM tool_calls WHERE run_id = ? ORDER BY seq", (run_id,))
        for call in calls:
            for column in ("request", "response", "upstream", "fault_params"):
                call[column] = _load(call[column])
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
