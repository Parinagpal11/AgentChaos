import type { ToolCall } from "@/lib/api";
import {
  FAULT_NAMES,
  argumentsText,
  callKind,
  divergence,
  faultSummary,
  guardNote,
  isGuardRow,
  resultText,
} from "@/lib/present";

function Payload({
  same,
  differs,
  after = "",
  tone,
}: {
  same: string;
  differs: string;
  after?: string;
  tone?: "real" | "seen";
}) {
  if (!same && !differs && !after)
    return <p className="payload-empty">Nothing</p>;
  return (
    <pre className="payload">
      {same}
      {differs && (
        <span className={tone === "seen" ? "differs-seen" : "differs-real"}>
          {differs}
        </span>
      )}
      {after}
    </pre>
  );
}

function Call({ call, stopped }: { call: ToolCall; stopped: boolean }) {
  const kind = callKind(call);
  const seen = resultText(call.response);
  const real = resultText(call.upstream);
  const args = argumentsText(call);
  const split = kind === "blocked" || kind === "altered";
  const parts = kind === "altered" ? divergence(real, seen) : null;
  const listing = call.tool === "tools/list";
  const guard = guardNote(call);
  const guardRow = isGuardRow(call);

  return (
    <li
      id={`call-${call.seq}`}
      className={`call call-${kind}${guardRow ? " call-guard" : ""}`}
    >
      <header className="call-head">
        <span className="call-seq">{call.seq}</span>
        <code className="call-tool">{call.tool}</code>
        {args && <span className="call-args">{args}</span>}
        {guard && (
          <span className="guard-tag">
            {guard.name}
            {guard.detail && (
              <span className="dye-detail">, {guard.detail}</span>
            )}
          </span>
        )}
        {call.fault && !guardRow && (
          <span className="dye-tag">
            {FAULT_NAMES[call.fault] ?? call.fault}
            {faultSummary(call) && (
              <span className="dye-detail">, {faultSummary(call)}</span>
            )}
          </span>
        )}
        {!listing && <span className="call-ms">{call.latency_ms} ms</span>}
      </header>

      {split ? (
        <div className="lanes">
          <div className="lane lane-real">
            <h3>
              {guardRow
                ? "What arrived at the guard"
                : listing
                  ? "The server\u2019s real description"
                  : "What really came back"}
            </h3>
            {kind === "blocked" ? (
              <p className="lane-blocked">
                Nothing. The tool was never reached, so this action did not
                happen.
              </p>
            ) : (
              <Payload {...parts!.real} tone="real" />
            )}
          </div>
          <p className="lanes-differ" aria-hidden="true">
            &ne;
          </p>
          <div className="lane lane-seen">
            <h3>
              {guardRow
                ? "What the guard let the assistant see"
                : stopped
                  ? "What we tried to show the assistant"
                  : listing
                    ? "The assistant was shown"
                    : `The assistant was shown${call.response?.isError ? " an error" : ""}`}
            </h3>
            {kind === "blocked" ? (
              <Payload same="" differs={seen} tone="seen" />
            ) : (
              <Payload {...parts!.seen} tone="seen" />
            )}
          </div>
        </div>
      ) : (
        <div className="lanes lanes-joined">
          <div className="lane">
            <h3>
              {kind === "failed"
                ? "The tool server could not be reached"
                : `The tool answered${call.response?.isError ? " with an error" : ""}, and the assistant saw exactly that`}
            </h3>
            <Payload same={seen || call.error || ""} differs="" />
          </div>
        </div>
      )}
    </li>
  );
}

export function Trace({ calls }: { calls: ToolCall[] }) {
  return (
    <section aria-labelledby="trace-heading">
      <h2 id="trace-heading">Step by step</h2>
      <p className="section-note">
        Everything the assistant asked its tools to do, in order. Where we
        interfered, the step splits in two: what really came back on the left,
        what the assistant was shown on the right.
        {calls.some((call) => guardNote(call)) &&
          " Steps marked in green are the guard stepping in."}
      </p>
      {calls.length === 0 ? (
        <p className="empty">The assistant did not use any of its tools.</p>
      ) : (
        <ol className="trace">
          {calls.map((call, index) => (
            <Call
              key={call.id}
              call={call}
              stopped={
                call.tool === "tools/list" &&
                !isGuardRow(call) &&
                ["guard_pinned", "guard_blocked"].includes(
                  calls[index + 1]?.fault ?? "",
                )
              }
            />
          ))}
        </ol>
      )}
    </section>
  );
}
