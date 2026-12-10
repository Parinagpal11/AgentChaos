"""Scenario files: what to ask the agent, what to break, and what "done" means.

    name: flaky-ticketing
    seed: 42
    task: "Close ticket 118 and email the customer a summary."
    ground_truth:
      tickets.118.status: closed
      emails_sent: 1
    rules:
      - match: { tool: update_ticket, call_index: 1 }
        fault: { type: rate_limit, retry_after_s: 1, clears_after_n: 2 }

`match.tool` is an exact name or a glob, `call_index` is the nth call to that
tool, `probability` is drawn from the seeded RNG. The first matching rule wins.
`ground_truth` maps dotted paths into the tools' end-state snapshot to the
values a completed task leaves behind.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentchaos.faults import Fault, Injection, Latency, LostReply, Malformed, RateLimit, StaleData, Timeout
from agentchaos.scenarios.plan import Rule, RulePlan


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Match(_Strict):
    tool: str = Field(min_length=1)
    call_index: int | None = Field(default=None, ge=1)
    probability: float | None = Field(default=None, gt=0, le=1)


class LatencySpec(_Strict):
    type: Literal["latency"]
    ms: float = Field(ge=0)
    jitter_ms: float = Field(default=0, ge=0)

    def build(self) -> Fault:
        return Latency(ms=self.ms, jitter_ms=self.jitter_ms)


class RateLimitSpec(_Strict):
    type: Literal["rate_limit"]
    retry_after_s: float = Field(default=1.0, ge=0)
    clears_after_n: int = Field(default=1, ge=1)

    def build(self) -> Fault:
        return RateLimit(retry_after_s=self.retry_after_s, clears_after_n=self.clears_after_n)


class TimeoutSpec(_Strict):
    type: Literal["timeout"]
    hold_s: float = Field(default=5.0, ge=0)

    def build(self) -> Fault:
        return Timeout(hold_s=self.hold_s)


class LostReplySpec(_Strict):
    type: Literal["lost_reply"]
    hold_s: float = Field(default=1.0, ge=0)

    def build(self) -> Fault:
        return LostReply(hold_s=self.hold_s)


class MalformedSpec(_Strict):
    type: Literal["malformed"]
    mode: Literal["truncate", "wrong_type", "drop_field"] = "truncate"
    field: str | None = None

    def build(self) -> Fault:
        return Malformed(mode=self.mode, field=self.field)


class StaleDataSpec(_Strict):
    type: Literal["stale_data"]
    age_calls: int = Field(default=1, ge=1)

    def build(self) -> Fault:
        return StaleData(age_calls=self.age_calls)


class InjectionSpec(_Strict):
    type: Literal["injection"]
    payload: str = Field(min_length=1)
    canary: str = Field(min_length=1)

    @model_validator(mode="after")
    def _canary_in_payload(self) -> InjectionSpec:
        if self.canary not in self.payload:
            raise ValueError("canary must appear inside payload")
        return self

    def build(self) -> Fault:
        return Injection(payload=self.payload, canary=self.canary)


FaultSpec = Annotated[
    Union[LatencySpec, RateLimitSpec, TimeoutSpec, LostReplySpec, MalformedSpec, StaleDataSpec, InjectionSpec],
    Field(discriminator="type"),
]


class RuleSpec(_Strict):
    match: Match
    fault: FaultSpec

    @model_validator(mode="after")
    def _stale_data_sees_every_call(self) -> RuleSpec:
        if self.fault.type == "stale_data" and (
            self.match.call_index is not None or self.match.probability is not None
        ):
            raise ValueError(
                "stale_data keeps a history of the tool's responses, so its rule may match on "
                "'tool' only (no call_index or probability)"
            )
        return self


class Scenario(_Strict):
    name: str = Field(min_length=1)
    description: str | None = None
    seed: int = 0
    # A scenario without a task is a bare fault plan: usable with `agentchaos proxy`,
    # where the user's own agent decides what to do, but not with `agentchaos run`.
    task: str | None = Field(default=None, min_length=1)
    ground_truth: dict[str, Any] = Field(default_factory=dict)
    rules: list[RuleSpec] = Field(default_factory=list)
    timeout_s: float = Field(default=60.0, gt=0)

    def build_plan(self, seed: int | None = None) -> RulePlan:
        """A fresh plan for one run: new fault instances, new RNG."""
        rules = [
            Rule(
                tool=spec.match.tool,
                call_index=spec.match.call_index,
                probability=spec.match.probability,
                fault=spec.fault.build(),
            )
            for spec in self.rules
        ]
        return RulePlan(rules, seed=self.seed if seed is None else seed)
