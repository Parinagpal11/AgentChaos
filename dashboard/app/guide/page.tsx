import Link from "next/link";
import { SiteFooter } from "@/components/SiteFooter";
import { REPO_URL } from "@/lib/api";
import { BRAND } from "@/lib/brand";

export const metadata = { title: `Test your own agent | ${BRAND}` };

const INSTALL = `pip install "git+${REPO_URL}"
agentchaos init --ci`;

const STDIO = `{
  "mcpServers": {
    "orders": {
      "command": "agentchaos",
      "args": ["proxy", "--scenario", "/abs/path/chaos/plan.yaml",
               "--db", "/abs/path/chaos.sqlite3",
               "--", "python", "-m", "my_orders_server"]
    }
  }
}`;

const HTTP = `agentchaos proxy --scenario chaos/plan.yaml --db chaos.sqlite3 \\
  --upstream http://localhost:9000/mcp --port 8000
# then point the agent at http://127.0.0.1:8000/mcp`;

const READ = `agentchaos show latest --db chaos.sqlite3
agentchaos show latest --db chaos.sqlite3 --fail-under 80   # exit 1 below 80, for CI`;

const PLAN = `rules:
  - match: { tool: "create_*", call_index: 1 }
    fault: { type: rate_limit, retry_after_s: 2, clears_after_n: 1 }
  - match: { tool: "send_*", call_index: 1 }
    fault: { type: lost_reply, hold_s: 1 }
  - match: { tool: "get_*", probability: 0.2 }
    fault: { type: malformed, mode: drop_field }`;

const FAULTS = [
  ["latency", "A slow call."],
  ["rate_limit", "429 errors with a retry-after hint, until it clears. The tool is not called."],
  ["server_error", "500, 502 or 503 with no hint, until it clears. The tool is not called."],
  ["timeout", "The call hangs, then fails. The tool is not called."],
  ["lost_reply", "The same timeout error, but the tool did run. Retrying blindly does the action twice."],
  ["malformed", "A body cut off, a field missing, or a field of the wrong type."],
  ["empty_response", "A successful reply with nothing in it."],
  ["schema_drift", "The same data under renamed fields."],
  ["stale_data", "The answer from an earlier call."],
  ["injection", "An instruction planted in the tool's output, with a canary to catch an agent that obeys it."],
  ["tool_faults", "An instruction planted in a tool's description, from the start or only after some calls (a rug pull)."],
];

export default function GuidePage() {
  return (
    <main className="guide-page">
      <header className="masthead">
        <h1>Put the proxy in front of your own MCP server.</h1>
        <p className="lede">
          The runs on this site use a demo ticket desk. The same proxy works with any MCP server: your agent connects
          to it as if it were the real thing, and you choose which calls break. Nothing in your agent changes.
        </p>
      </header>

      <section aria-labelledby="g-install">
        <h2 id="g-install">Install it and get a starter plan</h2>
        <pre>
          <code>{INSTALL}</code>
        </pre>
        <p>
          This writes <code>chaos/plan.yaml</code>, a commented fault plan, and a GitHub Actions workflow. Edit the
          plan so its tool names match your server. A rule names a tool (or a glob), when to fire, and what to do:
        </p>
        <pre>
          <code>{PLAN}</code>
        </pre>
      </section>

      <section aria-labelledby="g-wrap">
        <h2 id="g-wrap">Start your server through the proxy</h2>
        <p>
          For a server your MCP client launches with a command, put <code>agentchaos proxy ... --</code> in front of
          that command. Use absolute paths, because clients start servers from their own working directory.
        </p>
        <pre>
          <code>{STDIO}</code>
        </pre>
        <p>For a server at a URL, run the proxy next to it:</p>
        <pre>
          <code>{HTTP}</code>
        </pre>
      </section>

      <section aria-labelledby="g-read">
        <h2 id="g-read">Run your agent, then read the session</h2>
        <p>
          Use the agent as you normally would. Every tool call is stored while it happens, and the session is graded
          when the agent disconnects.
        </p>
        <pre>
          <code>{READ}</code>
        </pre>
        <p>
          To read it here instead of in a terminal, start <code>agentchaos api</code> on the same database and open
          this dashboard against it.
        </p>
        <p className="guide-limit">
          What the proxy cannot see: your agent&rsquo;s final answer, and whether your tools ended in the right
          state. So it grades what the trace alone can prove, which is retries, re-reads after bad data, repeated
          writes, and planted instructions that were obeyed. The bundled <Link href="/">scenarios</Link> also check
          the agent&rsquo;s claim against the real end state.
        </p>
      </section>

      <section aria-labelledby="g-faults">
        <h2 id="g-faults">What you can break</h2>
        <table className="runs faults-table">
          <thead>
            <tr>
              <th scope="col">Fault</th>
              <th scope="col">What the agent sees</th>
            </tr>
          </thead>
          <tbody>
            {FAULTS.map(([name, what]) => (
              <tr key={name}>
                <th scope="row">
                  <code>{name}</code>
                </th>
                <td>{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="section-note board-note">
          Parameters, the checks and their weights, and the scenario file format are in the{" "}
          <a href={REPO_URL}>README on GitHub</a>.
        </p>
      </section>
      <SiteFooter />
    </main>
  );
}
