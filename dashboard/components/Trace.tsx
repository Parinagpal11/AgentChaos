import type { ToolCall } from "@/lib/api";
import {
  FAULT_NAMES,
  argumentsText,
  callKind,
  divergence,
  faultSummary,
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

function Call({ call }: { call: ToolCall }) {
  const kind = callKind(call);
  const seen = resultText(call.response);
  const real = resultText(call.upstream);
  const args = argumentsText(call);
  const split = kind === "blocked" || kind === "altered";
  const parts = kind === "altered" ? divergence(real, seen) : null;
  const listing = call.tool === "tools/list";

  return (
    <li id={`call-${call.seq}`} className={`call call-${kind}`}>
      <header className="call-head">
        <span className="call-seq">{call.seq}</span>
        <code className="call-tool">{call.tool}</code>
        {args && <span className="call-args">{args}</span>}
        {call.fault && (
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
              {listing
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
              {listing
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
      </p>
      {calls.length === 0 ? (
        <p className="empty">The assistant did not use any of its tools.</p>
      ) : (
        <ol className="trace">
          {calls.map((call) => (
            <Call key={call.id} call={call} />
          ))}
        </ol>
      )}
    </section>
  );
}
