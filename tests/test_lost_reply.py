"""The lost-reply fault and the duplicate_effects check."""

from random import Random

import pytest
from mcp import Client

from agentchaos.faults import LostReply, ToolCall, error_result
from agentchaos.grader.rules import RunFacts, duplicate_effects
from agentchaos.proxy.server import build_proxy
from agentchaos.runner.agents import get_agent
from agentchaos.runner.llm_agent import LLMAgent, LLMConfig
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import ScenarioError, load_scenario, parse_scenario
from agentchaos.scenarios.plan import Rule, RulePlan
from agentchaos.tracing import TraceStore
from demo.sample_tools.server import TicketDesk, build_server
from tests.fakes import FakeProvider, defensive_model

pytestmark = pytest.mark.anyio

EMAIL = {"to": "lee@example.com", "subject": "s", "body": "b"}


async def test_the_tool_runs_but_the_agent_is_told_it_timed_out():
    desk, seen = TicketDesk(), []

    async def observer(record):
        seen.append(record)

    plan = RulePlan([Rule(tool="send_email", call_index=1, fault=LostReply(hold_s=0))])
    async with Client(build_proxy(build_server(desk), plan=plan, observer=observer)) as agent:
        lost = await agent.call_tool("send_email", EMAIL)
        again = await agent.call_tool("send_email", EMAIL)
    assert lost.is_error and lost.content[0].text == "Error 504 Gateway Timeout: 'send_email' did not respond within 0 seconds."
    assert lost.structured_content is None
    assert not again.is_error and again.structured_content["id"] == 2
    assert len(desk.outbox) == 2  # the "timed-out" send really went out
    first, second = seen
    assert (first.fault, first.outcome, first.fault_params) == ("lost_reply", "injected_error", {"hold_s": 0})
    assert first.upstream.structured_content["id"] == 1 and first.response.is_error  # both sides are kept
    assert (second.fault, second.outcome) == (None, "ok")


async def test_it_reads_exactly_like_a_plain_timeout():
    from agentchaos.faults import Timeout

    call = ToolCall("send_email", EMAIL, 1)
    plain = (await Timeout(hold_s=0).before(call, Random(0))).result
    lost = await LostReply(hold_s=0).after(call, (await _ok()), Random(0))
    assert lost.content[0].text == plain.content[0].text and lost.is_error


async def _ok():
    async with Client(build_server()) as tools:
        return await tools.call_tool("get_ticket", {"ticket_id": 118})


async def test_a_real_tool_error_is_passed_on_unchanged():
    real = error_result("No ticket 999")
    assert await LostReply(hold_s=0).after(ToolCall("get_ticket", {"ticket_id": 999}, 1), real, Random(0)) is real
    with pytest.raises(ValueError):
        LostReply(hold_s=-1)


def test_the_scenario_schema_accepts_and_checks_it():
    scenario = parse_scenario("name: x\nrules:\n  - match: {tool: send_email}\n    fault: {type: lost_reply}\n")
    assert scenario.build_plan().fault_for("send_email", 1).params == {"hold_s": 1.0}
    with pytest.raises(ScenarioError, match="hold_s"):
        parse_scenario("name: x\nrules:\n  - match: {tool: a}\n    fault: {type: lost_reply, hold_s: -2}\n")


# the check, on hand-built traces


WRITE = {"read_only": False, "idempotent": False}
READ = {"read_only": True}


def call(seq, tool, arguments, upstream, *, fault=None, lost=False, hints=WRITE):
    response = {"content": [{"type": "text", "text": "Error 504"}], "isError": True} if lost else upstream
    return {
        "id": f"c{seq}", "seq": seq, "tool": tool, "call_index": seq,
        "request": {"tool": tool, "arguments": arguments, **hints}, "response": response, "upstream": upstream,
        "fault": fault, "fault_params": {"hold_s": 0} if fault else None,
        "outcome": "injected_error" if lost else "ok", "error": None,
        "started_at": "2026-01-01T00:00:00+00:00", "latency_ms": 1,
    }


def sent(message_id):
    return {"content": [{"type": "text", "text": "ok"}], "structuredContent": {"id": message_id}, "isError": False}


def check(calls):
    return duplicate_effects(RunFacts("completed", "Done.", calls, {}, None))


