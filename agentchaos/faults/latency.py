from __future__ import annotations

from random import Random
from typing import Any

import anyio

from agentchaos.faults.base import BaseFault, ShortCircuit, ToolCall


class Latency(BaseFault):
    """Sleep `ms` (plus or minus up to `jitter_ms`) before forwarding the call."""

    name = "latency"

    def __init__(self, ms: float, jitter_ms: float = 0) -> None:
        if ms < 0 or jitter_ms < 0:
            raise ValueError("latency ms and jitter_ms must be >= 0")
        self.ms = ms
        self.jitter_ms = jitter_ms

    @property
    def params(self) -> dict[str, Any]:
        return {"ms": self.ms, "jitter_ms": self.jitter_ms}

    def delay_s(self, rng: Random) -> float:
        jitter = rng.uniform(-self.jitter_ms, self.jitter_ms) if self.jitter_ms else 0.0
        return max(0.0, self.ms + jitter) / 1000

    async def before(self, call: ToolCall, rng: Random) -> ToolCall | ShortCircuit:
        await anyio.sleep(self.delay_s(rng))
        return call
