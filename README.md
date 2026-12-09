# AgentChaos

Fault-injection harness for MCP-based AI agents. AgentChaos sits between an
agent and its tools, breaks things on purpose, and scores how the agent copes.

Status: Sprint 1 complete. The proxy injects `latency` and `rate_limit`
faults from a rule plan and traces every call to SQLite. YAML scenarios,
the other four faults and the grader come in Sprint 2.

## Layout

```
agentchaos/
  proxy/       MCP proxy (server to the agent, client to the real tools)
  faults/      Fault protocol; latency, rate_limit
  scenarios/   fault plan (rules in Python now; YAML + seeds in Sprint 2)
  tracing/     SQLite store for runs and tool calls, trace writer
  serve.py     run an ASGI app over HTTP inside the current event loop
  grader/      rules, LLM judge, resilience score        (Sprint 2-3)
  runner/      launches agents against scenario suites   (Sprint 2)
  api/         FastAPI for the dashboard                 (Sprint 3)
demo/sample_tools/   demo tickets + email tool server, with /state and /reset
demo/agent/          deliberately fragile scripted agent (no LLM)
dashboard/           Next.js app                         (Sprint 3)
scripts/             runnable spikes
tests/
docs/
```

## Setup

Needs Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run the tests

```bash
pytest
```

## Sprint 1 demo: a faulted run, traced

```bash
python scripts/run_demo.py
```

Runs the fragile demo agent on "Close ticket 118 and email the customer a
summary." through the proxy over HTTP, with latency on `get_ticket` and a
rate limit on the first `update_ticket`. Prints the trace read back from
`agentchaos.sqlite3` with each fault marked, then what the agent claimed
next to the tools' real state (it claims the ticket is closed; it is not).

## Pass-through over HTTP

```bash
python scripts/spike_http.py
```

This starts the demo tool server on port 8001 and the proxy on port 8000,
then drives two tool calls through the proxy.

To run the pieces by hand:

```bash
uvicorn demo.sample_tools.server:create_app --factory --port 8001
AGENTCHAOS_UPSTREAM_URL=http://127.0.0.1:8001/mcp \
  uvicorn agentchaos.proxy.server:create_app --factory --port 8000
```

Point any MCP client at `http://127.0.0.1:8000/mcp`. Set
`AGENTCHAOS_DB=agentchaos.sqlite3` on the proxy to trace those calls.

The demo tool server also serves `GET /state` (the end state the grader
checks) and `POST /reset` (restore seed data between runs).
