from __future__ import annotations

from random import Random

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult


class EmptyResponse(BaseFault):
    """Let the call through and hand the agent a successful response with nothing in it.

    No text, no structured content, no error flag: the "200 OK with an empty
    body" case. The real call still happens. Error responses pass through
    unchanged.
    """

    name = "empty_response"

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result
        return result.model_copy(update={"content": [], "structured_content": None})
