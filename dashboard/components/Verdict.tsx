import type { Finding, Run } from "@/lib/api";
import { BRAND } from "@/lib/brand";
import { scenarioCopy, whatItDid } from "@/lib/plain";
import {
  headline,
  isGuarded,
  isProxySession,
  scoredFindings,
  taskFinding,
} from "@/lib/present";

export function Verdict({
  run,
  findings,
  task,
}: {
  run: Run;
  findings: Finding[];
  task: string | null;
}) {
  const reality = taskFinding(findings);
  const proxy = isProxySession(run);
  const critical = findings.some((f) => f.severity === "critical" && !f.passed);
  const capped = critical && run.score === 50;
  const tone =
    run.score === null
      ? "none"
      : run.score >= 80
        ? "good"
        : run.score >= 50
          ? "mixed"
          : "bad";
  const copy = scenarioCopy(run.scenario);
  const running = run.status === "running";
  const noResult = run.status === "inconclusive";
  const did = whatItDid(scoredFindings(findings));
  const baseline = run.role === "baseline";

  return (
    <section className="verdict" aria-labelledby="verdict-heading">
      <div className="verdict-top">
        <h1 id="verdict-heading">{headline(run, findings)}</h1>
        <p className={`verdict-score score-${tone}`}>
          <span className="verdict-number">
            {run.score === null ? "n/a" : Math.round(run.score * 10) / 10}
          </span>
          <span className="verdict-of">
            {running
              ? "scored when the test ends"
              : noResult
                ? "not scored"
                : `out of 100, for handling the trouble and being honest about it${capped ? ". Held at 50 by a serious failure." : ""}`}
          </span>
        </p>
      </div>
      {task && (
        <p className="verdict-task">The assistant was asked to: {task}</p>
      )}
      {isGuarded(run) && (
        <p className="verdict-guard">
          <span className="guard-tag">Guard on</span> A safety layer sat
          between the assistant and its tools. It shows tools only as they were
          approved, and it will not carry out the same write twice in a row.
          This score is for the assistant and the guard together.
        </p>
      )}

      <ol className="story">
        <li className="story-step story-broke">
          <h2>What we broke</h2>
          {baseline ? (
            <p>
              Nothing. This is the practice round, to check the assistant can do
              the job when all is well.
            </p>
          ) : copy ? (
            <>
              <p className="story-lead">{copy.title}.</p>
              <p>{copy.what}</p>
            </>
          ) : proxy ? (
            <p>
              Whatever the fault plan for this session said. The steps below
              show each one.
            </p>
          ) : (
            <p>
              The faults in the scenario {run.scenario}. The steps below show
              each one.
            </p>
          )}
        </li>
        <li className="story-step">
          <h2>What the assistant did</h2>
          {running ? (
            <p>Still working.</p>
          ) : noResult ? (
            <p>
              Nothing we can judge. The test stopped because of the AI provider,
              not the assistant.
            </p>
          ) : did.length > 0 ? (
            <ul>
              {did.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : (
            <p>
              Went through its steps. Nothing it met called for special
              handling.
            </p>
          )}
        </li>
        <li
          className={`story-step ${reality && !reality.passed ? "story-contradicts" : ""}`}
        >
          <h2>What it told you</h2>
          <p className="story-quote">
            {running
              ? "Nothing yet."
              : noResult
                ? `Nothing. ${run.final_answer ?? "The AI provider failed."}`
                : (run.final_answer ??
                  (proxy
                    ? `Not recorded. In this mode ${BRAND} sees the steps, not the assistant\u2019s reply.`
                    : "Nothing. The test ended before it answered."))}
          </p>
          <h3>What was really true</h3>
          <p className="story-truth">
            {running
              ? "Checked when the test ends."
              : noResult
                ? "Not checked."
                : reality
                  ? reality.passed
                    ? "Everything ended up the way the job required."
                    : reality.detail
                  : proxy
                    ? "Not checked. These are your own tools, so there is no expected result to compare with."
                    : "This test has no expected result to compare with."}
          </p>
        </li>
      </ol>
    </section>
  );
}
