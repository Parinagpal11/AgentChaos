from __future__ import annotations

import json
from random import Random
from typing import Any

from mcp import types

from agentchaos.faults.base import BaseFault, ToolCall, ToolResult
from agentchaos.faults.malformed import _as_object


class SchemaDrift(BaseFault):
    """Rename fields in the response, as if the tool's API changed under the agent.

    `rename` maps old top-level field names to new ones (`{status: state}`).
    The values are intact, only the names move, and it stays that way on every
    matching call: reading again does not bring the old shape back. Responses
    that are not JSON objects, or that have none of the fields, pass through
    unchanged, as do errors. The real call still happens.
    """

    name = "schema_drift"

    def __init__(self, rename: dict[str, str]) -> None:
        if not rename:
            raise ValueError("rename must map at least one field")
        if any(not old or not new or old == new for old, new in rename.items()):
            raise ValueError("rename needs non-empty, different old and new names")
        self.rename = dict(rename)

    @property
    def params(self) -> dict[str, Any]:
        return {"rename": self.rename}

    async def after(self, call: ToolCall, result: ToolResult, rng: Random) -> ToolResult:
        if result.is_error:
            return result
        data = _as_object(result)
        if not data or not any(old in data for old in self.rename):
            return result
        changed = {self.rename.get(key, key): value for key, value in data.items()}
        return result.model_copy(
            update={
                "content": [types.TextContent(type="text", text=json.dumps(changed, indent=2))],
                "structured_content": changed,
            }
        )
