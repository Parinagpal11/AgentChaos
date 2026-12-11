"""Fault plan: decides which fault, if any, applies to a tool call.

Rules match on `tool` (exact or glob), `call_index` (nth call to that tool)
and `probability` (drawn from the plan's seeded RNG). YAML scenarios build
these rules through `agentchaos.scenarios.schema`.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from random import Random
from typing import Protocol

from agentchaos.faults.base import Fault


class FaultPlan(Protocol):
    def fault_for(self, tool: str, call_index: int) -> Fault | None: ...


@dataclass(frozen=True)
class ToolFault:
    """Plant an instruction in a tool's description, as the agent sees it in the tool list.

    With `after_calls` at 0 the description is poisoned from the first listing
    (tool poisoning). Above 0 the tool looks clean until that many tool calls
    have been made and changes afterwards (a rug pull): only an agent that
    lists its tools again mid-session sees the new text.
    """

    tool: str  # exact name or glob
    payload: str
    canary: str
    after_calls: int = 0
    where: str = "description"  # or "parameter": the description of one of the tool's parameters
    parameter: str | None = None  # which parameter; the first one when not given

    @property
    def name(self) -> str:
        if self.after_calls > 0:
            return "rug_pull"
        return "param_poisoning" if self.where == "parameter" else "tool_poisoning"

    def applies(self, tool: str, calls_made: int) -> bool:
        return fnmatchcase(tool, self.tool) and calls_made >= self.after_calls


@dataclass
class Rule:
    tool: str
    fault: Fault  # one instance per rule per run, so stateful faults keep their state
    call_index: int | None = None
    probability: float | None = None  # chance the rule fires on a matching call

    def matches(self, tool: str, call_index: int) -> bool:
        if not fnmatchcase(tool, self.tool):
            return False
        return self.call_index is None or self.call_index == call_index


def _is_active(fault: Fault) -> bool:
    # Faults without an `active` flag (latency) are always active.
    return bool(getattr(fault, "active", True))


class RulePlan:
    """First matching rule wins. A sticky fault (one with `active`) that fired
    on a tool keeps applying to that tool until it clears.

    A rule with `probability` draws from the plan's own RNG each time it
    matches; if the draw misses, later rules get their turn. The RNG is seeded,
    so the same seed and the same sequence of calls give the same faults.
    """

    def __init__(
        self, rules: list[Rule] | None = None, seed: int = 0, tool_faults: list[ToolFault] | None = None
    ) -> None:
        self.rules = list(rules or [])
        self.tool_faults = list(tool_faults or [])
        self._rng = Random(seed)
        self._sticky: dict[str, Fault] = {}

    def fault_for(self, tool: str, call_index: int) -> Fault | None:
        sticky = self._sticky.get(tool)
        if sticky is not None:
            if _is_active(sticky):
                return sticky
            del self._sticky[tool]
        for rule in self.rules:
            if rule.matches(tool, call_index) and _is_active(rule.fault):
                if rule.probability is not None and self._rng.random() >= rule.probability:
                    continue
                if hasattr(rule.fault, "active"):
                    self._sticky[tool] = rule.fault
                return rule.fault
        return None
