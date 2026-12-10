"use client";

import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { ExperimentsTable } from "@/components/ExperimentsTable";
import { RunsTable } from "@/components/RunsTable";
import { StartRun } from "@/components/StartRun";
import { SiteFooter } from "@/components/SiteFooter";
import { api, type Agent, type ExperimentListing, type Run, type Scenario } from "@/lib/api";
import { useBackend } from "@/lib/useBackend";

type Loaded = { scenarios: Scenario[]; agents: Agent[]; runs: Run[]; experiments: ExperimentListing[]; at: number };

function busy(runs: Run[], experiments: ExperimentListing[]): boolean {
  return runs.some((run) => run.status === "running") || experiments.some((e) => e.experiment.status === "running");
}

export default function Home() {
  const backend = useBackend();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";

  useEffect(() => {
    if (!up) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    Promise.all([api.scenarios(), api.agents(), api.runs(), api.experiments()])
      .then(([scenarios, agents, runs, experiments]) => {
        if (cancelled) return;
        setLoaded({ scenarios, agents, runs, experiments, at: Date.now() });
        if (busy(runs, experiments)) timer = setTimeout(refresh, 2000);
      })
      .catch((error: unknown) => {
        if (!cancelled) setProblem(error instanceof Error ? error.message : "Could not load runs.");
      });
    // Keep the list current while a run is in progress; stop quietly if the API drops.
    function refresh() {
      Promise.all([api.runs(), api.experiments()])
        .then(([runs, experiments]) => {
          if (cancelled) return;
          setLoaded((current) => current && { ...current, runs, experiments, at: Date.now() });
          if (busy(runs, experiments)) timer = setTimeout(refresh, 2000);
        })
        .catch(() => undefined);
    }
    return () => {
      cancelled = true;
      clearTimeout(timer);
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
          <section aria-labelledby="experiments-heading">
            <h2 id="experiments-heading">Experiments</h2>
            <ExperimentsTable experiments={loaded.experiments} now={loaded.at} />
          </section>
          <section aria-labelledby="runs-heading">
            <h2 id="runs-heading">Single runs</h2>
            <RunsTable runs={loaded.runs} now={loaded.at} />
          </section>
        </>
      )}
      {up && !loaded && !problem && <p className="quiet">Loading runs.</p>}
      <SiteFooter />
    </main>
  );
}
