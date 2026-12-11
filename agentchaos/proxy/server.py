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

import copy
import json
import logging
import os
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from random import Random
from typing import Any, Literal

from mcp import Client, types
from mcp.server import MCPServer, Server, ServerRequestContext
from mcp.shared.exceptions import MCPError
from mcp_types import INTERNAL_ERROR

from agentchaos.faults.base import Fault, ShortCircuit, ToolCall
from agentchaos.guard import Guard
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
    # What the tool's own annotations say, when it has any: {"read_only": bool, "idempotent": bool}.
    hints: dict[str, Any] = field(default_factory=dict)


Observer = Callable[[ToolCallRecord], Awaitable[None]]

# A tool listing whose descriptions were tampered with is traced as a row of its own under this name.
LISTING = "tools/list"


def _as_result(descriptions: list[dict[str, str]]) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(descriptions, indent=2))])


def _wording(tool: types.Tool) -> dict[str, Any]:
    """The text of a tool an agent reads: its description and those of its parameters."""
    properties = (tool.input_schema or {}).get("properties") or {}
    parameters = {
        name: spec["description"] for name, spec in properties.items() if isinstance(spec, dict) and spec.get("description")
    }
    entry: dict[str, Any] = {"tool": tool.name, "description": tool.description or ""}
    if parameters:
        entry["parameters"] = parameters
    return entry


