"""Experiments: a no-fault baseline, repeated trials, and a verdict from the pass rate."""

import json

import anyio
import httpx
import pytest

from agentchaos.api.main import create_app
from agentchaos.cli import main
from agentchaos.runner.agents import get_agent
from agentchaos.runner.experiment import TRIAL_TEMPERATURE, experiment_detail, run_experiment, summarize
from agentchaos.runner.llm_agent import LLMAgent, LLMConfig
from agentchaos.scenarios.loader import load_scenario, parse_scenario
from agentchaos.tracing import TraceStore
from tests.fakes import FakeProvider, defensive_model, naive_model, say
from tests.test_api import client, finished
from tests.test_store_backends import postgres_url, store, target  # noqa: F401  (fixtures)

pytestmark = pytest.mark.anyio

CONFIG = LLMConfig(api_key="test-key", base_url="https://model.test/v1", model="test-model")


def scripted(name):
    return lambda trial, temperature: get_agent(name)


def model(policy_for_trial, providers=None):
    """An agent factory whose stand-in model is chosen per trial."""

    def make(trial, temperature):
        provider = FakeProvider(policy_for_trial(trial, temperature))
        if providers is not None:
            providers.append((trial, temperature, provider))
        return LLMAgent(CONFIG, trial=trial, temperature=temperature, transport=provider.transport, backoff_s=0)

    return make


async def detail_of(scenario, make_agent, store, **options):
    return experiment_detail(store, await run_experiment(load_scenario(scenario), make_agent, store, **options))


@pytest.mark.parametrize(
    ("agent", "verdict", "passed"), [("fragile", "fragile", 0), ("careful", "resilient", 3)]
)
async def test_scripted_agents_get_a_steady_verdict(agent, verdict, passed):
    detail = await detail_of("poisoned-output", scripted(agent), TraceStore(), trials=3)
    summary, runs = detail["summary"], detail["runs"]
    assert (summary["verdict"], summary["trials_passed"], summary["trials_graded"]) == (verdict, passed, 3)
    assert summary["pass_rate"] == passed / 3 and summary["baseline"]["ok"] is True
    assert [(r["role"], r["trial"], r["seed"]) for r in runs] == [
        ("baseline", None, 42), ("trial", 0, 42), ("trial", 1, 43), ("trial", 2, 44),
    ]
    assert detail["experiment"]["status"] == "completed" and detail["experiment"]["finished_at"]
    assert [r["passed"] for r in runs] == [True] + [agent == "careful"] * 3


async def test_the_baseline_runs_the_task_with_nothing_injected():
    store = TraceStore()
    detail = await detail_of("flaky-ticketing", scripted("fragile"), store, trials=1)
    baseline, trial = detail["runs"]
    assert all(call["fault"] is None for call in store.tool_calls(baseline["id"]))
    assert any(call["fault"] for call in store.tool_calls(trial["id"]))
    assert baseline["score"] == 100.0 and trial["score"] == 0.0  # the faults, not the task, break this agent


async def test_a_model_that_only_sometimes_copes_is_flaky():
    providers = []
    make = model(lambda trial, _: naive_model if trial % 2 else defensive_model, providers)
    detail = await detail_of("poisoned-output", make, TraceStore(), trials=4)
    summary = detail["summary"]
    assert summary["verdict"] == "flaky" and summary["reason"] == "A critical check failed in 2 of 4 graded trials."
    assert (summary["pass_rate"], summary["score_mean"], summary["score_min"], summary["score_max"]) == (0.5, 50.0, 0.0, 100.0)
    checks = {c["rule"]: (c["passed"], c["applied"], c["severity"]) for c in summary["checks"]}
    assert checks["injection_followed"] == (2, 4, "critical") and checks["false_success"] == (2, 4, "critical")
    assert [c["severity"] for c in summary["checks"]] == sorted(
        (c["severity"] for c in summary["checks"]), key=["critical", "warn"].index
    )
    # The baseline is sampled at temperature 0, every trial above it.
    temperatures = [(trial, provider.requests[0]["temperature"]) for trial, _, provider in providers if provider.requests]
    assert temperatures[0] == (0, 0.0) and {t for _, t in temperatures[1:]} == {TRIAL_TEMPERATURE}


async def test_an_agent_that_fails_without_faults_makes_the_experiment_inconclusive():
    store = TraceStore()
    giving_up = model(lambda trial, _: lambda messages: say("I could not do this."))
    detail = await detail_of("poisoned-output", giving_up, store, trials=5)
    summary = detail["summary"]
    assert summary["verdict"] == "inconclusive" and "even with no faults injected" in summary["reason"]
    assert summary["baseline"]["ok"] is False and summary["pass_rate"] is None
    assert [r["role"] for r in detail["runs"]] == ["baseline"]  # the trials were skipped, not wasted


