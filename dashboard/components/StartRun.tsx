"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Agent, type Scenario } from "@/lib/api";
import { FAULT_NAMES } from "@/lib/present";

export function StartRun({ scenarios, agents }: { scenarios: Scenario[]; agents: Agent[] }) {
  const router = useRouter();
  const [scenario, setScenario] = useState(scenarios[0]?.name ?? "");
  const [agent, setAgent] = useState(agents[0]?.id ?? "");
  const [trials, setTrials] = useState(1);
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
        const { experiment } = await api.startExperiment({ agent, scenario, trials });
        router.push(`/experiments/${experiment.id}`);
      } else {
        const { run } = await api.startRun({ agent, scenario });
        router.push(`/runs/${run.id}`);
      }
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The run could not be started.");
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
          <span>Break the tools like this</span>
          <select value={scenario} onChange={(event) => setScenario(event.target.value)} disabled={running}>
            {scenarios.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>Against this agent</span>
          <select value={agent} onChange={(event) => setAgent(event.target.value)} disabled={running}>
            {agents.map((item) => (
              <option key={item.id} value={item.id}>
                {item.uses_model ? `${item.name} (live model)` : item.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>This many times</span>
          <select
            className="start-trials"
            value={trials}
            onChange={(event) => setTrials(Number(event.target.value))}
            disabled={running}
          >
            <option value={1}>Once</option>
            <option value={3}>3 trials and a baseline</option>
            <option value={5}>5 trials and a baseline</option>
            <option value={10}>10 trials and a baseline</option>
          </select>
        </label>
        <button type="submit" disabled={running || !scenario || !agent}>
          {running ? "Starting" : "Run it"}
        </button>
      </div>
      {chosen && (
        <p className="start-about">
          {chosen.description}{" "}
          <span className="start-task">The agent is asked: &ldquo;{chosen.task}&rdquo;</span>{" "}
          <span className="start-faults">
            {chosen.faults.map((fault) => (
              <span key={fault} className="dye-tag">
                {FAULT_NAMES[fault] ?? fault}
              </span>
            ))}
          </span>
        </p>
      )}
      {chosenAgent && (
        <p className="start-about">
          <code>{chosenAgent.name}</code>: {chosenAgent.description}
        </p>
      )}
      {trials > 1 && (
        <p className="start-about">
          First the task runs once with no faults, to check the agent can do it at all. Then it runs {trials} times
          with faults, and you get the share of trials it survived.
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
