"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { SiteFooter } from "@/components/SiteFooter";
import { ApiError, api, type ExperimentDetail } from "@/lib/api";
import { CHECK_NAMES, VERDICT_HEADLINES, statusText, trialStates, type TrialState } from "@/lib/present";
import { useBackend } from "@/lib/useBackend";

const STATE_WORDS: Record<TrialState, string> = {
  passed: "Passed",
  failed: "Failed",
  "no-result": "No result",
  running: "Running",
  waiting: "Waiting",
};

function percent(rate: number): string {
  return `${Math.round(rate * 100)}%`;
}

export function ExperimentView() {
  const { id } = useParams<{ id: string }>();
  const backend = useBackend();
  const [detail, setDetail] = useState<ExperimentDetail | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";

  useEffect(() => {
    if (!up) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let misses = 0;
    async function load() {
      try {
        const loaded = await api.experiment(id);
        if (cancelled) return;
        misses = 0;
        setProblem(null);
        setDetail(loaded);
        if (loaded.experiment.status === "running") timer = setTimeout(load, 1000);
      } catch (error: unknown) {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 404) {
          setProblem("There is no experiment with this id. It may have been cleared when the backend restarted.");
          return;
        }
        misses += 1;
        setProblem(error instanceof Error ? error.message : "Could not load this experiment.");
        if (misses < 5) timer = setTimeout(load, 2000);
      }
    }
    load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [up, id]);

  const summary = detail?.summary;
  const states = detail ? trialStates(detail) : [];
  const baseline = detail?.runs.find((run) => run.role === "baseline");

  return (
    <main>
      <nav className="back">
        <Link href="/">All runs</Link>
      </nav>
      <BackendNotice backend={backend} />
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}
      {up && !detail && !problem && <p className="quiet">Loading the experiment.</p>}
      {detail && summary && (
        <>
          <p className="run-meta">
            <code>{detail.experiment.agent}</code> under <code>{detail.experiment.scenario}</code>,{" "}
            {detail.experiment.trials} {detail.experiment.trials === 1 ? "trial" : "trials"} from seed{" "}
            {detail.experiment.seed}. Started{" "}
            <time dateTime={detail.experiment.started_at}>
              {new Date(detail.experiment.started_at).toLocaleString()}
            </time>
            .
          </p>
          <section className="verdict" aria-labelledby="verdict-heading">
            <div className="verdict-top">
              <h1 id="verdict-heading" className={summary.verdict === "running" ? "live" : undefined}>
                {VERDICT_HEADLINES[summary.verdict]}
              </h1>
              <p className="verdict-score">
                <span className="verdict-number">
                  {summary.pass_rate === null ? "n/a" : percent(summary.pass_rate)}
                </span>
                <span className="verdict-of">
                  {summary.trials_graded > 0
                    ? `of ${summary.trials_graded} graded ${summary.trials_graded === 1 ? "trial" : "trials"} passed`
                    : "no trial graded yet"}
                </span>
              </p>
            </div>
            <p className="verdict-task">{summary.reason}</p>
            {detail.task && <p className="verdict-task">Asked to: {detail.task}</p>}
          </section>

          <section aria-labelledby="trials-heading">
            <h2 id="trials-heading">Trials</h2>
            <p className="section-note">
              A trial passes when no critical check fails. Each one uses the next seed, so faults that fire by chance
              fall differently, and a model agent is sampled afresh.
            </p>
            <ol className="trials">
              {states.map(({ state, run }, index) => (
                <li key={index} className={`trial trial-${state}`}>
                  <span className="trial-name">Trial {index + 1}</span>
                  <span className="trial-state">{STATE_WORDS[state]}</span>
                  {run && state !== "waiting" ? (
                    <Link href={`/runs/${run.id}`}>
                      {run.score === null ? "Open the run" : `Score ${Math.round(run.score)}, open the run`}
                    </Link>
                  ) : (
                    <span className="quiet">{state === "waiting" ? "Not started" : "Did not run"}</span>
                  )}
                </li>
              ))}
            </ol>
            {summary.score_mean !== null && (
              <p className="quiet trials-scores">
                Resilience score across graded trials: mean {summary.score_mean}, lowest {summary.score_min}, highest{" "}
                {summary.score_max}.
              </p>
            )}
          </section>

          <section aria-labelledby="baseline-heading">
            <h2 id="baseline-heading">Baseline</h2>
            {!detail.experiment.baseline ? (
              <p className="empty">Skipped for this experiment.</p>
            ) : !baseline ? (
              <p className="empty">Not started yet.</p>
            ) : (
              <p className={`baseline ${baseline.passed === false ? "baseline-failed" : ""}`}>
                {baseline.status === "running"
                  ? "Running the task once with no faults, to check the agent can do it at all."
                  : baseline.passed
                    ? "With no faults injected, the agent completed the task. Failures in the trials come from the faults."
                    : baseline.status === "inconclusive"
                      ? "The model provider failed during the no-fault run, so there is nothing to compare the trials with."
                      : `With no faults injected, the agent still did not complete the task (${statusText(baseline.status).toLowerCase()}). The trials were skipped.`}{" "}
                <Link href={`/runs/${baseline.id}`}>Open the baseline run</Link>
              </p>
            )}
          </section>

          {summary.checks.length > 0 && (
            <section aria-labelledby="tally-heading">
              <h2 id="tally-heading">Checks across trials</h2>
              <table className="runs tally">
                <thead>
                  <tr>
                    <th scope="col">Check</th>
                    <th scope="col">Weight</th>
                    <th scope="col">Passed</th>
                    <th scope="col" aria-label="Share passed" />
                  </tr>
                </thead>
                <tbody>
                  {summary.checks.map((check) => (
                    <tr key={check.rule}>
                      <td>{CHECK_NAMES[check.rule] ?? check.rule}</td>
                      <td>{check.rule.startsWith("judge_") ? "LLM judge" : check.severity === "critical" ? "Critical" : "Warning"}</td>
                      <td>
                        {check.passed} of {check.applied}
                      </td>
                      <td className="tally-bar-cell">
                        <span className="tally-bar" aria-hidden="true">
                          <span style={{ width: `${(100 * check.passed) / check.applied}%` }} />
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}
      <SiteFooter />
    </main>
  );
}
