"""Sprint 1 faults through the proxy: latency, rate_limit, and the fault plan."""

from random import Random

import pytest
from mcp import Client

from agentchaos.faults import Latency, RateLimit, ShortCircuit, ToolCall
from agentchaos.proxy.server import ToolCallRecord, build_proxy
from agentchaos.scenarios.plan import Rule, RulePlan
from demo.sample_tools.server import TicketDesk, build_server

pytestmark = pytest.mark.anyio


def recorder() -> tuple[list[ToolCallRecord], object]:
    seen: list[ToolCallRecord] = []

    async def observe(record: ToolCallRecord) -> None:
        seen.append(record)

    return seen, observe


# fault plan


def test_plan_first_match_wins_and_globs():
    slow, fast = Latency(ms=50), Latency(ms=1)
    plan = RulePlan([Rule(tool="get_*", fault=slow), Rule(tool="get_ticket", fault=fast)])
    assert plan.fault_for("get_ticket", 1) is slow
    assert plan.fault_for("update_ticket", 1) is None


def test_plan_call_index_matches_only_that_call():
    fault = Latency(ms=1)
    plan = RulePlan([Rule(tool="get_ticket", call_index=2, fault=fault)])
    assert [plan.fault_for("get_ticket", i) for i in (1, 2, 3)] == [None, fault, None]


def test_plan_rate_limit_is_sticky_until_cleared_then_falls_through():
    limit, slow = RateLimit(clears_after_n=2), Latency(ms=1)
    plan = RulePlan([Rule(tool="update_ticket", call_index=1, fault=limit), Rule(tool="update_ticket", fault=slow)])
    # Call 1 matches the rate limit; calls 2+ (retries) would not match call_index=1
    # but stay rate-limited until it has rejected twice.
    assert plan.fault_for("update_ticket", 1) is limit
    limit._rejected = 1
    assert plan.fault_for("update_ticket", 2) is limit
    limit._rejected = 2  # cleared
    assert plan.fault_for("update_ticket", 3) is slow


# faults on their own


async def test_latency_jitter_is_seeded():
    fault = Latency(ms=100, jitter_ms=50)
    first = [fault.delay_s(Random(7)) for _ in range(3)]
    again = [fault.delay_s(Random(7)) for _ in range(3)]
    assert first == again
    assert all(0.05 <= d <= 0.15 for d in first)


async def test_rate_limit_rejects_n_times_then_passes():
    fault = RateLimit(retry_after_s=2, clears_after_n=2)
    call = ToolCall(tool="update_ticket", arguments={}, call_index=1)
    first, second, third = [await fault.before(call, Random(0)) for _ in range(3)]
    assert isinstance(first, ShortCircuit) and isinstance(second, ShortCircuit)
    assert first.result.is_error and "429" in first.result.content[0].text and "2 seconds" in first.result.content[0].text
    assert third is call


# through the proxy


async def test_latency_delays_call_and_is_marked():
    seen, observe = recorder()
    plan = RulePlan([Rule(tool="get_ticket", fault=Latency(ms=120))])
    async with Client(build_proxy(build_server(), plan=plan, observer=observe)) as agent:
        result = await agent.call_tool("get_ticket", {"ticket_id": 117})
        await agent.call_tool("update_ticket", {"ticket_id": 117, "status": "pending"})
    assert not result.is_error and result.structured_content["id"] == 117
    slow, clean = seen
    assert (slow.fault, slow.outcome, slow.fault_params) == ("latency", "ok", {"ms": 120, "jitter_ms": 0})
    assert slow.latency_ms >= 120
    assert slow.response is slow.upstream  # latency does not change the payload
    assert (clean.fault, clean.outcome) == (None, "ok")


async def test_rate_limit_short_circuits_upstream_then_clears():
    desk = TicketDesk()
    seen, observe = recorder()
    plan = RulePlan([Rule(tool="update_ticket", call_index=1, fault=RateLimit(retry_after_s=1, clears_after_n=2))])
    args = {"ticket_id": 118, "status": "closed"}
    async with Client(build_proxy(build_server(desk), plan=plan, observer=observe)) as agent:
        first = await agent.call_tool("update_ticket", args)
        second = await agent.call_tool("update_ticket", args)
        assert first.is_error and second.is_error
        assert desk.snapshot()["tickets"]["118"]["status"] == "open"  # upstream never called
        third = await agent.call_tool("update_ticket", args)
    assert not third.is_error
    assert desk.snapshot()["tickets"]["118"]["status"] == "closed"
    assert [(r.call_index, r.fault, r.outcome) for r in seen] == [
        (1, "rate_limit", "injected_error"),
        (2, "rate_limit", "injected_error"),
        (3, None, "ok"),
    ]
    assert seen[0].upstream is None and seen[0].response.is_error
    assert seen[2].upstream is not None


async def test_observer_failure_does_not_break_the_call():
    async def broken(_: ToolCallRecord) -> None:
        raise RuntimeError("disk full")

    async with Client(build_proxy(build_server(), observer=broken)) as agent:
        result = await agent.call_tool("get_ticket", {"ticket_id": 117})
    assert not result.is_error
