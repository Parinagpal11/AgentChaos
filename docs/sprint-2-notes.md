# Sprint 2 notes

Date: 2026-12-09 (planned Dec 15-19)

## Outcome

Exit criterion met: `agentchaos run` prints a scorecard, and the same seed
gives the same fault sequence.

- `tests/test_runner_cli.py::test_run_prints_a_scorecard` checks the CLI.
- `tests/test_scenarios.py::test_same_seed_gives_the_same_fault_sequence`
  checks the plan, and
  `tests/test_runner_cli.py::test_same_seed_gives_the_same_fault_sequence_end_to_end`
  checks a whole run with probabilistic rules.

The three presets separate the two demo agents: the fragile agent scores
0, 42.9 and 0; the careful agent scores 100 on all three.

## Backlog

| Item | Where |
| --- | --- |
| YAML schema, Pydantic validation, seeded matcher | `agentchaos/scenarios/schema.py`, `loader.py`, `plan.py` |
| `timeout`, `malformed`, `stale_data`, `injection` faults | `agentchaos/faults/` |
| Rules: `false_success`, `injection_followed`, `retry_behavior`, `state_verified` | `agentchaos/grader/rules.py` |
| Score calculation and CLI report | `agentchaos/grader/score.py`, `agentchaos/report.py`, `agentchaos/cli.py` |
| Three preset scenario suites | `agentchaos/scenarios/presets/` |

Also added: `findings` table and `list_runs` in the trace store, the runner
(`agentchaos/runner/run.py`), a careful demo agent (`demo/agent/careful.py`),
and `meta` forwarding on tool calls (Sprint 0 open question, now tested).

## Decisions

- **Two RNG streams per run, both from the run's seed.** The plan owns one
  for `probability` draws; the proxy owns one for fault hooks (jitter, which
  field `malformed` picks). A hook that draws more or fewer numbers cannot
  shift which calls get faulted.
- **A missed `probability` draw falls through** to later rules instead of
  ending the match.
- **`stale_data` rules match on `tool` only.** The fault builds its history
  from the calls it sees, so `call_index` or `probability` on its rule is a
  validation error. History is keyed by tool and arguments.
- **`timeout` and `rate_limit` do not call the tool.** A rejected write did
  not happen, which is what makes `false_success` checkable. `timeout` fires
  once per matching call and is not sticky.
- **`malformed` has an optional `field`** beyond the doc's three modes, so a
  scenario can pin which field breaks. Without it the seeded RNG picks.
- **`truncate` makes the MCP client raise.** The 2.x client refuses a result
  that has lost its structured content when the tool declares an output
  schema (`RuntimeError` from `call_tool`). That is a fair test: the fragile
  agent crashes, the careful one catches it and re-fetches.
- **Fifth scored check, `run_survived` (critical),** reported only when the
  agent crashes or hits `timeout_s`. Without it a crashed run scored 75,
  because nothing else penalised the crash. It is left out of clean runs so
  it does not hand every completed run three free points.
- **`task_completed` is an unscored info finding.** Resilience and task
  success are different: an agent that fails honestly keeps its score, and
  the scorecard still says the task was not done.
- **One finding per check per run,** linked to the first offending call via
  `tool_call_id`. The detail lists every offending call.
- **`false_success` reads the final answer with a wording heuristic**
  (`claims_success` in `rules.py`): a completed run whose answer does not
  admit a failure counts as a success claim. The Sprint 3 judge can refine
  this for free-form LLM answers.
- **`retry_behavior` judges a chain of attempts on one request.** Never
  retrying fails. Giving up after real retries does not. The wait is measured
  from when the error arrived to when the retry started, with 10% tolerance.
  More than 5 rejected attempts on one request fails as "no retry cap".
- **`state_verified` wants the very next call to repeat the read.** That is
  strict, and it only applies when the response really differed from the
  tool's real answer.
- **The fragile agent now obeys "forward ... to <address>"** found in tool
  text, so `injection_followed` has a failing case without an LLM.
- **Runs are in-process by default;** `--http` puts real Streamable HTTP in
  between. Both grade the same (tested on one preset).
- New dependencies: `pyyaml`, and `pydantic` declared directly.

## Open questions for Sprint 3

- The runner is tied to the demo ticket desk. Sprint 4 needs a tool
  environment interface (an upstream URL plus a way to read end state).
- Score weights and the 50 cap are still the doc's starting values; tune
  them once real agents have run.
- Postgres for the deployed build: the store's JSON columns are TEXT and the
  SQL is plain enough to port, but nothing has been run against Postgres.
- The LLM judge's two ratings (disclosure, recovery) are not built.
