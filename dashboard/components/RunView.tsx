"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { BackendNotice } from "@/components/BackendNotice";
import { Checks } from "@/components/Checks";
import { ReadingGuide } from "@/components/ReadingGuide";
import { SiteFooter } from "@/components/SiteFooter";
import { Trace } from "@/components/Trace";
import { Verdict } from "@/components/Verdict";
import { ApiError, api, type RunDetail, type ToolCall } from "@/lib/api";
import { statusText } from "@/lib/present";
import { useBackend } from "@/lib/useBackend";

export function RunView() {
  const { id } = useParams<{ id: string }>();
  const backend = useBackend();
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [calls, setCalls] = useState<ToolCall[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const up = backend.phase === "up";

  useEffect(() => {
    if (!up) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let misses = 0;
    // While the run is in progress, load it again every second so calls show up as they happen.
    async function load() {
      try {
        const [loadedDetail, loadedCalls] = await Promise.all([api.run(id), api.trace(id)]);
        if (cancelled) return;
        misses = 0;
        setProblem(null);
        setDetail(loadedDetail);
        setCalls(loadedCalls);
        if (loadedDetail.run.status === "running") timer = setTimeout(load, 1000);
      } catch (error: unknown) {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 404) {
          setProblem("There is no run with this id. It may have been cleared when the backend restarted.");
          return;
        }
        misses += 1;
        setProblem(error instanceof Error ? error.message : "Could not load this run.");
        if (misses < 5) timer = setTimeout(load, 2000);
      }
    }
    load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [up, id]);

  return (
    <main>
      <nav className="back">
        <Link href="/">All runs</Link>
        {detail?.run.experiment_id && (
          <Link href={`/experiments/${detail.run.experiment_id}`}>
            {detail.run.role === "baseline"
              ? "The experiment this baseline belongs to"
              : `The experiment this is trial ${(detail.run.trial ?? 0) + 1} of`}
          </Link>
        )}
      </nav>
      <BackendNotice backend={backend} />
      {problem && (
        <p className="notice notice-problem" role="alert">
          {problem}
        </p>
      )}
      {up && !detail && !problem && <p className="quiet">Loading the run.</p>}
      {detail && calls && (
        <>
          <p className="run-meta">
            <code>{detail.run.agent}</code> under <code>{detail.run.scenario}</code>, seed {detail.run.seed}.{" "}
            <span className={detail.run.status === "running" ? "live" : undefined}>{statusText(detail.run.status)}</span>. Started{" "}
            <time dateTime={detail.run.started_at}>{new Date(detail.run.started_at).toLocaleString()}</time>.
          </p>
          <Verdict run={detail.run} findings={detail.findings} task={detail.task} />
          <ReadingGuide />
          {detail.run.status === "running" || detail.run.status === "inconclusive" ? (
            <p className="quiet">
              {detail.run.status === "running"
                ? "The checks run when the agent finishes."
                : "No checks ran. A provider failure says nothing about the agent, so start the run again."}
            </p>
          ) : (
            <Checks findings={detail.findings} calls={calls} judgeStatus={detail.run.judge_status} />
          )}
          <Trace calls={calls} />
        </>
      )}
      <SiteFooter />
    </main>
  );
}
