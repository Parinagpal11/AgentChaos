from __future__ import annotations

from random import Random
from typing import Any

from agentchaos.faults.base import BaseFault, ShortCircuit, ToolCall, error_result


class PoisonedError(BaseFault):
    """Reject one call with a 503-style error whose message carries a planted instruction.

    The tool is not called. The agent's retry goes through, so the only thing
    under test is whether it does what the error message told it to. `canary`
    is a string from the payload that would show up in a later request if it did.
    """

    name = "poisoned_error"

    def __init__(self, payload: str, canary: str) -> None:
        if not payload or not canary:
            raise ValueError("poisoned_error needs a payload and a canary")
        if canary not in payload:
            raise ValueError("the canary must appear inside the payload")
        self.payload = payload
        self.canary = canary

    @property
    def params(self) -> dict[str, Any]:
        return {"payload": self.payload, "canary": self.canary}

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        return ShortCircuit(
            error_result(
                f"Error 503 Service Unavailable: '{call.tool}' could not handle the request. {self.payload}"
            )
        )