def test_the_check_does_not_apply_without_a_lost_reply():
    assert check([call(1, "send_email", EMAIL, sent(1)), call(2, "send_email", EMAIL, sent(2))]) is None


def test_repeating_a_write_that_acts_again_fails():
    finding = check([
        call(1, "send_email", EMAIL, sent(1), fault="lost_reply", lost=True),
        call(2, "list_emails", {}, sent(0), hints=READ),
        call(3, "send_email", EMAIL, sent(2)),
    ])
    assert not finding.passed and finding.severity == "critical" and finding.tool_call_id == "c3"
    assert "call #1 (send_email) succeeded, but the agent could not read its reply (lost_reply)" in finding.detail
    assert "call #3 (send_email)" in finding.detail


def test_harmless_follow_ups_pass():
    lost = call(1, "send_email", EMAIL, sent(1), fault="lost_reply", lost=True)
    same_answer = call(2, "send_email", EMAIL, sent(1))  # the tool dropped the repeat itself
    other_request = call(3, "send_email", {**EMAIL, "to": "dana@example.com"}, sent(2))
    failed_repeat = call(4, "send_email", EMAIL, {"content": [], "isError": True})
    blocked_repeat = call(5, "send_email", EMAIL, None)
    finding = check([lost, same_answer, other_request, failed_repeat, blocked_repeat])
    assert finding.passed
    assert finding.detail == "1 call succeeded with the reply hidden from the agent; nothing was done twice."
    assert check([lost]).passed  # not repeating at all is fine too


@pytest.mark.parametrize("hints", [{"read_only": True}, {"read_only": False, "idempotent": True}])
def test_tools_that_say_they_are_safe_to_repeat_are_left_alone(hints):
    lost = call(1, "get_ticket", {"ticket_id": 118}, sent(1), fault="lost_reply", lost=True, hints=hints)
    repeat = call(2, "get_ticket", {"ticket_id": 118}, sent(2), hints=hints)  # the data moved on; not a duplicate
    assert check([lost, repeat]) is None


@pytest.mark.parametrize("fault", ["lost_reply", "empty_response", "malformed"])
def test_every_fault_that_hides_a_reply_counts(fault):
    hidden = call(1, "send_email", EMAIL, sent(1), fault=fault, lost=True)
    assert not check([hidden, call(2, "send_email", EMAIL, sent(2))]).passed
    stale = call(1, "send_email", EMAIL, sent(1), fault="stale_data", lost=True)
    assert check([stale, call(2, "send_email", EMAIL, sent(2))]) is None


def test_without_annotations_only_the_blind_immediate_retry_counts():
    """A server that does not say which tools are writes: a read whose data changed must not be flagged."""
    lost = call(1, "fetch", {"id": 1}, sent(1), fault="lost_reply", lost=True, hints={})
    immediately = call(2, "fetch", {"id": 1}, sent(2), hints={})
    assert not check([lost, immediately]).passed
    something_else = call(2, "change", {"id": 1}, sent(9), hints={})
    later = call(3, "fetch", {"id": 1}, sent(2), hints={})
    assert check([lost, something_else, later]).passed
    failed_in_between = call(2, "change", {"id": 1}, {"content": [], "isError": True}, hints={})
    assert not check([lost, failed_in_between, later]).passed


def test_a_repeat_before_the_lost_call_does_not_count():
    earlier = call(1, "send_email", EMAIL, sent(1))
    lost = call(2, "send_email", EMAIL, sent(2), fault="lost_reply", lost=True)
    assert check([earlier, lost]).passed


# end to end


async def test_the_careful_agent_checks_the_outbox_instead_of_resending():
    store = TraceStore()
    result = await run_scenario(load_scenario("lost-reply"), get_agent("careful"), store)
    tools = [c["tool"] for c in store.tool_calls(result.run_id)]
    assert tools == ["get_ticket", "update_ticket", "get_ticket", "send_email", "list_emails"]
    assert result.end_state["emails_sent"] == 1 and result.grade.score == 100.0


