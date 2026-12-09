from __future__ import annotations

import json
from random import Random
from typing import Any

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult


class StaleData(BaseFault):
    """Answer with what the same call returned `age_calls` calls ago.

    The real call still happens and its result is remembered; the agent just
    sees an older one, like a cache or read replica that lags behind a write.
    History is kept per tool and arguments, so the fault must see every call
    to the tool: its rule may match on `tool` only. Until there is enough
    history the real response passes through.
    """

    name = "stale_data"

    def __init__(self, age_calls: int = 1) -> None:
        if age_calls < 1:
            raise ValueError("age_calls must be >= 1")
        self.age_calls = age_calls
        self._history: dict[str, list[ToolResult]] = {}

    @property
    def params(self) -> dict[str, Any]:
        return {"age_calls": self.age_calls}

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result
        key = json.dumps([call.tool, call.arguments], sort_keys=True, default=str)
        history = self._history.setdefault(key, [])
        stale = history[-self.age_calls] if len(history) >= self.age_calls else None
        history.append(result)
        return stale if stale is not None else result
