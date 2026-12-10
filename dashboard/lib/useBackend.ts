"use client";

import { useEffect, useState } from "react";
import { api } from "./api";

export type Backend =
  | { phase: "checking" }
  | { phase: "waking" }
  | { phase: "up"; judge: "on" | "off" }
  | { phase: "down" };

const GIVE_UP_AFTER_MS = 100_000;
const SAY_WAKING_AFTER_MS = 2_500;

/** Poll /health until the API answers. Free hosting sleeps when idle, so the
 *  first request after a quiet spell can take about a minute. */
export function useBackend(): Backend {
  const [backend, setBackend] = useState<Backend>({ phase: "checking" });

  useEffect(() => {
    let cancelled = false;
    const started = Date.now();

    async function poll() {
      while (!cancelled) {
        try {
          const health = await api.health();
          if (!cancelled) setBackend({ phase: "up", judge: health.judge });
          return;
        } catch {
          if (cancelled) return;
          const waited = Date.now() - started;
          if (waited > GIVE_UP_AFTER_MS) {
            setBackend({ phase: "down" });
            return;
          }
          if (waited > SAY_WAKING_AFTER_MS) setBackend({ phase: "waking" });
          await new Promise((resolve) => setTimeout(resolve, 2500));
        }
      }
    }

    poll();
    return () => {
      cancelled = true;
    };
  }, []);

  return backend;
}
