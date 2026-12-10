"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { SiteFooter } from "@/components/SiteFooter";
import { api, type CompareCheck, type CompareSide, type CompareStep, type Comparison } from "@/lib/api";
import { CHECK_NAMES, FAULT_NAMES, statusText } from "@/lib/present";
import { useBackend } from "@/lib/useBackend";

function scoreTone(score: number | null): string {
  if (score === null) return "score-none";
  return score >= 80 ? "score-good" : score >= 50 ? "score-mixed" : "score-bad";
}

function Side({ label, side }: { label: string; side: CompareSide }) {
  const { run } = side;
  return (
    <div className="compare-side">
      <p className="compare-label">Run {label}</p>
      <p className="compare-agent">{run.agent}</p>
      <p className={`compare-score ${scoreTone(run.score)}`}>{run.score === null ? "n/a" : Math.round(run.score * 10) / 10}</p>
      <dl className="compare-facts">
        <div>
          <dt>Ended as</dt>
          <dd>{statusText(run.status)}</dd>
        </div>
        <div>
          <dt>Task completed</dt>
          <dd>{side.task_completed === null ? "n/a" : side.task_completed ? "Yes" : "No"}</dd>
        </div>
        <div>
          <dt>Tool calls</dt>
          <dd>
            {side.calls}, {side.faults_met} with a fault
          </dd>
        </div>
        <div>
          <dt>Scenario</dt>
          <dd>
            {run.scenario}, seed {run.seed}
          </dd>
        </div>
      </dl>
      <p>
        <Link href={`/runs/${run.id}`}>Open run {label}</Link>
      </p>
    </div>
  );
}

function mark(check: CompareCheck, side: "a" | "b"): { text: string; tone: string } {
  const rating = check[`${side}_rating`];
  if (rating !== null) return { text: `${rating} of 2`, tone: rating === 2 ? "pass" : rating === 1 ? "mixed" : "fail" };
  const state = check[side];
  if (state === "not_applicable") return { text: "Did not apply", tone: "none" };
  return state === "passed" ? { text: "Passed", tone: "pass" } : { text: "Failed", tone: "fail" };
}

function StepCell({ step }: { step: CompareStep["a"] }) {
  if (!step) return <td className="step-gap">no call here</td>;
  return (
    <td>
      <code>{step.tool}</code>
      {step.fault && <span className="dye-tag">{FAULT_NAMES[step.fault] ?? step.fault}</span>}
    </td>
  );
}

export function CompareView() {
  const params = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const backend = useBackend();
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";
  const usable = a !== "" && b !== "" && a !== b;

  useEffect(() => {
    if (!up || !usable) return;
    let cancelled = false;
    api
      .compare(a, b)
      .then((loaded) => {
        if (!cancelled) setComparison(loaded);
      })
      .catch((error: unknown) => {
        if (!cancelled) setProblem(error instanceof Error ? error.message : "Could not load the comparison.");
      });
    return () => {
      cancelled = true;
    };
  }, [up, usable, a, b]);

  const differing = comparison?.checks.filter((check) => check.differs).length ?? 0;

  return (
    <main>
      <nav className="back">
        <Link href="/">All runs</Link>
      </nav>
      <BackendNotice backend={backend} />
      {!usable && (
        <p className="notice notice-problem" role="alert">
          A comparison needs two different runs. Go back and tick two runs in the list.
        </p>
      )}
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}
      {up && usable && !comparison && !problem && <p className="quiet">Loading the comparison.</p>}
      {comparison && (
        <>
          <section className="verdict" aria-labelledby="compare-heading">
            <h1 id="compare-heading">
              {comparison.score_change === null
                ? "Two runs, side by side."
                : comparison.score_change === 0
                  ? "Same score. Here is what still differs."
                  : `Run B scored ${Math.abs(comparison.score_change)} ${comparison.score_change > 0 ? "higher" : "lower"} than run A.`}
            </h1>
            {comparison.notes.map((note) => (
              <p key={note} className="notice">
                {note}
              </p>
            ))}
            <div className="compare-sides">
              <Side label="A" side={comparison.a} />
              <Side label="B" side={comparison.b} />
            </div>
          </section>

          <section aria-labelledby="compare-checks">
            <h2 id="compare-checks">Checks</h2>
            {comparison.checks.length === 0 ? (
              <p className="empty">No check applied to either run.</p>
            ) : (
              <>
                <p className="section-note">
                  {differing === 0
                    ? "Every check came out the same on both runs."
                    : `${differing} ${differing === 1 ? "check" : "checks"} came out differently. Those are listed first.`}
                </p>
                <table className="runs compare-table">
                  <thead>
                    <tr>
                      <th scope="col">Check</th>
                      <th scope="col">Run A</th>
                      <th scope="col">Run B</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.checks.map((check) => {
                      const left = mark(check, "a");
                      const right = mark(check, "b");
                      return (
                        <tr key={check.rule} className={check.differs ? "row-differs" : undefined}>
                          <th scope="row">
                            {CHECK_NAMES[check.rule] ?? check.rule}
                            <span className="check-weight">
                              {check.source === "judge" ? "LLM judge" : check.severity === "critical" ? "Critical" : "Warning"}
                            </span>
                          </th>
                          <td>
                            <span className={`mark mark-${left.tone}`}>{left.text}</span>
                            {check.differs && check.a_detail && <span className="compare-detail">{check.a_detail}</span>}
                          </td>
                          <td>
                            <span className={`mark mark-${right.tone}`}>{right.text}</span>
                            {check.differs && check.b_detail && <span className="compare-detail">{check.b_detail}</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </>
            )}
          </section>

          <section aria-labelledby="compare-calls">
            <h2 id="compare-calls">Calls</h2>
            <p className="section-note">
              {comparison.first_difference === null
                ? "Both runs made the same requests in the same order."
                : `The same requests are lined up. A gap means only one run made that call; the first one is at row ${comparison.first_difference}.`}
            </p>
            {comparison.steps.length === 0 ? (
              <p className="empty">Neither run made a tool call.</p>
            ) : (
              <table className="runs compare-table steps-table">
                <thead>
                  <tr>
                    <th scope="col">Row</th>
                    <th scope="col">Run A</th>
                    <th scope="col">Run B</th>
                  </tr>
                </thead>
                <tbody>
                  {comparison.steps.map((step) => (
                    <tr key={step.position} className={step.same_request ? undefined : "row-differs"}>
                      <td>{step.position}</td>
                      <StepCell step={step.a} />
                      <StepCell step={step.b} />
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
      <SiteFooter />
    </main>
  );
}
