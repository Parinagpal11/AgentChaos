# Sprint 3 notes

Date: 2026-12-09 (planned Dec 20-24)

## Outcome

Code complete. The exit criterion, "a run started from the live dashboard
shows its scorecard and trace", is met locally: the dashboard was driven in a
headless browser against the real API (start a run, land on its page, go
back and see it listed). The deployed half is not done yet; it needs the
Neon, Render and Vercel accounts. Steps are in `docs/deploy.md`.

## Backlog

| Item | Where |
| --- | --- |
| API endpoints for runs, traces, findings | `agentchaos/api/main.py` |
| Dashboard: run list, scorecard, trace viewer | `dashboard/` |
| LLM judge with structured output and retry | `agentchaos/grader/judge.py` |
| Deploy API, database and dashboard | `Dockerfile`, `docs/deploy.md`; accounts pending |

Also added: Postgres backend for the trace store, `.env` loading
(`agentchaos/config.py`), `agentchaos api` command.

## Decisions

- **The judge is optional and bounded.** It adds two ratings (0 to 2, one
  point each). Every critical finding comes from deterministic rules. With no
  key, a skipped run, or a provider that fails three times, the run is scored
  from the rules alone and the scorecard says why.
- **The judge reads untrusted text.** Its prompt contains tool output,
  including planted instructions. The prompt marks that text as data and the
  reply is accepted only as two ratings in range, so a hijacked judge can
  move at most two one-point checks.
- **Provider-neutral.** Any OpenAI-compatible chat endpoint works. Default is
  Groq with `openai/gpt-oss-120b`. JSON mode is requested and dropped if the
  provider rejects it.
- **Tests never call a real provider.** `tests/conftest.py` blanks the key for
  every test, so a developer's `.env` cannot leak into the suite.
- **`POST /runs` is restricted.** Bundled scenarios and registered agents
  only, with an hourly cap, because the deployed API is public and each run
  can spend judge quota. Arbitrary scenario YAML stays a CLI feature.
- **Runs are synchronous.** `POST /runs` answers when the run is graded. A
  queue is the first thing to add for scale.
- **One store class, two backends.** SQL is written once with `?`
  placeholders. SQLite for local work; Postgres through a checked connection
  pool for the deployment, because Render's free tier has no persistent disk
  and Neon closes idle connections when it scales to zero. `REAL` becomes
  `DOUBLE PRECISION` on Postgres so 42.9 reads back as 42.9. JSON columns
  stay text on both.
- **The dashboard fetches in the browser.** No server-side secrets, and the
  pages deploy as static output. It polls `/health` first and shows a
  "waking the backend" message during a cold start.
- **Next.js 16 keeps a page's state while you are on another page.** The
  start-run form resets its "Running" state after navigating, and the run
  list reloads when the home page becomes visible again.
- **Trace viewer.** A call renders as one block when the agent saw what the
  tool returned, and splits into two when a fault changed it. The difference
  is found by trimming the shared start and end of the two payloads.

## Verified

- 138 tests pass (120 before this sprint's store work, plus 18 store tests
  that run on SQLite and on a real Postgres 16).
- The live judge was run with a real Groq key: 0/2 and 0/2 for the fragile
  agent on `flaky-ticketing`, 2/2 and 2/2 for the careful one.
- A clean, non-editable `pip install ".[postgres]"` serves the API on
  Postgres with the same command the Dockerfile uses.
- Dashboard: build and lint clean; browser check with no console errors.

## Not verified

- The Docker image itself was not built (no Docker where this was developed).
- Nothing has run on Neon, Render or Vercel yet.
- The judge's rows were not seen rendered in the dashboard.

## Open questions for Sprint 4

- The runner is still tied to the demo ticket desk; real agents need a tool
  environment interface.
- Which open-source agents speak MCP protocol revision 2.x.
- Score weights are still the starting values.

## Hardening pass before deployment (2026-12-09)

- **Interrupted runs.** At startup the API marks runs still `running` after
  10 minutes as `interrupted`, so a host restart cannot leave a run stuck.
- **Judge time budget.** 12 s per request, three attempts, and a 40 s ceiling
  on the whole exchange, so a slow provider cannot hold `POST /runs` past a
  host's request timeout.
- **No prepared statements on Postgres.** psycopg prepares a statement after
  five uses by default, which can fail behind a transaction-mode pooler such
  as Neon's pooled endpoint.
- **Pinned container build.** `constraints.txt` fixes every dependency
  version for Python 3.12. The full suite passes on Python 3.12 with exactly
  those versions, run against the installed package.
- **Response headers** on the API and the dashboard: no sniffing, no framing.
- **Concurrent runs** through the API are tested and stay isolated.
- **Dashboard onboarding.** Three steps on the home page, a description of
  each demo agent, a "How to read this page" guide on every run, and a footer
  with the repo link and a note on what is scripted and what an LLM rates.
- **CI.** GitHub Actions runs the tests on Python 3.10 and 3.13, on the pinned
  set, and lints and builds the dashboard.

Suite is now 146 tests.