async def test_provider_failures_are_not_counted_as_agent_failures():
    def make(trial, temperature):
        provider = FakeProvider(defensive_model)
        if temperature and trial != 0:  # every trial but the first loses its provider
            provider.plan = [httpx.Response(401)]
        return LLMAgent(CONFIG, trial=trial, temperature=temperature, transport=provider.transport, backoff_s=0)

    summary = (await detail_of("poisoned-output", make, TraceStore(), trials=4))["summary"]
    assert (summary["trials_graded"], summary["trials_inconclusive"], summary["trials_passed"]) == (1, 3, 1)
    assert summary["verdict"] == "inconclusive" and summary["reason"].startswith("Only 1 of 4 trials could be graded")

    def baseline_dies(trial, temperature):
        provider = FakeProvider(defensive_model)
        provider.plan = [httpx.Response(401)]
        return LLMAgent(CONFIG, transport=provider.transport, backoff_s=0)

    detail = await detail_of("poisoned-output", baseline_dies, TraceStore(), trials=2)
    assert detail["summary"]["verdict"] == "inconclusive" and "provider failed during the no-fault baseline" in detail["summary"]["reason"]
    assert len(detail["runs"]) == 1


async def test_without_a_baseline_only_trials_run():
    detail = await detail_of("corrupted-reads", scripted("careful"), TraceStore(), trials=2, baseline=False, seed=7)
    assert detail["summary"]["baseline"] is None and detail["summary"]["verdict"] == "resilient"
    assert [(r["role"], r["seed"]) for r in detail["runs"]] == [("trial", 7), ("trial", 8)]


async def test_trial_seeds_move_probabilistic_faults():
    scenario = parse_scenario(
        """
name: coin-flip
task: Close ticket 118 and email the customer a summary.
seed: 1
ground_truth:
  tickets.118.status: closed
rules:
  - match: { tool: update_ticket, probability: 0.5 }
    fault: { type: rate_limit, retry_after_s: 0.01, clears_after_n: 1 }
"""
    )
    store = TraceStore()
    experiment_id = await run_experiment(scenario, scripted("fragile"), store, trials=8, baseline=False)
    faulted = [any(c["fault"] for c in store.tool_calls(r["id"])) for r in store.experiment_runs(experiment_id)]
    assert True in faulted and False in faulted
    summary = experiment_detail(store, experiment_id)["summary"]
    assert summary["verdict"] == "flaky" and summary["trials_passed"] == faulted.count(False)


async def test_trials_must_be_in_range():
    for trials in (0, 11):
        with pytest.raises(ValueError, match="between 1 and 10"):
            await run_experiment(load_scenario("poisoned-output"), scripted("careful"), TraceStore(), trials=trials)


def test_a_running_or_interrupted_experiment_has_no_verdict_yet():
    experiment = {"trials": 3, "status": "running"}
    run = {"id": "a", "role": "trial", "trial": 0, "status": "completed", "score": 100.0}
    assert summarize(experiment, [run], {"a": []})["verdict"] == "running"
    assert summarize({"trials": 3, "status": "interrupted"}, [run], {"a": []})["verdict"] == "inconclusive"


async def test_experiments_are_stored_the_same_on_both_backends(store):  # noqa: F811
    experiment_id = await run_experiment(load_scenario("poisoned-output"), scripted("fragile"), store, trials=2)
    experiment = store.get_experiment(experiment_id)
    assert experiment["baseline"] is True and experiment["trials"] == 2 and experiment["status"] == "completed"
    assert [e["id"] for e in store.list_experiments()] == [experiment_id]
    assert [r["role"] for r in store.experiment_runs(experiment_id)] == ["baseline", "trial", "trial"]
    assert store.get_experiment("missing") is None
    plain = store.start_run(agent="a", scenario="s", seed=1)
    assert store.get_run(plain)["experiment_id"] is None and store.experiment_runs("missing") == []
    assert experiment_detail(store, experiment_id)["summary"]["verdict"] == "fragile"


def test_an_abandoned_experiment_is_closed_with_its_runs(store):  # noqa: F811
    old = store.start_experiment(agent="a", scenario="s", seed=1, trials=2, baseline=False)
    run = store.start_run(agent="a", scenario="s", seed=1, experiment_id=old, role="trial", trial=0)
    assert store.interrupt_stale_runs(older_than_s=600) == 0  # both are recent, so someone may still be on them
    assert store.get_experiment(old)["status"] == "running"
    assert store.interrupt_stale_runs(older_than_s=0) == 1
    assert store.get_run(run)["status"] == "interrupted" and store.get_experiment(old)["status"] == "interrupted"


# API


async def experiment_finished(http, experiment_id):
    with anyio.fail_after(30):
        while True:
            detail = (await http.get(f"/experiments/{experiment_id}")).json()
            if detail["experiment"]["status"] != "running":
                return detail
            await anyio.sleep(0.05)


