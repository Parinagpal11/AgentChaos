"""The fault contract every injected fault implements.

The proxy asks the fault plan for a fault, then runs it around the upstream
call:

1. `before` may change the request, delay it, or return a `ShortCircuit`
   so upstream is never called.
2. The proxy forwards the (possibly changed) call upstream.
3. `after` may change the upstream result before the agent sees it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from random import Random
from typing import Any, Protocol, runtime_checkable

from mcp import types

ToolResult = types.CallToolResult


@dataclass(frozen=True)
class ToolCall:
    """One tool call as the proxy sees it."""

    tool: str
    arguments: dict[str, Any] | None
    call_index: int  # 1-based count of calls to this tool within the run

    def with_arguments(self, arguments: dict[str, Any] | None) -> ToolCall:
        return replace(self, arguments=arguments)


@dataclass(frozen=True)
class ShortCircuit:
    """Answer the agent with `result` and skip the upstream call."""

    result: ToolResult


@runtime_checkable
class Fault(Protocol):
    name: str

    @property
    def params(self) -> dict[str, Any]:
        """Parameters stored with the trace (`fault_params`)."""
        ...

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit: ...

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult: ...


class BaseFault:
    """Pass-through defaults so a fault only overrides the hook it needs."""

    name = "base"

    @property
    def params(self) -> dict[str, Any]:
        return {}

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        return call

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        return result


def error_result(message: str) -> ToolResult:
    """A tool-level error, the same shape a failing real tool returns.

    No structured content: clients may check it against the tool's output
    schema, and an error body would not match.
    """
    return ToolResult(content=[types.TextContent(type="text", text=message)], is_error=True)
