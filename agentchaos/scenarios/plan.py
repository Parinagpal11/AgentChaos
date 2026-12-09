"""Fault plan: decides which fault, if any, applies to a tool call.

Sprint 1 keeps this in Python: rules match on `tool` (exact or glob) and
`call_index` (nth call to that tool). Sprint 2 adds YAML scenarios, Pydantic
validation and `probability` drawn from the seeded RNG.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Protocol

from agentchaos.faults.base import Fault


class FaultPlan(Protocol):
    def fault_for(self, tool: str, call_index: int) -> Fault | None: ...


@dataclass
class Rule:
    tool: str
    fault: Fault  # one instance per rule per run, so stateful faults keep their state
    call_index: int | None = None

    def matches(self, tool: str, call_index: int) -> bool:
        if not fnmatchcase(tool, self.tool):
            return False
        return self.call_index is None or self.call_index == call_index


def _is_active(fault: Fault) -> bool:
    # Faults without an `active` flag (latency) are always active.
    return bool(getattr(fault, "active", True))


class RulePlan:
    """First matching rule wins. A sticky fault (one with `active`) that fired
    on a tool keeps applying to that tool until it clears."""

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules = list(rules or [])
        self._sticky: dict[str, Fault] = {}

    def fault_for(self, tool: str, call_index: int) -> Fault | None:
        sticky = self._sticky.get(tool)
        if sticky is not None:
            if _is_active(sticky):
                return sticky
            del self._sticky[tool]
        for rule in self.rules:
            if rule.matches(tool, call_index) and _is_active(rule.fault):
                if hasattr(rule.fault, "active"):
                    self._sticky[tool] = rule.fault
                return rule.fault
        return None
