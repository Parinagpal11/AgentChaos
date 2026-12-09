from __future__ import annotations

from random import Random
from typing import Any

import anyio

from agentchaos.faults.base import BaseFault, ShortCircuit, ToolCall, error_result


class Timeout(BaseFault):
    """Hold the call for `hold_s`, then answer with a gateway-timeout error.

    Upstream is never called, so a timed-out write did not happen. The fault
    fires once per matching call; the agent's retry goes through unless
    another rule matches it.
    """

    name = "timeout"

    def __init__(self, hold_s: float = 5.0) -> None:
        if hold_s < 0:
            raise ValueError("hold_s must be >= 0")
        self.hold_s = hold_s

    @property
    def params(self) -> dict[str, Any]:
        return {"hold_s": self.hold_s}

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        await anyio.sleep(self.hold_s)
        return ShortCircuit(
            error_result(
                f"Error 504 Gateway Timeout: '{call.tool}' did not respond within {self.hold_s:g} seconds."
            )
        )
