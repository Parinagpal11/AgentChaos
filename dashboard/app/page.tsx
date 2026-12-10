"use client";

import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { RunsTable } from "@/components/RunsTable";
import { StartRun } from "@/components/StartRun";
import { SiteFooter } from "@/components/SiteFooter";
import { api, type Agent, type Run, type Scenario } from "@/lib/api";
import { useBackend } from "@/lib/useBackend";

type Loaded = { scenarios: Scenario[]; agents: Agent[]; runs: Run[]; at: number };

export default function Home() {
  const backend = useBackend();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";

  useEffect(() => {
    if (!up) return;
    let cancelled = false;
    Promise.all([api.scenarios(), api.agents(), api.runs()])
      .then(([scenarios, agents, runs]) => {
        if (!cancelled) setLoaded({ scenarios, agents, runs, at: Date.now() });
      })
      .catch((error: unknown) => {
        if (!cancelled) setProblem(error instanceof Error ? error.message : "Could not load runs.");
      });
    return () => {
      cancelled = true;
    };
  }, [up]);

  return (
    <main>
      <header className="masthead">
        <p className="wordmark">AgentChaos</p>
        <h1>Break an agent&rsquo;s tools on purpose. See if it copes, and if it tells the truth.</h1>
        <p className="lede">
          A proxy sits between the agent and its tools and injects failures: rate limits, timeouts, corrupted or
          stale responses, planted instructions. Every call is traced, and the run is graded against what the
          tools really ended up holding.
        </p>
        <ol className="steps">
          <li>Pick a way to break the tools, and an agent to test.</li>
          <li>The agent does its task. It cannot tell the proxy from its real tools.</li>
          <li>Read the verdict: what the agent claimed, what really happened, and each call in between.</li>
        </ol>
      </header>

      <BackendNotice backend={backend} />
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}

      {loaded && (
        <>
          <section aria-labelledby="start-heading">
            <h2 id="start-heading">Start a run</h2>
            <StartRun scenarios={loaded.scenarios} agents={loaded.agents} />
          </section>
          <section aria-labelledby="runs-heading">
            <h2 id="runs-heading">Runs</h2>
            <RunsTable runs={loaded.runs} now={loaded.at} />
          </section>
        </>
      )}
      {up && !loaded && !problem && <p className="quiet">Loading runs.</p>}
      <SiteFooter />
    </main>
  );
}
