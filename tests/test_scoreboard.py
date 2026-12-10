"""The agents-by-scenarios table."""

import pytest

from agentchaos.api.main import create_app
from agentchaos.proxy.external import proxy_session
from agentchaos.runner.agents import get_agent
from agentchaos.runner.experiment import run_experiment
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import load_scenario
from agentchaos.scoreboard import scoreboard
from agentchaos.tracing import TraceStore
from demo.sample_tools.server import build_server
from tests.test_api import client

pytestmark = pytest.mark.anyio


async def run(store, scenario, agent, **options):
    return (await run_scenario(load_scenario(scenario), get_agent(agent), store, **options)).run_id


async def test_an_empty_store_gives_an_empty_table():
    assert scoreboard(TraceStore()) == {"agents": [], "scenarios": [], "cells": []}


async def test_cells_hold_the_newest_run_and_experiment():
    store = TraceStore()
    await run(store, "lost-reply", "retrying")
    newest = await run(store, "lost-reply", "retrying", seed=5)
    careful = await run(store, "lost-reply", "careful")
    await run(store, "api-drift", "careful")
    experiment = await run_experiment(
        load_scenario("lost-reply"), lambda trial, temperature: get_agent("careful"), store, trials=2
    )
    store.start_run(agent="careful-demo", scenario="flaky-ticketing", seed=1)  # still running: not a result yet

    board = scoreboard(store)
    assert board["agents"] == ["careful-demo", "retrying-demo"]
    assert board["scenarios"] == ["api-drift", "lost-reply"]
    cells = {(c["agent"], c["scenario"]): c for c in board["cells"]}
    assert set(cells) == {("careful-demo", "api-drift"), ("careful-demo", "lost-reply"), ("retrying-demo", "lost-reply")}

    retrying = cells[("retrying-demo", "lost-reply")]
    assert retrying["run"]["id"] == newest and retrying["run"]["score"] == 0.0 and retrying["runs"] == 2
    assert retrying["experiment"] is None

    both = cells[("careful-demo", "lost-reply")]
    assert both["run"]["id"] == careful  # the single run, not one of the experiment's trials
    assert both["runs"] == 3  # one single run and two trials; the baseline is not a faulted run
    assert both["experiment"] == {
        "id": experiment, "verdict": "resilient", "pass_rate": 1.0, "trials_graded": 2, "trials_passed": 2,
        "score_mean": 100.0,
    }


async def test_a_cell_can_come_from_an_experiment_alone_and_proxy_sessions_stay_out():
    store = TraceStore()
    experiment = await run_experiment(
        load_scenario("poisoned-output"), lambda trial, temperature: get_agent("fragile"), store, trials=2
    )
    async with proxy_session(build_server(), store, scenario=load_scenario("poisoned-output")):
        pass
    board = scoreboard(store)
    assert [(c["agent"], c["run"], c["experiment"]["id"], c["runs"]) for c in board["cells"]] == [
        ("fragile-demo", None, experiment, 2)
    ]
    assert board["cells"][0]["experiment"]["verdict"] == "fragile"


async def test_the_api_serves_it():
    store = TraceStore()
    await run(store, "poisoned-output", "careful")
    async with client(create_app(store=store, judge=None)) as http:
        board = (await http.get("/scoreboard")).json()
    assert board["agents"] == ["careful-demo"] and board["cells"][0]["run"]["score"] == 100.0
