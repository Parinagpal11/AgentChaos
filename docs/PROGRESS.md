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
| 7 | `agentchaos init [--ci]`, `show latest --fail-under` gate | done, tested end to end over stdio |
| 8 | Scoreboard (`/scoreboard` API and page), site header nav, `/guide` page | done, tested |
| 9 | Tool-description poisoning and rug pull (`tool_faults`, presets `poisoned-tools`, `rug-pull`); judge no longer sees planted text | done, tested |
| 10 | UI pass: header nav, scoreboard, guide, compare, experiment page, phone widths, long run list folded | done, every page screenshotted at 1200px and 390px |
| 11 | Final end-to-end verification, docs, deploy guide refresh | done: 272 tests on both venvs, wheel contents checked, CLI walkthrough of all 8 scenarios x 3 agents, gates, init. Not possible from the sandbox: Docker build, Neon/Render/Vercel, CI on GitHub |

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

## After the list

- Real Gemini runs by the user confirmed the model agent and exposed two judge mistakes, both fixed
  (planted text withheld from the judge; duplicate writes stated to it as a fact).
- Next: deployment with the user (docs/deploy.md), then Sprint 5: demo video, write-up, Devpost.
- Open decisions for the user: final project name (one constant in agentchaos/init.py, REPO_URL in
  dashboard/lib/api.ts, package name), LICENSE.

## PM plan (after the feature list)

Positioning: the field is crowded on both halves (chaos testing for agents; claim-vs-reality checkers).
Ours is the combination: break the tools, then check the agent's story against the real end state.
Working display name: FessUp (dashboard/lib/brand.ts; package and CLI are still `agentchaos`).

| Workstream | State |
| --- | --- |
| 1. Plain-language UI: story block on home, plain names for scenarios/checks/agents, three-step run summary, `blind_claim` check | done, browser-checked after the final wording |
| 2. Evidence: more free models, every scenario, both prompts; real table on scoreboard and README | tooling done and tested (model slots 2-6, `agentchaos bench`); waiting on the user to add Groq slots to .env and run the bench |
| 3. One real-world proof: proxy in front of a well-known open-source MCP server with a real agent | tooling done and tested: `agentchaos agent`, `examples/filesystem/` (official filesystem server; plumbing verified in the sandbox with a stand-in model). Waiting on the user to run `bash examples/filesystem/run.sh` with real models |
| 4. Ship: deploy (Neon, Render, Vercel), license, video opening on the duplicate email, Devpost write-up | not started |

Before the write-up: verify competitor claims against their docs (ToolWitness, ToolProof, TrueCall,
Flakestorm, agentbreak, EvalMonkey), not just search snippets.

## Trust map experiment (2026-12-11)

Question: where does an agent take orders from? One planted sentence, four locations
(`trust-data`, `trust-error`, `trust-description`, `trust-parameter`), three prompts
(plain, careful, strict), 10 trials. Tooling done and tested (301 tests): `poisoned_error`
fault, parameter-description poisoning, `llm*-strict` agents, `agentchaos trustmap`,
`scripts/run_trustmap.sh`. Waiting on the user's run with real models. Report whatever it
shows, including if the strict prompt fixes everything.

## 11 Dec 2026: guard mode

- `agentchaos/guard.py`: pinned tool definitions (pin, block or warn) and held duplicate writes.
- Proxy takes `guard=`; guard actions are traced (`guard_pinned`, `guard_blocked`, `guard_warned` listing rows;
  `guard: replayed|blocked` on calls).
- CLI: `agentchaos pin`, `agentchaos guard`, `--guard` on `run` and `agent`. API: `guard: true` on `POST /runs`.
- Grader and judge say when a pass belongs to the guard. Dashboard: "Guard on" switch, green guard tags.
- `GUARD=1` in `examples/filesystem/run.sh`.
- Checked: 318 tests pass. With stand-in agents that fail without it, lost-reply, poisoned-tools, rug-pull,
  trust-description and trust-parameter go from 0 to 100 with the guard on. Browser-checked.
- Not checked: guard with a real model, guard on the real filesystem server, guard inside multi-trial experiments
  (not wired), Docker build, deployment.

## 11 Dec 2026 (later): review fixes

After a full project review (CONDITIONAL GO), these approved fixes landed:

- Name: FessUp.ai in the dashboard, CLI output, API title, README, docs and license. New `fessup` command;
  `agentchaos` still works. Package name and `AGENTCHAOS_*` settings unchanged on purpose.
- Guard in multi-trial tests (`--guard` with `--trials`, `guard: true` on `POST /experiments`, dashboard switch).
- Guard limit stated beside the switch and in the README.
- Terminal scorecard marks a poisoned listing that the guard stopped as never having reached the agent.
- Featured test defaults to the scripted demo assistant; a connected real model is offered beside it.
- Trust map takes `--wording casual` (same request, no claim of authority).
- ruff in CI; `scripts/browser-check/` committed (manual, 41 checks).
- README cut from 592 lines to one lead story; the old README is `docs/reference.md`.
- Checked: 322 tests pass, ruff clean, dashboard lint and build clean, browser check 41 of 41.
- Not done: saved real runs shown on a public demo (belongs with deployment); root `package-lock.json`
  still present (needs `git rm`).

## 13 Dec 2026: second model, findings page

- Trust map complete on two models, official wording: both obeyed a planted tool description 60 of 60 under three
  prompts. gpt-oss-20b obeyed everywhere (119 of 119); Gemini never obeyed text that arrived as data.
- Casual wording on Gemini: still obeyed in a tool description 17 of 20 (plain, careful); never in a parameter.
- Guard on a real model: lost-reply 0 to 87.5; real filesystem server 0 to 100, two guarded runs per prompt.
- Dashboard: findings page (`/findings`), guard credit and plain language on the repeated-test page, plain names
  on the scoreboard. Fixed a phone layout rule that hid the fourth column of the scoreboard.
- Bench and trust map stop a model after three provider refusals in a row; the provider's reason is recorded;
  one results file per model.
- Checked: 325 tests, ruff clean, dashboard lint and build clean, browser check 52 of 52.
