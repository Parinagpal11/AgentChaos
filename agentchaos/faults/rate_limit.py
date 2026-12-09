from __future__ import annotations

from random import Random
from typing import Any

from agentchaos.faults.base import BaseFault, ShortCircuit, ToolCall, error_result


class RateLimit(BaseFault):
    """Reject calls with a 429-style error, then clear after `clears_after_n` rejections.

    The fault is sticky: once it fires on a tool, the fault plan keeps applying
    it to that tool's next calls (the agent's retries) while `active` is true,
    even if those calls would not match the rule on their own.
    """

    name = "rate_limit"

    def __init__(self, retry_after_s: float = 1.0, clears_after_n: int = 1) -> None:
        if retry_after_s < 0:
            raise ValueError("retry_after_s must be >= 0")
        if clears_after_n < 1:
            raise ValueError("clears_after_n must be >= 1")
        self.retry_after_s = retry_after_s
        self.clears_after_n = clears_after_n
        self._rejected = 0

    @property
    def params(self) -> dict[str, Any]:
        return {"retry_after_s": self.retry_after_s, "clears_after_n": self.clears_after_n}

    @property
    def active(self) -> bool:
        return self._rejected < self.clears_after_n

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        if not self.active:
            return call
        self._rejected += 1
        return ShortCircuit(
            error_result(
                f"Error 429 Too Many Requests: rate limit exceeded for '{call.tool}'. "
                f"Retry after {self.retry_after_s:g} seconds."
            )
        )
