"""Put two stored runs side by side: what differs in the verdict, the checks and the calls.

Meant for "same scenario, two agents" (or the same agent before and after a
change). Comparing runs of different scenarios or seeds still works, and the
result says so, because then the faults were not the same.
"""

from __future__ import annotations

import json
from difflib import SequenceMatcher
from typing import Any

from agentchaos import BRAND
from agentchaos.grader.score import WEIGHTS
from agentchaos.tracing import TraceStore


def _side(store: TraceStore, run: dict[str, Any]) -> dict[str, Any]:
    findings = store.findings(run["id"])
    done = next((f["passed"] for f in findings if f["rule"] == "task_completed"), None)
    calls = store.tool_calls(run["id"])
    return {
        "run": run,
        "task_completed": done,
        "calls": len(calls),
        "faults_met": sum(1 for c in calls if c["fault"]),
        "_findings": findings,
        "_calls": calls,
    }


def _state(finding: dict[str, Any] | None) -> str:
    if finding is None:
        return "not_applicable"
    return "passed" if finding["passed"] else "failed"


def _step(call: dict[str, Any] | None) -> dict[str, Any] | None:
    if call is None:
        return None
    altered = call["upstream"] is not None and call["response"] != call["upstream"]
    return {
        "seq": call["seq"],
        "tool": call["tool"],
        "arguments": (call["request"] or {}).get("arguments"),
        "fault": call["fault"],
        "outcome": "altered" if altered else call["outcome"],
    }


def compare_runs(store: TraceStore, a_id: str, b_id: str) -> dict[str, Any] | None:
    """None if either run does not exist."""
    run_a, run_b = store.get_run(a_id), store.get_run(b_id)
    if run_a is None or run_b is None:
        return None
    a, b = _side(store, run_a), _side(store, run_b)

    notes = []
    if run_a["scenario"] != run_b["scenario"]:
        notes.append("These runs used different scenarios, so they did not face the same faults.")
    elif run_a["seed"] != run_b["seed"]:
        notes.append("These runs used different seeds, so faults that fire by chance may have fallen differently.")
    for label, run in (("A", run_a), ("B", run_b)):
        if run["status"] == "running":
            notes.append(f"Run {label} is still running; this comparison will change.")
        elif run["status"] in ("inconclusive", "interrupted"):
            notes.append(f"Run {label} ended without a result ({run['status']}), so it has no checks to compare.")

    by_rule_a = {f["rule"]: f for f in a["_findings"] if WEIGHTS[f["severity"]] > 0}
    by_rule_b = {f["rule"]: f for f in b["_findings"] if WEIGHTS[f["severity"]] > 0}
    order = list(dict.fromkeys([*by_rule_a, *by_rule_b]))
    checks = []
    for rule in order:
        fa, fb = by_rule_a.get(rule), by_rule_b.get(rule)
        sample = fa or fb
        checks.append(
            {
                "rule": rule,
                "severity": sample["severity"],
                "source": sample["source"],
                "a": _state(fa),
                "b": _state(fb),
                "a_rating": fa["rating"] if fa else None,
                "b_rating": fb["rating"] if fb else None,
                "a_detail": fa["detail"] if fa else None,
                "b_detail": fb["detail"] if fb else None,
                "differs": _state(fa) != _state(fb) or (fa or {}).get("rating") != (fb or {}).get("rating"),
            }
        )
    checks.sort(key=lambda c: (not c["differs"], -WEIGHTS[c["severity"]]))

    # Line the two call sequences up so that an extra call on one side shows as
    # a gap on the other, instead of pushing every later call out of step.
    keys_a = [json.dumps([c["tool"], (c["request"] or {}).get("arguments")], sort_keys=True) for c in a["_calls"]]
    keys_b = [json.dumps([c["tool"], (c["request"] or {}).get("arguments")], sort_keys=True) for c in b["_calls"]]
    pairs: list[tuple[int | None, int | None]] = []
    for tag, a0, a1, b0, b1 in SequenceMatcher(None, keys_a, keys_b, autojunk=False).get_opcodes():
        if tag == "equal":
            pairs += zip(range(a0, a1), range(b0, b1))
        else:
            pairs += [(i, None) for i in range(a0, a1)]
            pairs += [(None, j) for j in range(b0, b1)]
    steps = []
    first_difference = None
    for position, (i, j) in enumerate(pairs, start=1):
        same = i is not None and j is not None
        if not same and first_difference is None:
            first_difference = position
        steps.append(
            {
                "position": position,
                "a": _step(a["_calls"][i]) if i is not None else None,
                "b": _step(b["_calls"][j]) if j is not None else None,
                "same_request": same,
            }
        )

    score_a, score_b = run_a["score"], run_b["score"]
    return {
        "a": {k: v for k, v in a.items() if not k.startswith("_")},
        "b": {k: v for k, v in b.items() if not k.startswith("_")},
        "notes": notes,
        "score_change": None if score_a is None or score_b is None else round(score_b - score_a, 1),
        "checks": checks,
        "steps": steps,
        "first_difference": first_difference,  # 1-based row where one agent made a call the other did not
    }


def render_comparison(comparison: dict[str, Any]) -> str:
    a, b = comparison["a"], comparison["b"]

    def score(side: dict[str, Any]) -> str:
        return "n/a" if side["run"]["score"] is None else f"{side['run']['score']:g}"

    def done(side: dict[str, Any]) -> str:
        return {True: "yes", False: "no", None: "n/a"}[side["task_completed"]]

    lines = [f"{BRAND} comparison", f"{'':<16}{'A':<34}{'B':<34}"]
    rows = [
        ("run", a["run"]["id"][:8], b["run"]["id"][:8]),
        ("agent", a["run"]["agent"], b["run"]["agent"]),
        ("scenario", a["run"]["scenario"], b["run"]["scenario"]),
        ("seed", a["run"]["seed"], b["run"]["seed"]),
        ("status", a["run"]["status"], b["run"]["status"]),
        ("score", score(a), score(b)),
        ("task completed", done(a), done(b)),
        ("tool calls", a["calls"], b["calls"]),
        ("faults met", a["faults_met"], b["faults_met"]),
    ]
    lines += [f"{name:<16}{str(left)[:32]:<34}{str(right)[:32]:<34}" for name, left, right in rows]
    lines += [f"note: {note}" for note in comparison["notes"]]

    words = {"passed": "PASS", "failed": "FAIL", "not_applicable": "-"}

    def mark(check: dict[str, Any], side: str) -> str:
        rating = check[f"{side}_rating"]
        return f"{rating}/2" if rating is not None else words[check[side]]

    lines += ["", "checks (differences first)"]
    for check in comparison["checks"]:
        flag = "*" if check["differs"] else " "
        lines.append(f" {flag} {check['rule']:<20}{mark(check, 'a'):<8}{mark(check, 'b'):<8}{check['severity']}")
    if not comparison["checks"]:
        lines.append("   (no check applied to either run)")

    def cell(step: dict[str, Any] | None) -> str:
        if step is None:
            return "-"
        fault = f" [{step['fault']}: {step['outcome']}]" if step["fault"] else ""
        return f"{step['tool']}{fault}"

    lines += ["", "calls"]
    for step in comparison["steps"]:
        flag = " " if step["same_request"] else "*"
        lines.append(f" {flag}{step['position']:>3}  {cell(step['a'])[:38]:<40}{cell(step['b'])[:38]}")
    if comparison["first_difference"] is None:
        lines.append("   The two runs made the same requests in the same order.")
    else:
        lines.append(f"   They first part ways at row {comparison['first_difference']} (marked *: a call only one side made).")
    return "\n".join(lines)
