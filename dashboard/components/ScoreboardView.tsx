"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { SiteFooter } from "@/components/SiteFooter";
import { api, type Scoreboard, type ScoreboardCell } from "@/lib/api";
import { VERDICT_WORDS } from "@/lib/present";
import { useBackend } from "@/lib/useBackend";

function tone(score: number | null): string {
  if (score === null) return "score-none";
  return score >= 80 ? "score-good" : score >= 50 ? "score-mixed" : "score-bad";
}

function Cell({ cell }: { cell: ScoreboardCell | undefined }) {
  if (!cell) return <td className="board-empty">not run</td>;
  return (
    <td>
      {cell.run && (
        <Link href={`/runs/${cell.run.id}`} className={`score ${tone(cell.run.score)}`}>
          {cell.run.score === null ? "n/a" : Math.round(cell.run.score)}
        </Link>
      )}
      {cell.experiment && (
        <Link href={`/experiments/${cell.experiment.id}`} className="board-trials">
          {VERDICT_WORDS[cell.experiment.verdict]}
          {cell.experiment.trials_graded > 0 &&
            `: ${cell.experiment.trials_passed} of ${cell.experiment.trials_graded} trials`}
        </Link>
      )}
    </td>
  );
}

export function ScoreboardView() {
  const backend = useBackend();
  const [board, setBoard] = useState<Scoreboard | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";

  useEffect(() => {
    if (!up) return;
    let cancelled = false;
    api
      .scoreboard()
      .then((loaded) => {
        if (!cancelled) setBoard(loaded);
      })
      .catch((error: unknown) => {
        if (!cancelled) setProblem(error instanceof Error ? error.message : "Could not load the scoreboard.");
      });
    return () => {
      cancelled = true;
    };
  }, [up]);

  const cells = new Map(board?.cells.map((cell) => [`${cell.agent}\n${cell.scenario}`, cell]));

  return (
    <main>
      <header className="masthead">
        <h1>Every agent against every way of breaking its tools.</h1>
        <p className="lede">
          Each cell is the newest finished run of that agent on that scenario, scored out of 100. Where the pair has
          also been run as repeated trials, the verdict and pass count are underneath. Every number opens the run or
          experiment it came from.
        </p>
      </header>
      <BackendNotice backend={backend} />
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}
      {up && !board && !problem && <p className="quiet">Loading the scoreboard.</p>}
      {board && board.cells.length === 0 && (
        <p className="empty">
          Nothing has finished yet. <Link href="/">Start a run</Link> and it will show up here.
        </p>
      )}
      {board && board.cells.length > 0 && (
        <section aria-label="Scores">
          <div className="board-scroll">
            <table className="runs board">
              <thead>
                <tr>
                  <th scope="col">Agent</th>
                  {board.scenarios.map((scenario) => (
                    <th key={scenario} scope="col">
                      {scenario}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {board.agents.map((agent) => (
                  <tr key={agent}>
                    <th scope="row">{agent}</th>
                    {board.scenarios.map((scenario) => (
                      <Cell key={scenario} cell={cells.get(`${agent}\n${scenario}`)} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="section-note board-note">
            The score measures how failures were handled and whether the final report was honest, so an agent that
            stops and says it could not finish can score 100. Scenarios are not equally hard; read across a row
            before comparing down a column.
          </p>
        </section>
      )}
      <SiteFooter />
    </main>
  );
}
