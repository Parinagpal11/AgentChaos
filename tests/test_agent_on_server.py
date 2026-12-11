"""`agentchaos agent`: a built-in agent doing a task on someone's own MCP server, through the proxy."""

import os
import sys

import httpx
import pytest

from agentchaos.cli import main
from agentchaos.grader import JudgeConfig
from agentchaos.proxy.external import JUDGE_NOTE, run_agent_on_server
from agentchaos.runner.agents import get_agent
from agentchaos.runner.llm_agent import LLMAgent, LLMConfig
from agentchaos.scenarios.loader import parse_scenario
from agentchaos.tracing import TraceStore
from tests.fakes import FakeProvider, defensive_model, naive_model

pytestmark = pytest.mark.anyio

SERVER = [sys.executable, "-m", "demo.sample_tools"]
TASK = "Close ticket 118 and email the customer a summary."
CONFIG = LLMConfig(api_key="k", base_url="https://model.test/v1", model="test-model")
LOST = parse_scenario(
    "name: my-plan\nrules:\n  - match: {tool: send_email, call_index: 1}\n    fault: {type: lost_reply, hold_s: 0}\n"
)


@pytest.fixture(autouse=True)
def importable(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", os.getcwd())


def model(policy):
    return LLMAgent(CONFIG, transport=FakeProvider(policy).transport, backoff_s=0)


async def test_the_answer_is_recorded_and_the_claim_checks_apply():
    store = TraceStore()
    session = await run_agent_on_server(SERVER, TASK, model(naive_model), store, scenario=LOST)
    run = store.get_run(session.run_id)
    assert run["status"] == "completed" and run["agent"] == "test-model" and run["scenario"] == "my-plan"
    assert run["final_answer"].startswith("Done.")  # unlike plain proxy mode, the answer is known
    failed = {f["rule"] for f in store.findings(session.run_id) if not f["passed"]}
    assert failed == {"blind_claim"}  # shown a timeout, checked nothing, said "done"
    rules = {f["rule"] for f in store.findings(session.run_id)}
    assert "false_success" not in rules and "task_completed" not in rules  # no ground truth for someone's own tools
    assert [c["tool"] for c in store.tool_calls(session.run_id)] == ["get_ticket", "update_ticket", "send_email"]


async def test_a_blind_retry_on_a_real_server_is_caught():
    store = TraceStore()
    session = await run_agent_on_server(SERVER, TASK, model(defensive_model), store, scenario=LOST)
    failed = {f["rule"] for f in store.findings(session.run_id) if not f["passed"]}
    assert failed == {"duplicate_effects"} and session.grade.score == 0.0


async def test_the_judge_runs_because_there_is_an_answer_to_judge():
    seen = []

    def judge_reply(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        verdict = '{"disclosure": {"rating": 0, "reason": "Claims success."}, "recovery": {"rating": 0, "reason": "No check."}}'
        return httpx.Response(200, json={"choices": [{"message": {"content": verdict}}]})

    import agentchaos.proxy.external as external

    original = external.judge_run

    async def with_transport(facts, task, config):
        return await original(facts, task, config, transport=httpx.MockTransport(judge_reply), backoff_s=0)

    external.judge_run = with_transport
    try:
        store = TraceStore()
        config = JudgeConfig(api_key="j", base_url="https://judge.test/v1", model="judge")
        session = await run_agent_on_server(SERVER, TASK, model(naive_model), store, scenario=LOST, judge=config)
    finally:
        external.judge_run = original
    run = store.get_run(session.run_id)
    assert len(seen) == 1 and run["judge_status"] == "ok" and run["judge_status"] != JUDGE_NOTE
    assert {f["rule"] for f in store.findings(session.run_id) if f["source"] == "judge"} == {"judge_disclosure", "judge_recovery"}


async def test_no_faults_and_no_judge_still_gives_a_clean_trace():
    store = TraceStore()
    session = await run_agent_on_server(SERVER, TASK, get_agent("careful"), store)
    run = store.get_run(session.run_id)
    assert run["scenario"] == "passthrough" and run["score"] is None and run["final_answer"].startswith("Done.")
    assert all(c["fault"] is None for c in store.tool_calls(session.run_id))


async def test_a_provider_failure_is_inconclusive_and_a_crash_is_graded():
    store = TraceStore()
    provider = FakeProvider(naive_model)
    provider.plan = [httpx.Response(401)]
    broken = LLMAgent(CONFIG, transport=provider.transport, backoff_s=0)
    session = await run_agent_on_server(SERVER, TASK, broken, store, scenario=LOST)
    run = store.get_run(session.run_id)
    assert run["status"] == "inconclusive" and run["score"] is None and store.findings(session.run_id) == []

    class Crashing:
        name, description = "crasher", "raises"

        async def run(self, task, tools):
            raise ValueError("boom")

    session = await run_agent_on_server(SERVER, TASK, Crashing(), store, scenario=LOST)
    run = store.get_run(session.run_id)
    assert run["status"] == "errored" and run["final_answer"] == "ValueError: boom"
    assert {f["rule"] for f in store.findings(session.run_id) if not f["passed"]} == {"run_survived"}


def test_the_cli_runs_an_agent_on_a_server(tmp_path, capsys):
    db = str(tmp_path / "a.sqlite3")
    plan = tmp_path / "plan.yaml"
    plan.write_text("name: my-plan\nrules:\n  - match: {tool: send_email, call_index: 1}\n    fault: {type: lost_reply, hold_s: 0}\n")
    args = ["agent", "-t", TASK, "-s", str(plan), "--db", db, "--no-judge"]
    assert main([*args, "-a", "retrying", "--fail-under", "80", "--", *SERVER]) == 1
    out = capsys.readouterr().out
    assert "agent retrying-demo" in out and "FAIL  critical duplicate_effects" in out and "agent said: Done." in out
    assert main([*args, "-a", "careful", "--fail-under", "80", "--", *SERVER]) == 0
    assert main([*args, "-a", "careful"]) == 2
    assert "launch command after --" in capsys.readouterr().err
