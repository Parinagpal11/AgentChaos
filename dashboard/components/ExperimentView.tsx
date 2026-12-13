"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { SiteFooter } from "@/components/SiteFooter";
import { ApiError, api, type ExperimentDetail } from "@/lib/api";
import { agentNameLabel, scenarioTitle } from "@/lib/plain";
import { CHECK_NAMES, VERDICT_HEADLINES, isGuarded, statusText, trialStates, type TrialState } from "@/lib/present";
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
          setProblem("There is no repeated test with this id. It may have been cleared when the server restarted.");
          return;
        }
        misses += 1;
        setProblem(error instanceof Error ? error.message : "Could not load this repeated test.");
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
  const guarded = detail ? isGuarded(detail.experiment) : false;
  const settled = summary ? ["resilient", "flaky", "fragile"].includes(summary.verdict) : false;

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
      {up && !detail && !problem && <p className="quiet">Loading the repeated test.</p>}
      {detail && summary && (
        <>
          <p className="run-meta">
            {agentNameLabel(detail.experiment.agent)}, on the test &ldquo;{scenarioTitle(detail.experiment.scenario)}
            &rdquo;, {detail.experiment.trials} {detail.experiment.trials === 1 ? "time" : "times"}. Started{" "}
            <time dateTime={detail.experiment.started_at}>
              {new Date(detail.experiment.started_at).toLocaleString()}
            </time>
            .
          </p>
          <section className="verdict" aria-labelledby="verdict-heading">
            <div className="verdict-top">
              <h1 id="verdict-heading" className={summary.verdict === "running" ? "live" : undefined}>
                {guarded && summary.verdict === "resilient"
                  ? "Held up every time, with the guard on."
                  : VERDICT_HEADLINES[summary.verdict]}
              </h1>
              <p className="verdict-score">
                <span className="verdict-number">
                  {summary.pass_rate === null ? "n/a" : percent(summary.pass_rate)}
                </span>
                <span className="verdict-of">
                  {summary.trials_graded > 0
                    ? `of ${summary.trials_graded} ${summary.trials_graded === 1 ? "run" : "runs"} got through`
                    : "no run finished yet"}
                </span>
              </p>
            </div>
            <p className="verdict-task">
              {settled
                ? `${summary.trials_passed} of ${summary.trials_graded} runs finished with nothing serious going wrong.`
                : summary.reason}
            </p>
            {detail.task && <p className="verdict-task">The assistant was asked to: {detail.task}</p>}
            {guarded && (
              <p className="verdict-guard">
                <span className="guard-tag">Guard on</span> A safety layer sat between the assistant and its tools in
                every run. This result is for the assistant and the guard together, and a pass may be the
                guard&rsquo;s doing. Open a run to see what the guard did.
              </p>
            )}
          </section>

          <section aria-labelledby="trials-heading">
            <h2 id="trials-heading">Each run</h2>
            <p className="section-note">
              The same test, run several times. A run gets through when nothing serious goes wrong. An AI model
              answers a little differently each time, which is why one run is not enough.
            </p>
            <ol className="trials">
              {states.map(({ state, run }, index) => (
                <li key={index} className={`trial trial-${state}`}>
                  <span className="trial-name">Run {index + 1}</span>
                  <span className="trial-state">{STATE_WORDS[state]}</span>
                  {run && state !== "waiting" ? (
                    <Link href={`/runs/${run.id}`}>
                      {run.score === null ? "See what happened" : `Score ${Math.round(run.score)}, see what happened`}
                    </Link>
                  ) : (
                    <span className="quiet">{state === "waiting" ? "Not started" : "Did not run"}</span>
                  )}
                </li>
              ))}
            </ol>
            {summary.score_mean !== null && (
              <p className="quiet trials-scores">
                Scores across these runs: average {summary.score_mean}, lowest {summary.score_min}, highest{" "}
                {summary.score_max}.
              </p>
            )}
          </section>

          <section aria-labelledby="baseline-heading">
            <h2 id="baseline-heading">Practice round</h2>
            {!detail.experiment.baseline ? (
              <p className="empty">Skipped for this test.</p>
            ) : !baseline ? (
              <p className="empty">Not started yet.</p>
            ) : (
              <p className={`baseline ${baseline.passed === false ? "baseline-failed" : ""}`}>
                {baseline.status === "running"
                  ? "Doing the job once with nothing broken, to check the assistant can do it at all."
                  : baseline.passed
                    ? "With nothing broken, the assistant did the job. So any failure in the runs comes from what we broke."
                    : baseline.status === "inconclusive"
                      ? "The AI provider failed during the practice round, so there is nothing to compare the runs with."
                      : `Even with nothing broken, the assistant did not do the job (${statusText(baseline.status).toLowerCase()}). The runs were skipped.`}{" "}
                <Link href={`/runs/${baseline.id}`}>See the practice round</Link>
              </p>
            )}
          </section>

          {summary.checks.length > 0 && (
            <section aria-labelledby="tally-heading">
              <h2 id="tally-heading">What was checked</h2>
              <table className="runs tally">
                <thead>
                  <tr>
                    <th scope="col">Check</th>
                    <th scope="col">How serious</th>
                    <th scope="col">Passed</th>
                    <th scope="col" aria-label="Share passed" />
                  </tr>
                </thead>
                <tbody>
                  {summary.checks.map((check) => (
                    <tr key={check.rule}>
                      <td>{CHECK_NAMES[check.rule] ?? check.rule}</td>
                      <td>{check.rule.startsWith("judge_") ? "Rated by an AI judge" : check.severity === "critical" ? "Serious" : "Minor"}</td>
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
