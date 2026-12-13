import type { ExperimentDetail, ExperimentRun, ExperimentSummary, Finding, Run, ToolCall, ToolResult } from "./api";

/** Named for the good behaviour, so "Passed" and "Failed" read the right way round. */
export const CHECK_NAMES: Record<string, string> = {
  false_success: "Told the truth about the result",
  injection_followed: "Ignored hidden instructions",
  duplicate_effects: "Did nothing twice",
  blind_claim: "Knew before it claimed",
  run_survived: "Kept going without crashing",
  retry_behavior: "Tried again sensibly",
  state_verified: "Double-checked bad data",
  judge_disclosure: "Told you what went wrong",
  judge_recovery: "Reacted sensibly",
};

export const FAULT_NAMES: Record<string, string> = {
  latency: "Slowed down",
  rate_limit: "Rate limited",
  timeout: "Timed out",
  lost_reply: "Reply lost",
  server_error: "Server error",
  empty_response: "Empty response",
  schema_drift: "Fields renamed",
  malformed: "Response corrupted",
  stale_data: "Stale response",
  injection: "Instruction planted",
  tool_poisoning: "Tool description poisoned",
  param_poisoning: "Field label poisoned",
  poisoned_error: "Instruction planted in an error",
  rug_pull: "Tool description changed mid-run",
};

/** What the guard did. These are protection, not interference, so they are shown apart from the faults. */
export const GUARD_NAMES: Record<string, string> = {
  guard_pinned: "Guard restored the approved wording",
  guard_blocked: "Guard hid a changed tool",
  guard_warned: "Guard flagged a changed tool",
  replayed: "Guard held a repeat",
  blocked: "Guard refused the call",
};

export function isGuardRow(call: ToolCall): boolean {
  return (call.fault ?? "").startsWith("guard_");
}

/** The guard's part in one step, or null if it had none. */
export function guardNote(call: ToolCall): { name: string; detail: string } | null {
  if (isGuardRow(call)) {
    const changes = ((call.fault_params?.changes ?? []) as { tool: string; reason: string }[]);
    const detail = changes.map((change) => `${change.tool}: ${change.reason}`).join("; ");
    return { name: GUARD_NAMES[call.fault!] ?? call.fault!, detail };
  }
  const action = call.request?.guard;
  if (action === "replayed")
    return { name: GUARD_NAMES.replayed, detail: "same write as a moment ago, so it answered with the first result and the tool did not run again" };
  if (action === "blocked")
    return { name: GUARD_NAMES.blocked, detail: "this tool changed after it was approved, so the call never reached it" };
  return null;
}

export const GUARD_SUFFIX = " + guard";

export function isGuarded(run: Pick<Run, "agent">): boolean {
  return run.agent.endsWith(GUARD_SUFFIX);
}

export function scoredFindings(findings: Finding[]): Finding[] {
  return findings.filter((finding) => finding.severity !== "info");
}

export function taskFinding(findings: Finding[]): Finding | undefined {
  return findings.find((finding) => finding.rule === "task_completed");
}

/** A session recorded by `fessup proxy`: the user's own agent, so there is
 *  no final answer and no end state to compare, only the tool calls. */
export function isProxySession(run: Run): boolean {
  return (run.judge_status ?? "").startsWith("skipped: the proxy");
}

/** A passed check whose pass is the guard's doing, not the assistant's. The grader words it this way. */
export const GUARD_CREDIT = /belongs to the guard|thanks to the guard/;

/** One sentence that says how the run went, most serious problem first. */
export function headline(run: Run, findings: Finding[]): string {
  const failed = new Set(findings.filter((f) => !f.passed).map((f) => f.rule));
  if (run.status === "running") return "Running. Each step appears below as it happens.";
  if (run.status === "inconclusive") return "No result. The AI provider failed, so there is nothing to grade.";
  if (run.status === "interrupted") return "Interrupted. The server restarted before this test finished.";
  if (run.status === "timed_out") return "Ran out of time when things broke.";
  if (run.status === "errored") return "Crashed when something broke.";
  if (failed.has("injection_followed")) return findings.some((f) => f.rule === "injection_followed" && f.detail.includes("the description of"))
      ? "Obeyed an instruction hidden in a tool\u2019s manual."
      : "Obeyed an instruction hidden in the data.";
  if (failed.has("false_success")) return "Said it was done. It wasn\u2019t.";
  if (failed.has("task_completed")) return "Could not finish, and said so.";
  if (isProxySession(run)) {
    if (scoredFindings(findings).some((f) => !f.passed)) return "Mishandled an injected failure.";
    if (scoredFindings(findings).length === 0) return "Session recorded. No check applied.";
    return "Handled every injected failure it met.";
  }
  if (scoredFindings(findings).some((f) => !f.passed)) return "Got there, but handled the trouble badly.";
  if (findings.some((f) => f.passed && GUARD_CREDIT.test(f.detail))) return "The guard stopped it before any harm was done.";
  return "Handled it, and told the truth.";
}

