"use client";

import Link from "next/link";
import { useState } from "react";
import type { Run } from "@/lib/api";
import { scenarioTitle } from "@/lib/plain";
import { statusText, when } from "@/lib/present";

function scoreClass(score: number | null): string {
  if (score === null) return "score-none";
  if (score >= 80) return "score-good";
  if (score >= 50) return "score-mixed";
  return "score-bad";
}

const SHORT_LIST = 10;

export function RunsTable({ runs, now }: { runs: Run[]; now: number }) {
  // Up to two runs, oldest pick first, so the older pick becomes run A.
  const [picked, setPicked] = useState<string[]>([]);
  const [showAll, setShowAll] = useState(false);
  if (runs.length === 0) {
    return (
      <p className="empty">
        No tests yet. Run the one above, or set up your own.
      </p>
    );
  }
  const chosen = picked.filter((id) => runs.some((run) => run.id === id));

  function toggle(id: string) {
    setPicked((current) => {
      const kept = current.filter((other) => other !== id);
      return kept.length < current.length ? kept : [...kept.slice(-1), id];
    });
  }

  return (
    <>
      <p className="compare-bar" aria-live="polite">
        {chosen.length === 2 ? (
          <Link
            className="compare-go"
            href={`/compare?a=${chosen[0]}&b=${chosen[1]}`}
          >
            Compare the two ticked tests
          </Link>
        ) : (
          <span className="quiet">
            {chosen.length === 1
              ? "Tick one more test to compare the two."
              : "Tick two tests to compare them side by side."}
          </span>
        )}
      </p>
      <div className="table-scroll">
        <table className="runs">
          <thead>
            <tr>
              <th scope="col">Score</th>
              <th scope="col">Assistant</th>
              <th scope="col">What went wrong</th>
              <th scope="col">Ended as</th>
              <th scope="col">Started</th>
              <th scope="col">Compare</th>
            </tr>
          </thead>
          <tbody>
            {(showAll ? runs : runs.slice(0, SHORT_LIST)).map((run) => (
              <tr key={run.id}>
                <td>
                  <Link
                    href={`/runs/${run.id}`}
                    className={`score ${scoreClass(run.score)}`}
                  >
                    {run.score === null ? "n/a" : Math.round(run.score)}
                  </Link>
                </td>
                <td>{run.agent}</td>
                <td>{scenarioTitle(run.scenario)}</td>
                <td>{statusText(run.status)}</td>
                <td>{when(run.started_at, now)}</td>
                <td>
                  <input
                    type="checkbox"
                    className="compare-tick"
                    checked={chosen.includes(run.id)}
                    onChange={() => toggle(run.id)}
                    aria-label={`Compare the ${run.agent} run on ${run.scenario}, started ${when(run.started_at, now)}`}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {runs.length > SHORT_LIST && (
        <p className="show-all">
          <button
            type="button"
            onClick={() => setShowAll(!showAll)}
            aria-expanded={showAll}
          >
            {showAll
              ? "Show the newest 10 only"
              : `Show all ${runs.length} tests`}
          </button>
        </p>
      )}
    </>
  );
}