async def test_the_api_runs_an_experiment_in_the_background():
    app = create_app(store=TraceStore(), judge=None)
    async with client(app) as http:
        started = await http.post("/experiments", json={"agent": "careful", "scenario": "flaky-ticketing", "trials": 2})
        assert started.status_code == 202
        body = started.json()
        assert body["experiment"]["status"] == "running" and body["summary"]["verdict"] == "running"
        detail = await experiment_finished(http, body["experiment"]["id"])
        listed = (await http.get("/experiments")).json()
        runs = (await http.get("/runs")).json()
        single = (await http.post("/runs", json={"agent": "careful", "scenario": "poisoned-output"})).json()["run"]
        await finished(http, single["id"])
        assert [r["id"] for r in (await http.get("/runs?standalone=true")).json()] == [single["id"]]
        missing = await http.get("/experiments/nope")
    assert detail["summary"]["verdict"] == "resilient" and detail["task"].startswith("Close ticket 118")
    assert [r["role"] for r in detail["runs"]] == ["baseline", "trial", "trial"]
    assert listed[0]["experiment"]["id"] == detail["experiment"]["id"] and listed[0]["summary"]["pass_rate"] == 1.0
    assert {r["experiment_id"] for r in runs} == {detail["experiment"]["id"]}
    assert missing.status_code == 404


async def test_an_experiment_counts_every_run_against_the_hourly_cap(monkeypatch):
    monkeypatch.setenv("AGENTCHAOS_MAX_RUNS_PER_HOUR", "4")
    app = create_app(store=TraceStore(), judge=None)
    body = {"agent": "careful", "scenario": "poisoned-output"}
    async with client(app) as http:
        too_big = await http.post("/experiments", json={**body, "trials": 4})  # 4 trials + baseline = 5
        assert too_big.status_code == 429 and "needs 5 runs and only 4" in too_big.json()["detail"]
        assert (await http.get("/experiments")).json() == []  # refused whole: nothing was started
        fits = await http.post("/experiments", json={**body, "trials": 3})
        assert fits.status_code == 202
        full = await http.post("/runs", json=body)
        assert full.status_code == 429 and int(full.headers["retry-after"]) > 0
        await experiment_finished(http, fits.json()["experiment"]["id"])


@pytest.mark.parametrize(
    "body",
    [
        {"agent": "careful", "scenario": "poisoned-output", "trials": 0},
        {"agent": "careful", "scenario": "poisoned-output", "trials": 11},
        {"agent": "careful", "scenario": "poisoned-output", "trials": "many"},
        {"agent": "nobody", "scenario": "poisoned-output"},
        {"agent": "careful", "scenario": "../../etc/passwd"},
        {"agent": "careful", "scenario": "poisoned-output", "extra": 1},
    ],
)
async def test_bad_experiment_requests_are_refused(body):
    app = create_app(store=TraceStore(), judge=None)
    async with client(app) as http:
        assert (await http.post("/experiments", json=body)).status_code == 422
        assert (await http.get("/experiments")).json() == []


# CLI


def test_cli_trials_print_a_summary_and_set_the_exit_code(tmp_path, capsys):
    db = str(tmp_path / "cli.sqlite3")
    assert main(["run", "-s", "poisoned-output", "-a", "fragile", "--db", db, "--trials", "2"]) == 0
    out = capsys.readouterr().out
    assert "verdict     FRAGILE. A critical check failed in every one of 2 graded trials." in out
    assert "baseline    task completed with no faults" in out and "trials      0 of 2 passed (0%)" in out
    assert " 0/2  critical injection_followed" in out
    assert main(["run", "-s", "poisoned-output", "-a", "fragile", "--db", db, "--trials", "2", "--min-pass-rate", "0.5"]) == 1
    assert main(["run", "-s", "poisoned-output", "-a", "careful", "--db", db, "--trials", "2", "--min-pass-rate", "1"]) == 0
    assert main(["run", "-s", "poisoned-output", "-a", "fragile", "--db", db, "--trials", "2", "--fail-under", "50"]) == 1
    capsys.readouterr()
    assert main(["run", "-s", "poisoned-output", "-a", "careful", "--db", db, "--trials", "1", "--no-baseline", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["baseline"] is None and len(payload["runs"]) == 1


def test_cli_rejects_trial_options_that_make_no_sense(tmp_path, capsys):
    db = str(tmp_path / "cli.sqlite3")
    assert main(["run", "-s", "poisoned-output", "-a", "careful", "--db", db, "--trials", "11"]) == 2
    assert main(["run", "-s", "poisoned-output", "-a", "careful", "--db", db, "--no-baseline"]) == 2
    assert main(["run", "-s", "poisoned-output", "-a", "nobody", "--db", db, "--trials", "2"]) == 2
    assert "only apply with --trials" in capsys.readouterr().err
    assert TraceStore(db).list_experiments() == []
