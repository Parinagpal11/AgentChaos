import Link from "next/link";
import type { ExperimentListing } from "@/lib/api";
import { VERDICT_WORDS, when } from "@/lib/present";

export function ExperimentsTable({
  experiments,
  now,
}: {
  experiments: ExperimentListing[];
  now: number;
}) {
  if (experiments.length === 0) {
    return (
      <p className="empty">
        No experiments yet. Choose more than one trial above to see how often an
        agent holds up, not just whether it did once.
      </p>
    );
  }
  return (
    <div className="table-scroll">
      <table className="runs">
        <thead>
          <tr>
            <th scope="col">Verdict</th>
            <th scope="col">Passed</th>
            <th scope="col">Agent</th>
            <th scope="col">Scenario</th>
            <th scope="col">Started</th>
          </tr>
        </thead>
        <tbody>
          {experiments.map(({ experiment, summary }) => (
            <tr key={experiment.id}>
              <td>
                <Link
                  href={`/experiments/${experiment.id}`}
                  className={`score verdict-${summary.verdict}`}
                >
                  {VERDICT_WORDS[summary.verdict]}
                </Link>
              </td>
              <td>
                {summary.trials_graded === 0
                  ? "n/a"
                  : `${summary.trials_passed} of ${summary.trials_graded}`}
              </td>
              <td>{experiment.agent}</td>
              <td>{experiment.scenario}</td>
              <td>{when(experiment.started_at, now)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
