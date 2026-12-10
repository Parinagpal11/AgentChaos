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
    Promise.all([api.run(id), api.trace(id)])
      .then(([loadedDetail, loadedCalls]) => {
        if (cancelled) return;
        setDetail(loadedDetail);
        setCalls(loadedCalls);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 404) {
          setProblem("There is no run with this id. It may have been cleared when the backend restarted.");
        } else {
          setProblem(error instanceof Error ? error.message : "Could not load this run.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [up, id]);

  return (
    <main>
      <nav className="back">
        <Link href="/">All runs</Link>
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
            {statusText(detail.run.status)}. Started{" "}
            <time dateTime={detail.run.started_at}>{new Date(detail.run.started_at).toLocaleString()}</time>.
          </p>
          <Verdict run={detail.run} findings={detail.findings} task={detail.task} />
          <ReadingGuide />
          <Checks findings={detail.findings} calls={calls} judgeStatus={detail.run.judge_status} />
          <Trace calls={calls} />
        </>
      )}
      <SiteFooter />
    </main>
  );
}
