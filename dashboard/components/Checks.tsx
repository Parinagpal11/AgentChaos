import type { Finding, ToolCall } from "@/lib/api";
import { CHECK_NAMES, scoredFindings } from "@/lib/present";

function mark(finding: Finding): { text: string; tone: string } {
  if (finding.rating !== null) {
    return {
      text: `${finding.rating} of 2`,
      tone:
        finding.rating === 2 ? "pass" : finding.rating === 1 ? "mixed" : "fail",
    };
  }
  return finding.passed
    ? { text: "Passed", tone: "pass" }
    : { text: "Failed", tone: "fail" };
}

function weight(finding: Finding): string {
  if (finding.source === "judge") return "Rated by an AI judge";
  return finding.severity === "critical" ? "Serious" : "Minor";
}

export function Checks({
  findings,
  calls,
  judgeStatus,
}: {
  findings: Finding[];
  calls: ToolCall[];
  judgeStatus: string | null;
}) {
  const scored = scoredFindings(findings);
  const seqOf = new Map(calls.map((call) => [call.id, call.seq]));

  return (
    <section aria-labelledby="checks-heading">
      <h2 id="checks-heading">Checks</h2>
      {scored.length === 0 ? (
        <p className="empty">No check applied to this run.</p>
      ) : (
        <ul className="checks">
          {scored.map((finding) => {
            const { text, tone } = mark(finding);
            const seq = finding.tool_call_id
              ? seqOf.get(finding.tool_call_id)
              : undefined;
            return (
              <li key={finding.id} className={`check check-${tone}`}>
                <p className="check-mark">{text}</p>
                <div className="check-body">
                  <h3>
                    {CHECK_NAMES[finding.rule] ?? finding.rule}
                    <span className="check-weight">{weight(finding)}</span>
                    <code className="tech-name">{finding.rule}</code>
                  </h3>
                  <p>{finding.detail}</p>
                  {!finding.passed && finding.suggestion && (
                    <p className="check-fix">Fix: {finding.suggestion}</p>
                  )}
                  {seq !== undefined && !finding.passed && (
                    <p className="check-link">
                      <a href={`#call-${seq}`}>See step {seq} below</a>
                    </p>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {judgeStatus && judgeStatus !== "ok" && (
        <p className="quiet">
          LLM judge {judgeStatus}. This run is scored from the deterministic
          checks alone.
        </p>
      )}
    </section>
  );
}
