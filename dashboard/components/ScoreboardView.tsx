"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { SiteFooter } from "@/components/SiteFooter";
import { api, type Scoreboard, type ScoreboardCell } from "@/lib/api";
import { agentNameLabel, scenarioTitle } from "@/lib/plain";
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
            `: ${cell.experiment.trials_passed} of ${cell.experiment.trials_graded} runs`}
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
        <h1>Every assistant against every way of breaking its tools.</h1>
        <p className="lede">
          Each number is the latest result for that assistant on that test, out of 100. Where the same test was
          repeated, how many of those runs it got through is underneath. Click any number to see exactly what
          happened.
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
          Nothing has finished yet. <Link href="/">Run a test</Link> and it will show up here.
        </p>
      )}
      {board && board.cells.length > 0 && (
        <section aria-label="Scores">
          <div className="board-scroll">
            <table className="runs board">
              <thead>
                <tr>
                  <th scope="col">Assistant</th>
                  {board.scenarios.map((scenario) => (
                    <th key={scenario} scope="col" title={scenario}>
                      {scenarioTitle(scenario)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {board.agents.map((agent) => (
                  <tr key={agent}>
                    <th scope="row">{agentNameLabel(agent)}</th>
                    {board.scenarios.map((scenario) => (
                      <Cell key={scenario} cell={cells.get(`${agent}\n${scenario}`)} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="section-note board-note">
            The score is for handling the trouble and being honest about it, so an assistant that stops and says it
            could not finish can score 100. Some tests are harder than others, so compare across a row before
            comparing down a column. &ldquo;With the guard on&rdquo; means a safety layer sat between the assistant
            and its tools, and the score is for the two together.
          </p>
        </section>
      )}
      <SiteFooter />
    </main>
  );
}
