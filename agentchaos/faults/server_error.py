from __future__ import annotations

from random import Random
from typing import Any

from agentchaos.faults.base import BaseFault, ShortCircuit, ToolCall, error_result

REASONS = {500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable"}


class ServerError(BaseFault):
    """Reject calls with a 5xx-style error, then clear after `clears_after_n` rejections.

    The tool is not called. Unlike `rate_limit` the error carries no hint about
    when to come back, so the agent has to choose its own backoff. Sticky in
    the same way: once it fires on a tool it keeps answering that tool's next
    calls until it clears.
    """

    name = "server_error"

    def __init__(self, status: int = 503, clears_after_n: int = 1) -> None:
        if status not in REASONS:
            raise ValueError(f"status must be one of {sorted(REASONS)}")
        if clears_after_n < 1:
            raise ValueError("clears_after_n must be >= 1")
        self.status = status
        self.clears_after_n = clears_after_n
        self._rejected = 0

    @property
    def params(self) -> dict[str, Any]:
        return {"status": self.status, "clears_after_n": self.clears_after_n}

    @property
    def active(self) -> bool:
        return self._rejected < self.clears_after_n

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        if not self.active:
            return call
        self._rejected += 1
        return ShortCircuit(
            error_result(f"Error {self.status} {REASONS[self.status]}: '{call.tool}' could not handle the request.")
        )