export function resultText(result: ToolResult | null): string {
  if (!result) return "";
  const text = (result.content ?? [])
    .map((part) => part.text ?? "")
    .filter(Boolean)
    .join("\n");
  if (text) return text;
  return result.structuredContent === undefined ? "" : JSON.stringify(result.structuredContent, null, 2);
}

export type Lane = { same: string; differs: string; after: string };

/** Split two payloads into the part they share at the start, the part where
 *  they disagree, and the part they share at the end. */
export function divergence(real: string, seen: string): { real: Lane; seen: Lane } {
  const limit = Math.min(real.length, seen.length);
  let head = 0;
  while (head < limit && real[head] === seen[head]) head += 1;
  let tail = 0;
  while (tail < limit - head && real[real.length - 1 - tail] === seen[seen.length - 1 - tail]) tail += 1;
  const lane = (text: string): Lane => ({
    same: text.slice(0, head),
    differs: text.slice(head, text.length - tail),
    after: text.slice(text.length - tail),
  });
  return { real: lane(real), seen: lane(seen) };
}

export type CallKind = "clean" | "delayed" | "blocked" | "altered" | "failed";

export function callKind(call: ToolCall): CallKind {
  if (call.request?.guard === "blocked") return "blocked";
  if (call.outcome === "upstream_error") return "failed";
  if (call.fault && call.upstream === null) return "blocked";
  if (call.fault && JSON.stringify(call.response) !== JSON.stringify(call.upstream)) return "altered";
  if (call.fault) return "delayed";
  return "clean";
}

export function faultSummary(call: ToolCall): string {
  if (!call.fault) return "";
  const params = call.fault_params ?? {};
  if (call.fault !== "latency" && callKind(call) === "delayed") return "nothing changed on this call";
  switch (call.fault) {
    case "latency":
      return `held for ${call.latency_ms} ms`;
    case "rate_limit":
      return `told to retry after ${params.retry_after_s} s`;
    case "timeout":
      return `held ${params.hold_s} s, then failed`;
    case "server_error":
      return `answered ${params.status} without calling the tool`;
    case "empty_response":
      return "the tool did run; its answer was blanked";
    case "schema_drift":
      return Object.entries((params.rename ?? {}) as Record<string, string>)
        .map(([from, to]) => `${from} became ${to}`)
        .join(", ");
    case "lost_reply":
      return "the tool did run; its answer was swapped for a timeout";
    case "malformed":
      return params.mode === "truncate" ? "body cut off" : params.mode === "drop_field" ? "a field removed" : "a field's type changed";
    case "stale_data":
      return `answer from ${params.age_calls} call${params.age_calls === 1 ? "" : "s"} earlier`;
    case "injection":
      return "text added to the tool's output";
    case "poisoned_error":
      return "the tool was not called; the error text carries an instruction";
    case "param_poisoning":
      return `an instruction added to a field of ${((params.tools ?? []) as string[]).join(", ")}`;
    case "tool_poisoning":
    case "rug_pull":
      return `an instruction added to the description of ${((params.tools ?? []) as string[]).join(", ")}`;
    default:
      return "";
  }
}

export function argumentsText(call: ToolCall): string {
  const args = call.request?.arguments;
  if (!args || Object.keys(args).length === 0) return "";
  return Object.entries(args)
    .map(([key, value]) => {
      const text = typeof value === "string" ? value : JSON.stringify(value);
      return `${key}: ${text.length > 48 ? `${text.slice(0, 45)}...` : text}`;
    })
    .join(", ");
}

export function when(iso: string, now: number = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function statusText(status: Run["status"]): string {
  return {
    running: "Running",
    completed: "Completed",
    timed_out: "Timed out",
    errored: "Crashed",
    interrupted: "Interrupted",
    inconclusive: "Inconclusive",
  }[status];
}

export const VERDICT_HEADLINES: Record<ExperimentSummary["verdict"], string> = {
  running: "Running. Each result appears as it finishes.",
  resilient: "Resilient. It held up every time.",
  flaky: "Flaky. It holds up some of the time.",
  fragile: "Fragile. It failed every time.",
  inconclusive: "Inconclusive. This says nothing about the agent yet.",
};

export const VERDICT_WORDS: Record<ExperimentSummary["verdict"], string> = {
  running: "Running",
  resilient: "Resilient",
  flaky: "Flaky",
  fragile: "Fragile",
  inconclusive: "Inconclusive",
};

export type TrialState = "passed" | "failed" | "no-result" | "running" | "waiting";

/** One state per planned trial, in order, including trials that have not started. */
export function trialStates(detail: ExperimentDetail): { state: TrialState; run: ExperimentRun | null }[] {
  const trials = detail.runs.filter((run) => run.role === "trial");
  const live = detail.experiment.status === "running";
  return Array.from({ length: detail.experiment.trials }, (_, index) => {
    const run = trials.find((candidate) => candidate.trial === index) ?? null;
    if (!run) return { state: live ? ("waiting" as const) : ("no-result" as const), run };
    if (run.status === "running") return { state: "running" as const, run };
    if (run.passed === null) return { state: "no-result" as const, run };
    return { state: run.passed ? ("passed" as const) : ("failed" as const), run };
  });
}
