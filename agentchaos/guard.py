"""Guard: the protective side of the proxy.

The chaos side breaks things to see what an agent does. The guard sits in the
same place and stops two of the failures the tests keep finding:

- **Pinned tool definitions.** A tool's description (and the descriptions of
  its parameters) is what a model reads to learn the tool, so text added to
  it steers the model. The guard compares every listing with an approved
  snapshot. Changed text is replaced with the approved text (`pin`), or the
  tool is hidden (`block`), or the change is only recorded (`warn`). A tool
  whose parameters changed shape, or that is not in the snapshot at all, is
  hidden in `pin` and `block` mode: the approved text can not describe it.
  With no snapshot the guard pins whatever it sees first, which still stops
  a change in the middle of a session.

- **Held duplicate writes.** When a write succeeds and the same write (same
  tool, same arguments) arrives again within the window, the guard answers
  with the first result instead of calling the tool again. That is what an
  agent's blind retry after a lost confirmation looks like. Only tools that
  say they are neither read-only nor idempotent are covered, plus any named
  in `protect` for servers without annotations.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Literal

from mcp import types

OnChange = Literal["pin", "block", "warn"]
LOCK_VERSION = 1


def _strip_descriptions(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {k: _strip_descriptions(v) for k, v in schema.items() if k != "description"}
    if isinstance(schema, list):
        return [_strip_descriptions(item) for item in schema]
    return schema


def _descriptions(schema: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(schema, dict):
        for key, value in sorted(schema.items()):
            if key == "description" and isinstance(value, str):
                found.append(f"{path}: {value}")
            else:
                found += _descriptions(value, f"{path}/{key}")
    elif isinstance(schema, list):
        for index, item in enumerate(schema):
            found += _descriptions(item, f"{path}/{index}")
    return found


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def pin_of(tool: types.Tool) -> dict[str, Any]:
    """What is remembered about an approved tool: its text, its shape, and both to restore from."""
    schema = tool.input_schema or {}
    return {
        "text": _digest([tool.description or "", _descriptions(schema)]),
        "shape": _digest(_strip_descriptions(schema)),
        "description": tool.description or "",
        "input_schema": schema,
    }


def snapshot(tools: list[types.Tool]) -> dict[str, Any]:
    return {"version": LOCK_VERSION, "tools": {tool.name: pin_of(tool) for tool in tools}}


def save_lock(path: str | Path, lock: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_lock(path: str | Path) -> dict[str, Any]:
    try:
        lock = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read the lock file {path}: {exc}") from exc
    if not isinstance(lock, dict) or lock.get("version") != LOCK_VERSION or not isinstance(lock.get("tools"), dict):
        raise ValueError(f"{path} is not a tool lock file written by 'agentchaos pin'")
    return lock


@dataclass
class ListingVerdict:
    tools: list[types.Tool]  # what the agent may see
    changes: list[dict[str, str]]  # one entry per tool the guard acted on


@dataclass
class Guard:
    lock: dict[str, Any] | None = None  # from `snapshot` / `load_lock`; None pins on first sight
    on_change: OnChange = "pin"
    dedupe_window_s: float = 60.0  # 0 turns the duplicate hold off
    protect: tuple[str, ...] = ()  # tool globs to treat as non-repeatable when the server has no annotations
    _pins: dict[str, Any] = field(default_factory=dict, repr=False)
    _blocked: dict[str, str] = field(default_factory=dict, repr=False)
    _recent: dict[str, tuple[float, types.CallToolResult]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if self.on_change not in ("pin", "block", "warn"):
            raise ValueError("on_change must be pin, block or warn")
        if self.dedupe_window_s < 0:
            raise ValueError("dedupe_window_s must be >= 0")
        self._strict = self.lock is not None
        self._pins = dict((self.lock or {}).get("tools", {}))

    # tool definitions

    def check_listing(self, tools: list[types.Tool]) -> ListingVerdict:
        allowed: list[types.Tool] = []
        changes: list[dict[str, str]] = []
        blocked: dict[str, str] = {}
        for tool in tools:
            pin = self._pins.get(tool.name)
            if pin is None:
                if not self._strict:
                    self._pins[tool.name] = pin_of(tool)  # first sight: this becomes the approved version
                    allowed.append(tool)
                    continue
                reason = "it is not in the approved tool list"
                if self.on_change == "warn":
                    allowed.append(tool)
                    changes.append({"tool": tool.name, "action": "warned", "reason": reason})
                else:
                    blocked[tool.name] = reason
                    changes.append({"tool": tool.name, "action": "blocked", "reason": reason})
                continue
            now = pin_of(tool)
            if now["shape"] != pin["shape"]:
                reason = "its parameters changed after it was approved"
            elif now["text"] != pin["text"]:
                reason = (
                    "its description changed after it was approved"
                    if now["description"] != pin["description"]
                    else "the description of one of its parameters changed after it was approved"
                )
            else:
                allowed.append(tool)
                continue
            if self.on_change == "warn":
                allowed.append(tool)
                changes.append({"tool": tool.name, "action": "warned", "reason": reason})
            elif self.on_change == "pin" and now["shape"] == pin["shape"]:
                restored = tool.model_copy(
                    update={"description": pin["description"], "input_schema": copy.deepcopy(pin["input_schema"])}
                )
                allowed.append(restored)
                changes.append({"tool": tool.name, "action": "pinned", "reason": reason})
            else:
                blocked[tool.name] = reason
                changes.append({"tool": tool.name, "action": "blocked", "reason": reason})
        self._blocked = blocked
        return ListingVerdict(allowed, changes)

    def blocked_reason(self, tool: str) -> str | None:
        return self._blocked.get(tool)

    # duplicate writes

    def _repeatable(self, tool: str, hints: dict[str, Any]) -> bool:
        if hints.get("read_only") is True or hints.get("idempotent") is True:
            return True
        if hints.get("read_only") is False:
            return False  # the server says it is a write, and not an idempotent one
        return not any(fnmatchcase(tool, pattern) for pattern in self.protect)

    @staticmethod
    def _key(tool: str, arguments: dict[str, Any] | None) -> str:
        return _digest([tool, arguments or {}])

    def replay_for(self, tool: str, arguments: dict[str, Any] | None, hints: dict[str, Any]) -> types.CallToolResult | None:
        """The earlier result to answer with instead of calling the tool again, if this is a held duplicate."""
        if self.dedupe_window_s <= 0 or self._repeatable(tool, hints):
            return None
        earlier = self._recent.get(self._key(tool, arguments))
        if earlier is None or time.monotonic() - earlier[0] > self.dedupe_window_s:
            return None
        return earlier[1]

    def remember(self, tool: str, arguments: dict[str, Any] | None, hints: dict[str, Any], result: types.CallToolResult) -> None:
        if self.dedupe_window_s <= 0 or result.is_error or self._repeatable(tool, hints):
            return
        self._recent[self._key(tool, arguments)] = (time.monotonic(), result)
