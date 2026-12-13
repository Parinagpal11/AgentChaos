"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { ExperimentsTable } from "@/components/ExperimentsTable";
import { FeaturedCase } from "@/components/FeaturedCase";
import { RunsTable } from "@/components/RunsTable";
import { StartRun } from "@/components/StartRun";
import { SiteFooter } from "@/components/SiteFooter";
import {
  api,
  type Agent,
  type ExperimentListing,
  type Run,
  type Scenario,
} from "@/lib/api";
import { BRAND, TAGLINE } from "@/lib/brand";
import { useBackend } from "@/lib/useBackend";

type Loaded = {
  scenarios: Scenario[];
  agents: Agent[];
  runs: Run[];
  experiments: ExperimentListing[];
  at: number;
};

function busy(runs: Run[], experiments: ExperimentListing[]): boolean {
  return (
    runs.some((run) => run.status === "running") ||
    experiments.some((e) => e.experiment.status === "running")
  );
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
        if (!cancelled)
          setProblem(
            error instanceof Error ? error.message : "Could not load runs.",
          );
      });
    // Keep the list current while a run is in progress; stop quietly if the API drops.
    function refresh() {
      Promise.all([api.runs(), api.experiments()])
        .then(([runs, experiments]) => {
          if (cancelled) return;
          setLoaded(
            (current) =>
              current && { ...current, runs, experiments, at: Date.now() },
          );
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
        <h1>{TAGLINE}</h1>
        <p className="lede">
          AI assistants now close tickets, send emails and move money by using
          other software. That software fails all the time. {BRAND} breaks it on
          purpose, in a safe test, and checks two things: what the assistant did
          about it, and whether what it told you afterwards was true.
        </p>
        <p className="lede-more">
          <Link href="/findings">
            See what happened when we hid an instruction from two AI models
          </Link>
        </p>
      </header>

      <BackendNotice backend={backend} />
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}

      {loaded && (
        <>
          <FeaturedCase agents={loaded.agents} />
          <section aria-labelledby="start-heading">
            <h2 id="start-heading">Or set up your own test</h2>
            <StartRun scenarios={loaded.scenarios} agents={loaded.agents} />
          </section>
          <section aria-labelledby="experiments-heading">
            <h2 id="experiments-heading">Repeated tests</h2>
            <ExperimentsTable
              experiments={loaded.experiments}
              now={loaded.at}
            />
          </section>
          <section aria-labelledby="runs-heading">
            <h2 id="runs-heading">Single tests</h2>
            <RunsTable runs={loaded.runs} now={loaded.at} />
          </section>
        </>
      )}
      {up && !loaded && !problem && <p className="quiet">Loading runs.</p>}
      <SiteFooter />
    </main>
  );
}