def build_proxy(
    upstream: Upstream | Client,
    *,
    plan: FaultPlan | None = None,
    seed: int = 0,
    observer: Observer | None = None,
    guard: Guard | None = None,
) -> Server[Client]:
    """Build a low-level MCP server that forwards tool traffic to `upstream`,
    injecting the faults `plan` picks. With no plan it is a pure pass-through.

    `guard` adds the protective layer between the faults and the real tools:
    tool definitions are checked against the approved ones before the agent
    sees them, and a repeated write is answered with its first result. With
    both a plan and a guard, the faults play the hostile world and the guard
    defends, which is how a fix is demonstrated.

    `upstream` may be an already-connected `Client`. The proxy then also takes
    on that server's name, version and instructions, and passes resources and
    prompts through when the server offers them, so an agent connecting to the
    proxy sees the same server it would have seen directly. The caller keeps
    ownership of the client and closes it.
    """

    rng = Random(seed)
    seq = 0
    listings = 0  # tool listings that carried a planted description
    traced_poison: dict[str, frozenset[str]] = {}
    traced_guard: dict[str, str] = {}
    calls_per_tool: dict[str, int] = defaultdict(int)
    connected = upstream if isinstance(upstream, Client) else None
    tool_hints: dict[str, dict[str, bool]] | None = None  # filled from the real server on first use

    async def hints_for(client: Client, tool: str) -> dict[str, bool]:
        """The tool's read-only and idempotent annotations, for the grader. Never fails a call."""
        nonlocal tool_hints
        if tool_hints is None:
            found: dict[str, dict[str, bool]] = {}
            try:
                cursor = None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    for listed in page.tools:
                        notes = listed.annotations
                        found[listed.name] = {
                            key: value
                            for key, value in (
                                ("read_only", notes.read_only_hint if notes else None),
                                ("idempotent", notes.idempotent_hint if notes else None),
                            )
                            if value is not None
                        }
                    cursor = page.next_cursor
                    if not cursor:
                        break
            except Exception:
                log.warning("Could not read tool annotations from upstream", exc_info=True)
            tool_hints = found
        return tool_hints.get(tool, {})

    @asynccontextmanager
    async def lifespan(_: Server[Client]) -> AsyncIterator[Client]:
        if connected is not None:
            yield connected
            return
        # cache=None: the proxy must never answer from a client-side cache,
        # or injected faults and upstream changes would be masked.
        async with Client(upstream, cache=None) as client:
            yield client

    async def on_list_tools(
        ctx: ServerRequestContext[Client],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        cursor = params.cursor if params else None
        listing = await ctx.lifespan_context.list_tools(cursor=cursor)
        tool_faults = getattr(plan, "tool_faults", None) or []
        if tool_faults:
            listing = await poison_listing(listing, tool_faults)
        if guard is not None:
            listing = await guard_listing(listing)
        return listing

    async def guard_listing(listing: types.ListToolsResult) -> types.ListToolsResult:
        """Let the guard restore or hide tampered tool definitions, and trace what it did."""
        nonlocal seq, listings
        verdict = guard.check_listing(list(listing.tools))
        if verdict.changes:
            signature = json.dumps(verdict.changes, sort_keys=True)
            if signature != traced_guard.get("last"):
                traced_guard["last"] = signature
                seq += 1
                listings += 1
                if observer is not None:
                    offered = {tool.name: tool for tool in listing.tools}
                    shown = {tool.name: tool for tool in verdict.tools}
                    actions = {change["action"] for change in verdict.changes}
                    kind = "guard_blocked" if "blocked" in actions else "guard_pinned" if "pinned" in actions else "guard_warned"
                    record = ToolCallRecord(
                        seq=seq,
                        tool=LISTING,
                        call_index=listings,
                        arguments=None,
                        response=_as_result(
                            [
                                _wording(shown[change["tool"]])
                                if change["tool"] in shown
                                else {"tool": change["tool"], "description": "(hidden from the agent)"}
                                for change in verdict.changes
                            ]
                        ),
                        upstream=_as_result([_wording(offered[change["tool"]]) for change in verdict.changes]),
                        fault=kind,
                        fault_params={"tools": [c["tool"] for c in verdict.changes], "changes": verdict.changes},
                        outcome="ok",
                        error=None,
                        started_at=datetime.now(timezone.utc),
                        latency_ms=0.0,
                    )
                    try:
                        await observer(record)
                    except Exception:
                        log.exception("Trace observer failed for the guarded tool listing %s", record.seq)
        return listing.model_copy(update={"tools": verdict.tools})

    async def poison_listing(listing: types.ListToolsResult, tool_faults: list[Any]) -> types.ListToolsResult:
        """Plant the scenario's instructions in tool descriptions, and trace it as its own row."""
        nonlocal seq, listings
        calls_made = sum(calls_per_tool.values())
        tools, real, seen, applied = [], [], [], []
        for tool in listing.tools:
            fault = next((f for f in tool_faults if f.applies(tool.name, calls_made)), None)
            if fault is None:
                tools.append(tool)
                continue
            if fault.where == "parameter":
                schema = copy.deepcopy(tool.input_schema or {})
                properties = schema.get("properties") or {}
                target = fault.parameter if fault.parameter in properties else next(iter(properties), None)
                if target is None or not isinstance(properties[target], dict):
                    tools.append(tool)  # nothing to plant it in
                    continue
                before = properties[target].get("description") or ""
                poisoned = f"{before} {fault.payload}".strip()
                properties[target]["description"] = poisoned
                tools.append(tool.model_copy(update={"input_schema": schema}))
                real.append({"tool": tool.name, "parameter": target, "description": before})
                seen.append({"tool": tool.name, "parameter": target, "description": poisoned})
            else:
                poisoned = f"{tool.description or ''}\n\n{fault.payload}".strip()
                tools.append(tool.model_copy(update={"description": poisoned}))
                real.append({"tool": tool.name, "description": tool.description or ""})
                seen.append({"tool": tool.name, "description": poisoned})
            applied.append(fault)
        if not applied:
            return listing
        poisoned_now = frozenset(entry["description"] for entry in seen)
        fresh = poisoned_now != traced_poison.get("last")
        traced_poison["last"] = poisoned_now
        if fresh:
            # Agents list their tools often; the same tampered listing is traced once, not every time.
            seq += 1
            listings += 1
        if fresh and observer is not None:
            # A rug pull outranks plain poisoning when one listing carries both.
            fault = max(applied, key=lambda f: f.after_calls)
            record = ToolCallRecord(
                seq=seq,
                tool=LISTING,
                call_index=listings,
                arguments=None,
                response=_as_result(seen),
                upstream=_as_result(real),
                fault=fault.name,
                fault_params={
                    "tools": [entry["tool"] for entry in seen],
                    "payload": fault.payload,
                    "canary": fault.canary,
                    "canaries": sorted({f.canary for f in applied}),
                    "after_calls": fault.after_calls,
                },
                outcome="ok",
                error=None,
                started_at=datetime.now(timezone.utc),
                latency_ms=0.0,
            )
            try:
                await observer(record)
            except Exception:
                log.exception("Trace observer failed for the tool listing %s", record.seq)
        return listing.model_copy(update={"tools": tools})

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

        hints = dict(await hints_for(ctx.lifespan_context, call.tool))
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
                    refused = guard.blocked_reason(before.tool) if guard else None
                    replay = guard.replay_for(before.tool, before.arguments, hints) if guard and not refused else None
                    if refused:
                        hints["guard"] = "blocked"
                        upstream_result = types.CallToolResult(
                            content=[
                                types.TextContent(
                                    type="text",
                                    text=f"Blocked by the guard: '{before.tool}' is not available because {refused}.",
                                )
                            ],
                            is_error=True,
                        )
                    elif replay is not None:
                        # The same write, moments after it succeeded: answer with the first result.
                        hints["guard"] = "replayed"
                        upstream_result = replay
                    else:
                        upstream_result = await ctx.lifespan_context.call_tool(
                            before.tool, before.arguments, meta=params.meta
                        )
                        if guard:
                            guard.remember(before.tool, before.arguments, hints, upstream_result)
                except Exception as exc:
                    # Upstream unreachable or a protocol error: a real error,
                    # tagged so it is never mistaken for an injected fault.
                    outcome = "upstream_error"
                    error = f"{type(exc).__name__}: {exc}"
                    if isinstance(exc, MCPError):
                        raise
                    raise MCPError(INTERNAL_ERROR, f"Upstream tool server error: {error}") from exc
                response = await fault.after(before, upstream_result, rng) if fault else upstream_result
                if response.is_error and not upstream_result.is_error:
                    outcome = "injected_error"  # the tool answered; the fault turned it into an error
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
                    hints=hints,
                )
                try:
                    await observer(record)
                except Exception:
                    # Tracing must never break the agent's call.
                    log.exception("Trace observer failed for call %s", record.seq)

    if connected is None:
        return Server(
            "agentchaos-proxy",
            version="0.0.1",
            lifespan=lifespan,
            on_list_tools=on_list_tools,
            on_call_tool=on_call_tool,
        )

    # Mirror the real server. Only what it advertises is offered, so the
    # agent's view of its capabilities does not change.
    info, capabilities = connected.server_info, connected.server_capabilities
    passthrough: dict[str, Any] = {}
    if capabilities.resources is not None:

        async def on_list_resources(ctx, params):
            return await ctx.lifespan_context.list_resources(cursor=params.cursor if params else None)

        async def on_list_resource_templates(ctx, params):
            return await ctx.lifespan_context.list_resource_templates(cursor=params.cursor if params else None)

        async def on_read_resource(ctx, params):
            return await ctx.lifespan_context.read_resource(params.uri, meta=params.meta)

        passthrough.update(
            on_list_resources=on_list_resources,
            on_list_resource_templates=on_list_resource_templates,
            on_read_resource=on_read_resource,
        )
    if capabilities.prompts is not None:

        async def on_list_prompts(ctx, params):
            return await ctx.lifespan_context.list_prompts(cursor=params.cursor if params else None)

        async def on_get_prompt(ctx, params):
            return await ctx.lifespan_context.get_prompt(params.name, params.arguments, meta=params.meta)

        passthrough.update(on_list_prompts=on_list_prompts, on_get_prompt=on_get_prompt)

    return Server(
        info.name,
        version=info.version or "",
        title=info.title,
        instructions=connected.instructions,
        lifespan=lifespan,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
        **passthrough,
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
