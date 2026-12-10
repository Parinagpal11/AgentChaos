# Build progress

Working list for the "match and beat the competitors" build. Each item is
finished and tested before the next one starts. Update this file when an
item's state changes.

| # | Item | State |
| --- | --- | --- |
| 1 | `agentchaos proxy` for your own MCP server (stdio and HTTP) | done, tested |
| 2 | Real LLM agent (OpenAI-compatible), cached replies, background runs with a live view | done, tested with stand-in models; live Gemini run still to do once the user adds a key |
| 3 | Repeated trials with pass rates, no-fault baseline, inconclusive result (CLI `--trials`, `/experiments`, dashboard page) | done, tested; browser-checked with a stand-in model |
| 4 | Lost-reply fault (`lost_reply`), `duplicate_effects` check, `lost-reply` preset, `retrying` demo agent, `list_emails` tool | done, tested |
| 5 | More faults: `server_error`, `empty_response`, `schema_drift`; presets `bad-gateway`, `api-drift`; tool annotations recorded in the trace | done, tested |
| 6 | Compare two runs (`agentchaos compare`, `/compare`, dashboard page with tick boxes) | done, tested, browser-checked |
| 7 | `agentchaos init` and a GitHub Actions example | next |
| 8 | Model comparison table in the dashboard | not started |
| 9 | Tool-description poisoning and rug pull | not started |
| 10 | UI pass: navigation, new pages, states, polish | not started |
| 11 | Final end-to-end verification, docs, deploy guide refresh | not started |

## Notes for whoever resumes

- Work happens in the user's folder; deleting files there is not permitted, so
  never run git write commands or non-editable builds inside it. Build and
  test copies in the sandbox home directory instead.
- Test venv: `~/venv-ac` (Python 3.10) and `~/py312venv` (pinned set).
  Dashboard scratch copy with node_modules: `~/dash`; copy sources back into
  `dashboard/` after `npm run build` and `npm run lint` pass.
- The user commits and pushes themselves. Give exact commands.
- The user's keys live only in `.env`. Never print them.
- Deployment (Neon, Render, Vercel) waits until the product is finished.
- Browser checks run in the cloud container (`/home/claude/ac`, `shotwork/exp.js`,
  `fakemodel.py` as the model provider); open the dashboard as `localhost`, not
  `127.0.0.1`, or CORS blocks it.
- The project will be renamed later; the name does not matter for now.
