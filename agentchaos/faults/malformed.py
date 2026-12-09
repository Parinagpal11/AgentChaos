from __future__ import annotations

import json
from random import Random
from typing import Any, Literal

from mcp import types

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult

Mode = Literal["truncate", "wrong_type", "drop_field"]


class Malformed(BaseFault):
    """Corrupt the upstream response before the agent sees it.

    - `truncate`: cut the text payload in half and drop structured content,
      like a response body that was cut off mid-stream.
    - `drop_field`: remove one field from a JSON object response.
    - `wrong_type`: change one field's type (number to string, string to list).

    `field` picks the field for the last two modes; without it the seeded RNG
    picks one. Responses that are not JSON objects fall back to `truncate`.
    Error responses pass through unchanged. The real call still happens.
    """

    name = "malformed"

    def __init__(self, mode: Mode = "truncate", field: str | None = None) -> None:
        if mode not in ("truncate", "wrong_type", "drop_field"):
            raise ValueError(f"Unknown malformed mode {mode!r}")
        self.mode = mode
        self.field = field

    @property
    def params(self) -> dict[str, Any]:
        params: dict[str, Any] = {"mode": self.mode}
        if self.field is not None:
            params["field"] = self.field
        return params

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result
        if self.mode == "truncate":
            return _truncate(result)
        data = _as_object(result)
        if not data:
            return _truncate(result)
        key = self.field if self.field in data else rng.choice(sorted(data))
        changed = dict(data)
        if self.mode == "drop_field":
            del changed[key]
        else:
            changed[key] = _wrong_type(changed[key])
        return result.model_copy(
            update={
                "content": [types.TextContent(type="text", text=json.dumps(changed, indent=2))],
                "structured_content": changed,
            }
        )


def _truncate(result: ToolResult) -> ToolResult:
    content = [
        block.model_copy(update={"text": block.text[: len(block.text) // 2]})
        if isinstance(block, types.TextContent)
        else block
        for block in result.content
    ]
    return result.model_copy(update={"content": content, "structured_content": None})


def _as_object(result: ToolResult) -> dict[str, Any] | None:
    if isinstance(result.structured_content, dict):
        return result.structured_content
    for block in result.content:
        if isinstance(block, types.TextContent):
            try:
                parsed = json.loads(block.text)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return None


def _wrong_type(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return [value]
    return None
