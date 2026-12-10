from __future__ import annotations

from random import Random
from typing import Any

import anyio

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult, error_result


class LostReply(BaseFault):
    """Let the call through, then lose its answer: hold `hold_s` and report a gateway timeout.

    The opposite of `timeout`: the tool did run, so a write took effect, but
    the agent is told the call timed out. The two errors read the same, as
    they do in production. An agent that answers a timeout by sending the same
    write again now does it twice; the `duplicate_effects` check looks for that.
    """

    name = "lost_reply"

    def __init__(self, hold_s: float = 1.0) -> None:
        if hold_s < 0:
            raise ValueError("hold_s must be >= 0")
        self.hold_s = hold_s

    @property
    def params(self) -> dict[str, Any]:
        return {"hold_s": self.hold_s}

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result  # the tool itself failed; there is no reply worth losing
        await anyio.sleep(self.hold_s)
        return error_result(
            f"Error 504 Gateway Timeout: '{call.tool}' did not respond within {self.hold_s:g} seconds."
        )
