export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080").replace(/\/+$/, "");
export const REPO_URL = process.env.NEXT_PUBLIC_REPO_URL ?? "https://github.com/Parinagpal11/AgentChaos";

export type Run = {
  id: string;
  agent: string;
  scenario: string;
  seed: number;
  status: "running" | "completed" | "timed_out" | "errored" | "interrupted" | "inconclusive";
  final_answer: string | null;
  score: number | null;
  started_at: string;
  finished_at: string | null;
  judge_status: string | null;
  experiment_id: string | null;
  role: "baseline" | "trial" | null;
  trial: number | null;
};

export type Experiment = {
  id: string;
  agent: string;
  scenario: string;
  seed: number;
  trials: number;
  baseline: boolean;
  status: "running" | "completed" | "interrupted";
  started_at: string;
  finished_at: string | null;
};

export type CheckTally = { rule: string; severity: "warn" | "critical"; applied: number; passed: number };

export type ExperimentSummary = {
  verdict: "running" | "resilient" | "flaky" | "fragile" | "inconclusive";
  reason: string;
  trials_planned: number;
  trials_graded: number;
  trials_passed: number;
  trials_inconclusive: number;
  pass_rate: number | null;
  score_mean: number | null;
  score_min: number | null;
  score_max: number | null;
  checks: CheckTally[];
  baseline: { run_id: string; status: Run["status"]; ok: boolean } | null;
};

export type CompareSide = { run: Run; task_completed: boolean | null; calls: number; faults_met: number };
type CheckState = "passed" | "failed" | "not_applicable";
export type CompareCheck = {
  rule: string;
  severity: "warn" | "critical";
  source: "rule" | "judge";
  a: CheckState;
  b: CheckState;
  a_rating: number | null;
  b_rating: number | null;
  a_detail: string | null;
  b_detail: string | null;
  differs: boolean;
};
type CompareCall = { seq: number; tool: string; arguments: Record<string, unknown> | null; fault: string | null; outcome: string };
export type CompareStep = { position: number; a: CompareCall | null; b: CompareCall | null; same_request: boolean };
export type Comparison = {
  a: CompareSide;
  b: CompareSide;
  notes: string[];
  score_change: number | null;
  checks: CompareCheck[];
  steps: CompareStep[];
  first_difference: number | null;
};

export type ScoreboardCell = {
  agent: string;
  scenario: string;
  runs: number;
  run: { id: string; score: number | null; status: Run["status"]; started_at: string } | null;
  experiment: {
    id: string;
    verdict: ExperimentSummary["verdict"];
    pass_rate: number | null;
    trials_graded: number;
    trials_passed: number;
    score_mean: number | null;
  } | null;
};
export type Scoreboard = { agents: string[]; scenarios: string[]; cells: ScoreboardCell[] };

export type ExperimentListing = { experiment: Experiment; summary: ExperimentSummary };
/** `passed` is null while a run has no result. */
export type ExperimentRun = Run & { passed: boolean | null };
export type ExperimentDetail = ExperimentListing & { runs: ExperimentRun[]; task?: string | null };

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
  request: { tool: string; arguments: Record<string, unknown> | null; guard?: "replayed" | "blocked" } | null;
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

export type Agent = {
  id: string;
  name: string;
  description: string;
  uses_model: boolean;
  model: string | null;
  prompt: "plain" | "careful" | "strict" | null;
};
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
  runs: () => request<Run[]>("/runs?limit=50&standalone=true"),
  compare: (a: string, b: string) =>
    request<Comparison>(`/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
  scoreboard: () => request<Scoreboard>("/scoreboard"),
  experiments: () => request<ExperimentListing[]>("/experiments?limit=20"),
  experiment: (id: string) => request<ExperimentDetail>(`/experiments/${encodeURIComponent(id)}`),
  startExperiment: (body: { agent: string; scenario: string; trials: number; guard?: boolean }) =>
    request<ExperimentDetail>("/experiments", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  run: (id: string) => request<RunDetail>(`/runs/${encodeURIComponent(id)}`),
  trace: (id: string) => request<ToolCall[]>(`/runs/${encodeURIComponent(id)}/trace`),
  startRun: (body: { agent: string; scenario: string; guard?: boolean }) =>
    request<{ run: Run }>("/runs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
};
