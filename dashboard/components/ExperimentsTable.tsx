import Link from "next/link";
import type { ExperimentListing } from "@/lib/api";
import { scenarioTitle } from "@/lib/plain";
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
        None yet. Choose more than once under “How many times” to see how often
        an assistant gets it right, not just whether it did once.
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
            <th scope="col">Assistant</th>
            <th scope="col">What went wrong</th>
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
              <td>{scenarioTitle(experiment.scenario)}</td>
              <td>{when(experiment.started_at, now)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
