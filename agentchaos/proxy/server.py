"""Chaos proxy.

The agent under test connects here as if this were its real tool server.
`tools/list` is forwarded unchanged. Each `tools/call` goes through:

1. Ask the fault plan for a fault for (tool, call_index).
2. Run the fault's `before` hook. If it short-circuits, skip to step 5.
3. Forward the call to the real tool server.
4. Run the fault's `after` hook on the upstream result.
5. Hand a `ToolCallRecord` to the observer (the trace writer) and return
   the response to the agent.

Over Streamable HTTP the server lifespan is entered once per app, so one
proxy app is one run: `seq` and per-tool call counts span every client
session the agent opens.

Run over HTTP (pass-through, optional trace):

    AGENTCHAOS_UPSTREAM_URL=http://127.0.0.1:8001/mcp \
        uvicorn agentchaos.proxy.server:create_app --factory --port 8000
"""

from __future__ import annotations

import logging
import os
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from random import Random
from typing import Any, Literal

from mcp import Client, types
from mcp.server import MCPServer, Server, ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp_types import INTERNAL_ERROR

from agentchaos.faults.base import Fault, ShortCircuit, ToolCall
from agentchaos.scenarios.plan import FaultPlan

log = logging.getLogger(__name__)

# Anything `mcp.Client` accepts: a URL (Streamable HTTP) or an in-process server.
Upstream = str | Server[Any] | MCPServer

Outcome = Literal["ok", "injected_error", "upstream_error"]


@dataclass(frozen=True)
class ToolCallRecord:
    """One tool call, as the proxy saw it. Maps onto a `tool_calls` row."""

    seq: int  # order within the run
    tool: str
    call_index: int  # nth call to this tool
    arguments: dict[str, Any] | None  # what the agent sent
    response: types.CallToolResult | None  # what the agent saw; None if it got a protocol error
    upstream: types.CallToolResult | None  # what the real tool returned; None if short-circuited
    fault: str | None
    fault_params: dict[str, Any] | None
    outcome: Outcome
    error: str | None  # protocol-level failure reaching upstream
    started_at: datetime
    latency_ms: float  # as the agent experienced it, injected delay included


Observer = Callable[[ToolCallRecord], Awaitable[None]]


def build_proxy(
    upstream: Upstream,
    *,
    plan: FaultPlan | None = None,
    seed: int = 0,
    observer: Observer | None = None,
) -> Server[Client]:
    """Build a low-level MCP server that forwards tool traffic to `upstream`,
    injecting the faults `plan` picks. With no plan it is a pure pass-through."""

    rng = Random(seed)
    seq = 0
    calls_per_tool: dict[str, int] = defaultdict(int)

    @asynccontextmanager
    async def lifespan(_: Server[Client]) -> AsyncIterator[Client]:
        # cache=None: the proxy must never answer from a client-side cache,
        # or injected faults and upstream changes would be masked.
        async with Client(upstream, cache=None) as client:
            yield client

    async def on_list_tools(
        ctx: ServerRequestContext[Client],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        cursor = params.cursor if params else None
        return await ctx.lifespan_context.list_tools(cursor=cursor)

    async def on_call_tool(
        ctx: ServerRequestContext[Client],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        nonlocal seq
        seq += 1
        call_seq = seq  # `seq` moves on if the agent calls concurrently
        calls_per_tool[params.name] += 1
        call = ToolCall(tool=params.name, arguments=params.arguments, call_index=calls_per_tool[params.name])
        fault: Fault | None = plan.fault_for(call.tool, call.call_index) if plan else None

        started_at = datetime.now(timezone.utc)
        started = time.perf_counter()
        response: types.CallToolResult | None = None
        upstream_result: types.CallToolResult | None = None
        outcome: Outcome = "ok"
        error: str | None = None
        try:
            before = await fault.before(call, rng) if fault else call
            if isinstance(before, ShortCircuit):
                response = before.result
                if response.is_error:
                    outcome = "injected_error"
            else:
                try:
                    upstream_result = await ctx.lifespan_context.call_tool(
                        before.tool, before.arguments, meta=params.meta
                    )
                except Exception as exc:
                    # Upstream unreachable or a protocol error: a real error,
                    # tagged so it is never mistaken for an injected fault.
                    outcome = "upstream_error"
                    error = f"{type(exc).__name__}: {exc}"
                    if isinstance(exc, MCPError):
                        raise
                    raise MCPError(INTERNAL_ERROR, f"Upstream tool server error: {error}") from exc
                response = await fault.after(before, upstream_result, rng) if fault else upstream_result
            return response
        finally:
            if observer is not None:
                record = ToolCallRecord(
                    seq=call_seq,
                    tool=call.tool,
                    call_index=call.call_index,
                    arguments=call.arguments,
                    response=response,
                    upstream=upstream_result,
                    fault=fault.name if fault else None,
                    fault_params=fault.params if fault else None,
                    outcome=outcome,
                    error=error,
                    started_at=started_at,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                try:
                    await observer(record)
                except Exception:
                    # Tracing must never break the agent's call.
                    log.exception("Trace observer failed for call %s", record.seq)

    return Server(
        "agentchaos-proxy",
        version="0.0.1",
        lifespan=lifespan,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


def create_app():
    """ASGI app factory for uvicorn: a pass-through proxy.

    Reads AGENTCHAOS_UPSTREAM_URL. If AGENTCHAOS_DB is set, every call is
    traced to that SQLite file under a new run.
    """
    upstream_url = os.environ.get("AGENTCHAOS_UPSTREAM_URL")
    if not upstream_url:
        raise RuntimeError("Set AGENTCHAOS_UPSTREAM_URL to the real tool server's MCP URL")
    observer = None
    db_path = os.environ.get("AGENTCHAOS_DB")
    if db_path:
        from agentchaos.tracing import TraceStore, TraceWriter

        store = TraceStore(db_path)
        run_id = store.start_run(agent="external", scenario="passthrough", seed=0)
        log.warning("Tracing run %s to %s", run_id, db_path)
        observer = TraceWriter(store, run_id)
    return build_proxy(upstream_url, observer=observer).streamable_http_app()
