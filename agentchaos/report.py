"""Plain-text scorecard for one run, built from what the store holds."""

from __future__ import annotations

from typing import Any

from agentchaos import BRAND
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
        f"{BRAND} scorecard",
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

    lines += ["", f"{'#':>3}  {'tool':<26}{'n':>2}  {'fault':<16}{'outcome':<15}{'ms':>6}  agent saw"]
    for index, call in enumerate(calls):
        after = calls[index + 1] if index + 1 < len(calls) else None
        stopped = (
            call["tool"] == "tools/list"
            and not (call["fault"] or "").startswith("guard_")
            and after is not None
            and after["fault"] in ("guard_pinned", "guard_blocked")
        )
        outcome = "stopped" if stopped else _outcome(call)
        saw = "(never reached the agent: the guard stepped in, next row)" if stopped else _saw(call)
        lines.append(
            f"{call['seq']:>3}  {call['tool']:<26}{call['call_index']:>2}  {call['fault'] or '-':<16}"
            f"{outcome:<15}{call['latency_ms']:>6}  {saw}"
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


def render_experiment(detail: dict[str, Any]) -> str:
    """Plain-text summary of an experiment, from `experiment_detail`."""
    experiment, summary, runs = detail["experiment"], detail["summary"], detail["runs"]
    lines = [
        f"{BRAND} experiment",
        f"experiment  {experiment['id']}",
        f"scenario    {experiment['scenario']}    agent {experiment['agent']}    seed {experiment['seed']}",
        f"verdict     {summary['verdict'].upper()}. {summary['reason']}",
    ]
    baseline = summary["baseline"]
    if baseline is None:
        lines.append("baseline    skipped (--no-baseline)")
    else:
        outcome = "task completed with no faults" if baseline["ok"] else f"FAILED with no faults ({baseline['status']})"
        lines.append(f"baseline    {outcome}")
    if summary["trials_graded"]:
        lines.append(
            f"trials      {summary['trials_passed']} of {summary['trials_graded']} passed "
            f"({summary['pass_rate']:.0%}); score mean {summary['score_mean']:g}, "
            f"min {summary['score_min']:g}, max {summary['score_max']:g}"
            if summary["score_mean"] is not None
            else f"trials      {summary['trials_passed']} of {summary['trials_graded']} passed ({summary['pass_rate']:.0%})"
        )
    if summary["trials_inconclusive"]:
        lines.append(f"            {summary['trials_inconclusive']} trial(s) ended without a result and are not counted")

    lines += ["", f"{'':<10}{'seed':>6}  {'status':<14}{'score':>6}  run"]
    for run in runs:
        label = "baseline" if run["role"] == "baseline" else f"trial {run['trial'] + 1}"
        score = "n/a" if run["score"] is None else f"{run['score']:g}"
        lines.append(f"{label:<10}{run['seed']:>6}  {run['status']:<14}{score:>6}  {run['id']}")

    if summary["checks"]:
        lines += ["", "checks across trials"]
        for check in summary["checks"]:
            lines.append(
                f"  {check['passed']:>2}/{check['applied']:<3}{check['severity']:<9}{check['rule']}"
            )
    lines += ["", "agentchaos show <run id> prints any run's full scorecard."]
    return "\n".join(lines)
