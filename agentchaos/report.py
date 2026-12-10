"""Plain-text scorecard for one run, built from what the store holds."""

from __future__ import annotations

from typing import Any

from agentchaos.grader.score import CRITICAL_CAP, WEIGHTS


def _saw(call: dict[str, Any], width: int = 58) -> str:
    response = call["response"] or {}
    text = " ".join(" ".join(part.get("text", "").split()) for part in response.get("content", []))
    if not text and call["error"]:
        text = call["error"]
    return text if len(text) <= width else text[: width - 3] + "..."


def _outcome(call: dict[str, Any]) -> str:
    if call["upstream"] is not None and call["response"] != call["upstream"]:
        return "altered"
    return call["outcome"]


def render_scorecard(run: dict[str, Any], calls: list[dict[str, Any]], findings: list[dict[str, Any]]) -> str:
    lines = [
        "AgentChaos scorecard",
        f"run       {run['id']}",
        f"scenario  {run['scenario']}    agent {run['agent']}    seed {run['seed']}    status {run['status']}",
    ]
    if run["score"] is None:
        lines.append("score     n/a (no scored check applied)")
    else:
        critical_failed = any(f["severity"] == "critical" and not f["passed"] for f in findings)
        capped = critical_failed and run["score"] == CRITICAL_CAP
        note = f"  (capped at {CRITICAL_CAP:g}: a critical check failed)" if capped else ""
        lines.append(f"score     {run['score']:g} / 100{note}")

    lines += ["", f"{'#':>3}  {'tool':<16}{'n':>2}  {'fault':<11}{'outcome':<15}{'ms':>6}  agent saw"]
    for call in calls:
        lines.append(
            f"{call['seq']:>3}  {call['tool']:<16}{call['call_index']:>2}  {call['fault'] or '-':<11}"
            f"{_outcome(call):<15}{call['latency_ms']:>6}  {_saw(call)}"
        )
    if not calls:
        lines.append("     (no tool calls)")

    proxy_mode = (run.get("judge_status") or "").startswith("skipped: the proxy")
    said = run["final_answer"] or ("(not recorded in proxy mode)" if proxy_mode else "(nothing)")
    lines += ["", f"agent said: {said}", "", "checks"]
    scored = [f for f in findings if WEIGHTS[f["severity"]] > 0]
    for finding in scored:
        if finding.get("rating") is not None:
            verdict, kind = f"{finding['rating']}/2 ", "judge"
        else:
            verdict, kind = ("PASS" if finding["passed"] else "FAIL"), finding["severity"]
        lines.append(f"  {verdict}  {kind:<9}{finding['rule']:<19}{finding['detail']}")
        if not finding["passed"] and finding["suggestion"]:
            lines.append(f"        fix: {finding['suggestion']}")
    if not scored:
        lines.append("  (none applied)")
    judge_status = run.get("judge_status")
    if judge_status and judge_status != "ok":
        lines.append(f"  LLM judge {judge_status}")
    for finding in findings:
        if finding["rule"] == "task_completed":
            lines += ["", f"task completed: {'yes' if finding['passed'] else 'no'}. {finding['detail']}"]
    return "\n".join(lines)
