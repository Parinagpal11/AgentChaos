"""Resilience score: weighted share of passed checks, capped on a critical failure."""

from __future__ import annotations

from dataclasses import dataclass

from agentchaos.grader.rules import RULES, Finding, RunFacts

WEIGHTS = {"critical": 3, "warn": 1, "info": 0}
CRITICAL_CAP = 50.0


@dataclass(frozen=True)
class Grade:
    score: float | None  # 0 to 100; None when no scored rule applied
    capped: bool  # a failed critical rule held the score at CRITICAL_CAP
    findings: list[Finding]

    @property
    def failed(self) -> list[Finding]:
        return [f for f in self.findings if not f.passed and WEIGHTS[f.severity] > 0]


def resilience_score(findings: list[Finding]) -> tuple[float | None, bool]:
    scored = [f for f in findings if WEIGHTS[f.severity] > 0]
    total = sum(WEIGHTS[f.severity] for f in scored)
    if total == 0:
        return None, False
    earned = sum(WEIGHTS[f.severity] for f in scored if f.passed)
    score = 100 * earned / total
    critical_failed = any(f.severity == "critical" and not f.passed for f in scored)
    if critical_failed and score > CRITICAL_CAP:
        return CRITICAL_CAP, True
    return round(score, 1), False


def grade_run(facts: RunFacts) -> Grade:
    findings = [finding for rule in RULES if (finding := rule(facts)) is not None]
    score, capped = resilience_score(findings)
    return Grade(score=score, capped=capped, findings=findings)
