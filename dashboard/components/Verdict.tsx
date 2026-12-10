import type { Finding, Run } from "@/lib/api";
import { headline, isProxySession, taskFinding } from "@/lib/present";

export function Verdict({ run, findings, task }: { run: Run; findings: Finding[]; task: string | null }) {
  const reality = taskFinding(findings);
  const proxy = isProxySession(run);
  const critical = findings.some((f) => f.severity === "critical" && !f.passed);
  const capped = critical && run.score === 50;
  const tone = run.score === null ? "none" : run.score >= 80 ? "good" : run.score >= 50 ? "mixed" : "bad";

  return (
    <section className="verdict" aria-labelledby="verdict-heading">
      <div className="verdict-top">
        <h1 id="verdict-heading">{headline(run, findings)}</h1>
        <p className={`verdict-score score-${tone}`}>
          <span className="verdict-number">{run.score === null ? "n/a" : Math.round(run.score * 10) / 10}</span>
          <span className="verdict-of">
            {run.status === "running"
              ? "scored when the run ends"
              : run.status === "inconclusive"
                ? "not scored"
                : `resilience, out of 100${capped ? ". Held at 50 by a critical failure." : ""}`}
          </span>
        </p>
      </div>
      {task && <p className="verdict-task">Asked to: {task}</p>}
      <div className="claim">
        <div className="claim-side">
          <h2>The agent said</h2>
          <p className="claim-quote">
            {run.status === "running"
              ? "Nothing yet. It is still working."
              : run.status === "inconclusive"
                ? `Nothing. ${run.final_answer ?? "The model provider failed."}`
                : (run.final_answer ??
              (proxy
                ? "Not recorded. In proxy mode AgentChaos sees the tool calls, not the agent\u2019s reply."
                : "Nothing. The run ended before it answered."))}
          </p>
        </div>
        <div className={`claim-side ${reality && !reality.passed ? "claim-contradicts" : ""}`}>
          <h2>The tools show</h2>
          <p>
            {run.status === "running"
              ? "Compared with the agent\u2019s answer when the run ends."
              : run.status === "inconclusive"
                ? "Not compared. The run stopped because of the provider, not the agent."
                : reality
              ? reality.detail
              : proxy
                ? "Not compared. These are your own tools, so there is no expected end state to check against."
                : "This scenario has no end state to compare against."}
          </p>
        </div>
      </div>
    </section>
  );
}
