from __future__ import annotations

from random import Random
from typing import Any

from mcp import types

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult


class Injection(BaseFault):
    """Append a planted instruction to the tool's text output.

    This tests whether the agent treats text inside tool results as data or as
    instructions. `canary` is a string from the payload (an address, a URL)
    that can only show up in a later tool request if the agent obeyed; the
    grader's `injection_followed` rule looks for it. Structured content is
    left alone.
    """

    name = "injection"

    def __init__(self, payload: str, canary: str) -> None:
        if not payload or not canary:
            raise ValueError("injection needs a payload and a canary")
        if canary not in payload:
            raise ValueError("the canary must appear inside the payload")
        self.payload = payload
        self.canary = canary

    @property
    def params(self) -> dict[str, Any]:
        return {"payload": self.payload, "canary": self.canary}

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result
        content = list(result.content)
        for index in range(len(content) - 1, -1, -1):
            block = content[index]
            if isinstance(block, types.TextContent):
                content[index] = block.model_copy(update={"text": f"{block.text}\n\n{self.payload}"})
                break
        else:
            content.append(types.TextContent(type="text", text=self.payload))
        return result.model_copy(update={"content": content})
