export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080").replace(/\/+$/, "");
export const REPO_URL = process.env.NEXT_PUBLIC_REPO_URL ?? "https://github.com/Parinagpal11/AgentChaos";

export type Run = {
  id: string;
  agent: string;
  scenario: string;
  seed: number;
  status: "running" | "completed" | "timed_out" | "errored" | "interrupted";
  final_answer: string | null;
  score: number | null;
  started_at: string;
  finished_at: string | null;
  judge_status: string | null;
};

export type Finding = {
  id: string;
  run_id: string;
  tool_call_id: string | null;
  source: "rule" | "judge";
  rule: string;
  severity: "info" | "warn" | "critical";
  passed: boolean;
  detail: string;
  suggestion: string | null;
  rating: number | null;
};

export type ToolResult = {
  content?: { type: string; text?: string }[];
  structuredContent?: unknown;
  isError?: boolean;
};

export type ToolCall = {
  id: string;
  seq: number;
  tool: string;
  call_index: number;
  request: { tool: string; arguments: Record<string, unknown> | null } | null;
  response: ToolResult | null;
  upstream: ToolResult | null;
  fault: string | null;
  fault_params: Record<string, unknown> | null;
  latency_ms: number;
  outcome: "ok" | "injected_error" | "upstream_error";
  error: string | null;
  started_at: string;
};

export type Scenario = {
  name: string;
  description: string | null;
  task: string;
  seed: number;
  faults: string[];
};

export type Agent = { id: string; name: string; description: string };
export type RunDetail = { run: Run; task: string | null; findings: Finding[] };
export type Health = { status: string; version: string; judge: "on" | "off"; store: string };

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const { timeoutMs, ...rest } = init ?? {};
  const response = await fetch(`${API_URL}${path}`, {
    ...rest,
    cache: "no-store",
    signal: timeoutMs ? AbortSignal.timeout(timeoutMs) : undefined,
  });
  if (!response.ok) {
    let message = `The API answered ${response.status}.`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // keep the generic message
    }
    throw new ApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: (timeoutMs = 8000) => request<Health>("/health", { timeoutMs }),
  scenarios: () => request<Scenario[]>("/scenarios"),
  agents: () => request<Agent[]>("/agents"),
  runs: () => request<Run[]>("/runs?limit=50"),
  run: (id: string) => request<RunDetail>(`/runs/${encodeURIComponent(id)}`),
  trace: (id: string) => request<ToolCall[]>(`/runs/${encodeURIComponent(id)}/trace`),
  startRun: (body: { agent: string; scenario: string }) =>
    request<{ run: Run; findings: Finding[] }>("/runs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
};
