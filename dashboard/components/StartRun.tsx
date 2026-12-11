"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Agent, type Scenario } from "@/lib/api";
import { agentLabel, scenarioCopy, scenarioTitle } from "@/lib/plain";
import { FAULT_NAMES } from "@/lib/present";

export function StartRun({
  scenarios,
  agents,
}: {
  scenarios: Scenario[];
  agents: Agent[];
}) {
  const router = useRouter();
  const [scenario, setScenario] = useState(scenarios[0]?.name ?? "");
  const [agent, setAgent] = useState(agents[0]?.id ?? "");
  const [trials, setTrials] = useState(1);
  const [guard, setGuard] = useState(false);
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const chosen = scenarios.find((item) => item.name === scenario);
  const chosenAgent = agents.find((item) => item.id === agent);

  async function start(event: React.FormEvent) {
    event.preventDefault();
    setRunning(true);
    setProblem(null);
    try {
      if (trials > 1) {
        const { experiment } = await api.startExperiment({
          agent,
          scenario,
          trials,
          guard,
        });
        router.push(`/experiments/${experiment.id}`);
      } else {
        const { run } = await api.startRun({ agent, scenario, guard });
        router.push(`/runs/${run.id}`);
      }
    } catch (error) {
      setProblem(
        error instanceof Error
          ? error.message
          : "The run could not be started.",
      );
    } finally {
      // The router keeps this page's state while another page is open, so the
      // form must not come back still showing "Running".
      setRunning(false);
    }
  }

  return (
    <form className="start" onSubmit={start}>
      <div className="start-fields">
        <label>
          <span>What goes wrong</span>
          <select
            value={scenario}
            onChange={(event) => setScenario(event.target.value)}
            disabled={running}
          >
            {scenarios.map((item) => (
              <option key={item.name} value={item.name}>
                {scenarioTitle(item.name)}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Which assistant</span>
          <select
            value={agent}
            onChange={(event) => setAgent(event.target.value)}
            disabled={running}
          >
            {agents.map((item) => (
              <option key={item.id} value={item.id}>
                {agentLabel(item)}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>How many times</span>
          <select
            className="start-trials"
            value={trials}
            onChange={(event) => setTrials(Number(event.target.value))}
            disabled={running}
          >
            <option value={1}>Once</option>
            <option value={3}>3 times, plus a practice round</option>
            <option value={5}>5 times, plus a practice round</option>
            <option value={10}>10 times, plus a practice round</option>
          </select>
        </label>
        <label className="start-guard">
          <span>Protection</span>
          <span className="start-check">
            <input
              type="checkbox"
              checked={guard}
              onChange={(event) => setGuard(event.target.checked)}
              disabled={running}
            />
            Guard on
          </span>
        </label>
        <button type="submit" disabled={running || !scenario || !agent}>
          {running ? "Starting" : "Run the test"}
        </button>
      </div>
      {chosen && (
        <div className="start-about">
          <p>
            <span className="start-task">
              {scenarioCopy(chosen.name)?.what ?? chosen.description}
            </span>{" "}
            {scenarioCopy(chosen.name)?.why}
          </p>
          <p>
            The assistant is asked: &ldquo;{chosen.task}&rdquo;{" "}
            <span className="start-faults">
              {chosen.faults.map((fault) => (
                <span key={fault} className="dye-tag">
                  {FAULT_NAMES[fault] ?? fault}
                </span>
              ))}
            </span>
          </p>
          <p className="tech-name">
            Test id <code>{chosen.name}</code>
            {chosenAgent && (
              <>
                , assistant id <code>{chosenAgent.id}</code>.{" "}
                {chosenAgent.description}
              </>
            )}
          </p>
        </div>
      )}
      {guard && (
        <p className="start-about">
          With the guard on, a safety layer sits between the assistant and its
          tools. Run the same test with and without it to see what it prevents.
          The guard is an early prototype: it treats an identical write sent
          twice within a minute as a mistake and carries it out once, so it
          would also hold back a repeat that was meant.
        </p>
      )}
      {trials > 1 && (
        <p className="start-about">
          First a practice round with nothing broken, to check the assistant can
          do the job at all. Then the real test {trials} times. You get how many
          of those it got through.
        </p>
      )}
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}