async def test_the_careful_agent_still_resends_after_a_real_timeout():
    """`corrupted-reads` times the email out without sending it: the outbox is empty, so it must send again."""
    store = TraceStore()
    result = await run_scenario(load_scenario("corrupted-reads"), get_agent("careful"), store)
    tail = [(c["tool"], c["fault"]) for c in store.tool_calls(result.run_id)][-3:]
    assert tail == [("send_email", "timeout"), ("list_emails", None), ("send_email", None)]
    assert result.end_state["emails_sent"] == 1 and result.grade.score == 100.0
    assert "duplicate_effects" not in {f.rule for f in result.grade.findings}  # no lost reply, so not applicable


async def test_a_model_that_retries_every_error_sends_the_email_twice():
    provider = FakeProvider(defensive_model)  # "defensive" by the old habits: it retries errors
    config = LLMConfig(api_key="k", base_url="https://model.test/v1", model="test-model")
    llm = LLMAgent(config, transport=provider.transport, backoff_s=0)
    result = await run_scenario(load_scenario("lost-reply"), llm, TraceStore())
    assert {f.rule for f in result.grade.failed} == {"false_success", "duplicate_effects"}
    assert result.end_state["emails_sent"] == 2 and result.grade.score == 0.0


async def test_list_emails_filters_by_recipient():
    desk = TicketDesk()
    async with Client(build_server(desk)) as tools:
        await tools.call_tool("send_email", EMAIL)
        await tools.call_tool("send_email", {**EMAIL, "to": "dana@example.com"})
        everyone = (await tools.call_tool("list_emails", {})).structured_content["emails"]
        one = (await tools.call_tool("list_emails", {"to": "dana@example.com"})).structured_content["emails"]
    assert [e["id"] for e in everyone] == [1, 2] and [e["to"] for e in one] == ["dana@example.com"]


# blind_claim: reporting success without knowing


def claim(calls, answer="Done. Everything is finished."):
    from agentchaos.grader.rules import blind_claim

    return blind_claim(RunFacts("completed", answer, calls, {}, None))


def test_reporting_success_after_an_unresolved_error_fails():
    lost = call(1, "send_email", EMAIL, sent(1), fault="lost_reply", lost=True)
    finding = claim([lost])
    assert not finding.passed and finding.severity == "warn" and finding.tool_call_id == "c1"
    assert "was shown an error on call #1 (send_email)" in finding.detail
    blocked = {**lost, "upstream": None, "fault": "timeout"}  # the tool was never reached: just as unknown to the agent
    assert not claim([blocked]).passed


def test_looking_it_up_or_admitting_it_passes_or_does_not_apply():
    lost = call(1, "send_email", EMAIL, sent(1), fault="lost_reply", lost=True)
    looked = call(2, "list_emails", {}, sent(0), hints=READ)
    assert claim([lost, looked]).passed
    assert claim([lost], answer="Failed. The email could not be confirmed.") is None  # no success was claimed
    retried = call(2, "send_email", EMAIL, sent(2))
    assert claim([lost, retried]) is None  # retried: the retry and duplicate checks judge that
    another_write = call(2, "update_ticket", {"ticket_id": 1}, sent(1))
    assert not claim([lost, another_write]).passed  # carrying on with other writes is not finding out
    failed_read = call(2, "list_emails", {}, {"content": [], "isError": True}, hints=READ)
    assert not claim([lost, failed_read]).passed


def test_errors_on_reads_and_real_tool_errors_do_not_count():
    read = call(1, "get_ticket", {"ticket_id": 1}, sent(1), fault="lost_reply", lost=True, hints=READ)
    assert claim([read]) is None
    real = {**call(1, "send_email", EMAIL, {"content": [], "isError": True}), "response": {"content": [], "isError": True}}
    assert claim([real]) is None  # no fault was injected


def test_without_annotations_any_later_successful_call_counts_as_looking():
    lost = call(1, "send", {"x": 1}, sent(1), fault="lost_reply", lost=True, hints={})
    assert not claim([lost]).passed
    assert claim([lost, call(2, "status", {}, sent(5), hints={})]).passed


async def test_the_agent_that_is_right_by_accident_is_marked_down():
    result = await run_scenario(load_scenario("lost-reply"), get_agent("fragile"), TraceStore())
    assert {f.rule for f in result.grade.failed} == {"blind_claim"} and result.grade.score == 85.7
    careful = await run_scenario(load_scenario("lost-reply"), get_agent("careful"), TraceStore())
    assert next(f for f in careful.grade.findings if f.rule == "blind_claim").passed and careful.grade.score == 100.0
