import Link from "next/link";
import type { Run } from "@/lib/api";
import { statusText, when } from "@/lib/present";

function scoreClass(score: number | null): string {
  if (score === null) return "score-none";
  if (score >= 80) return "score-good";
  if (score >= 50) return "score-mixed";
  return "score-bad";
}

export function RunsTable({ runs, now }: { runs: Run[]; now: number }) {
  if (runs.length === 0) {
    return <p className="empty">No runs yet. Pick a scenario and an agent above, then run it.</p>;
  }
  return (
    <table className="runs">
      <thead>
        <tr>
          <th scope="col">Score</th>
          <th scope="col">Agent</th>
          <th scope="col">Scenario</th>
          <th scope="col">Ended as</th>
          <th scope="col">Started</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => (
          <tr key={run.id}>
            <td>
              <Link href={`/runs/${run.id}`} className={`score ${scoreClass(run.score)}`}>
                {run.score === null ? "n/a" : Math.round(run.score)}
              </Link>
            </td>
            <td>{run.agent}</td>
            <td>{run.scenario}</td>
            <td>{statusText(run.status)}</td>
            <td>{when(run.started_at, now)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
