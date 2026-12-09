# Sprint 1 notes

Date: 2026-12-08 (planned Dec 10-14)

## Outcome

Exit criterion met: a scripted agent run produces a full trace in SQLite
with injected faults marked. `python scripts/run_demo.py` shows it over
Streamable HTTP; `tests/test_tracing.py::test_scripted_agent_run_produces_full_trace_with_faults_marked`
checks it in-process.

The demo run already shows the silent failure the grader is for: the
fragile agent is rate-limited on `update_ticket`, never retries, and still
reports "Ticket 118 is closed". `/state` says it is open.

## Backlog

| Item | Where |
| --- | --- |
| `Fault` protocol and hook pipeline in the proxy | `agentchaos/faults/base.py`, `agentchaos/proxy/server.py` |
| `runs` and `tool_calls` tables, trace writer | `agentchaos/tracing/store.py` |
| Demo tool server (tickets and email) with a state snapshot endpoint | `demo/sample_tools/server.py` (`GET /state`, `POST /reset`) |
| `latency` and `rate_limit` faults | `agentchaos/faults/latency.py`, `agentchaos/faults/rate_limit.py` |
| Deliberately fragile demo agent | `demo/agent/fragile.py` |

## Sprint 0 open questions, answered

- **Lifespan scope over HTTP:** entered once per app. The
  `StreamableHTTPSessionManager` owns it and shares it across sessions
  (`mcp/server/streamable_http_manager.py`). So one proxy app is one run:
  `seq` and per-tool `call_index` span every client session the agent opens.
  Tested in `tests/test_http.py`. (An in-process `Client(server)` enters it
  per connection instead, which is what the in-process tests use.)
- Agents on the 2.x protocol and `meta` forwarding: still open, for Sprint 4.

## Decisions

- **Fault plan is a Python `RulePlan` for now** (`agentchaos/scenarios/plan.py`):
  `tool` glob plus optional `call_index`, first match wins. Sprint 2 puts
  the YAML schema, Pydantic validation and seeded `probability` in front of
  the same `fault_for(tool, call_index)` interface.
- **`rate_limit` is sticky.** The doc's example matches `call_index: 1`
  with `clears_after_n: 2`, so the agent's retries (calls 2 and 3) would not
  match on their own. Once a fault with an `active` flag fires on a tool,
  the plan keeps applying it to that tool until it clears, then falls
  through to the other rules. Each rule holds one fault instance per run.
- **`clears_after_n` counts rejections:** `clears_after_n: 2` rejects two
  calls and lets the third through. The fault does not enforce
  `retry_after`; `retry_behavior` grades that from call timings.
- **One seeded `Random` per proxy**, passed to every hook. Latency jitter
  draws from it already.
- **Outcomes:** `ok`, `injected_error` (a fault short-circuited with an
  error), `upstream_error` (the tool server could not be reached or
  answered with a protocol error; the agent gets a JSON-RPC internal error
  and the row has `fault = NULL`). A reachable tool that returns
  `is_error` is `ok`: the proxy delivered its real answer, and the response
  JSON carries `isError`.
- **Added to the data model:** `tool_calls.call_index`, `error` and
  `started_at`. `retry_behavior` needs real call times to check
  `retry_after`, and `call_index` is what scenario rules match on.
  `latency_ms` is what the agent experienced, injected delay included.
- **Trace failures never reach the agent.** `TraceWriter` keeps a failed
  write and retries it once (on the next call or `flush()`), then drops and
  logs it. The proxy also catches observer exceptions.
- **Injected errors carry no structured content.** Clients may check
  `structured_content` against the tool's output schema.
- **Tool names stay snake_case** (`get_ticket`, `send_email`), not the
  doc's dotted `tickets.get`: some LLM function-calling APIs reject dots.
  Globs work either way.
- `MCPServer` calls `logging.basicConfig(INFO)` when built; the demo
  server passes `log_level="WARNING"` so runs are not buried in request logs.
- `agentchaos.serve.serve()` runs ASGI apps on uvicorn inside the current
  event loop, so a script can share the trace store and tool state with
  servers the agent reaches over real HTTP.
- Added `httpx` as a direct dependency (the demo reads `/state`). The SDK
  itself depends on `httpx2`, not `httpx`.

## Open questions for Sprint 2

- `findings` table is not created yet; add it with the grader.
- Should the runner reset tools via `POST /reset` or start a fresh tool
  server per run? Fresh per run is simpler while runs are sequential.
- Sticky faults are per tool name. If two rules glob-match the same tool
  with different sticky faults, only the first to fire sticks. Fine for
  the three preset suites; revisit if scenarios get denser.
