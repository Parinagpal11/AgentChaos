"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Agent, type Scenario } from "@/lib/api";
import { FAULT_NAMES } from "@/lib/present";

export function StartRun({ scenarios, agents }: { scenarios: Scenario[]; agents: Agent[] }) {
  const router = useRouter();
  const [scenario, setScenario] = useState(scenarios[0]?.name ?? "");
  const [agent, setAgent] = useState(agents[0]?.id ?? "");
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const chosen = scenarios.find((item) => item.name === scenario);
  const chosenAgent = agents.find((item) => item.id === agent);

  async function start(event: React.FormEvent) {
    event.preventDefault();
    setRunning(true);
    setProblem(null);
    try {
      const { run } = await api.startRun({ agent, scenario });
      router.push(`/runs/${run.id}`);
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
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={running || !scenario || !agent}>
          {running ? "Running" : "Run it"}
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
      {running && (
        <p className="start-wait" role="status">
          Running now. Faults that make the agent wait are real waits, so this takes a few seconds.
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
