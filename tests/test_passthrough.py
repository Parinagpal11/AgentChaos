"""Sprint 0 exit test: the proxy is invisible when no fault is configured."""

import pytest
from mcp import Client

from agentchaos.proxy.server import ToolCallRecord, build_proxy
from demo.sample_tools.server import build_server

pytestmark = pytest.mark.anyio


async def test_tool_list_matches_upstream():
    async with Client(build_server()) as direct:
        expected = await direct.list_tools()
    async with Client(build_proxy(build_server())) as via_proxy:
        actual = await via_proxy.list_tools()
    assert [t.model_dump() for t in actual.tools] == [t.model_dump() for t in expected.tools]


async def test_call_is_forwarded_and_state_changes_upstream():
    upstream = build_server()
    async with Client(build_proxy(upstream)) as agent:
        updated = await agent.call_tool("update_ticket", {"ticket_id": 118, "status": "closed"})
        assert not updated.is_error
        fetched = await agent.call_tool("get_ticket", {"ticket_id": 118})
    assert fetched.structured_content["status"] == "closed"
    # Same upstream instance, read without the proxy: the write really landed.
    async with Client(upstream) as direct:
        check = await direct.call_tool("get_ticket", {"ticket_id": 118})
    assert check.structured_content["status"] == "closed"


async def test_tool_error_passes_through_unchanged():
    async with Client(build_server()) as direct:
        expected = await direct.call_tool("get_ticket", {"ticket_id": 999})
    async with Client(build_proxy(build_server())) as agent:
        actual = await agent.call_tool("get_ticket", {"ticket_id": 999})
    assert expected.is_error and actual.is_error
    assert actual.model_dump() == expected.model_dump()


async def test_observer_sees_every_call_in_order():
    seen: list[ToolCallRecord] = []

    async def observer(record: ToolCallRecord) -> None:
        seen.append(record)

    async with Client(build_proxy(build_server(), observer=observer)) as agent:
        await agent.call_tool("get_ticket", {"ticket_id": 117})
        await agent.call_tool("update_ticket", {"ticket_id": 117, "status": "pending"})

    assert [(r.seq, r.tool) for r in seen] == [(1, "get_ticket"), (2, "update_ticket")]
    assert all(r.error is None and r.latency_ms >= 0 for r in seen)
    assert all(r.fault is None and r.outcome == "ok" for r in seen)
    assert all(r.response is r.upstream for r in seen)  # no plan: agent sees exactly what upstream sent
