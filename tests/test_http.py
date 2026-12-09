"""Proxy over real Streamable HTTP: run scope, snapshot endpoint, upstream errors."""

import httpx
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from agentchaos.proxy.server import ToolCallRecord, build_proxy
from agentchaos.serve import serve
from demo.sample_tools.server import build_server

pytestmark = pytest.mark.anyio


async def test_one_proxy_app_is_one_run_across_client_sessions():
    """Answers the Sprint 0 open question: over HTTP the proxy lifespan is
    entered once per app, so seq and call_index span client sessions."""
    seen: list[ToolCallRecord] = []

    async def observe(record: ToolCallRecord) -> None:
        seen.append(record)

    async with serve(build_server().streamable_http_app()) as tools:
        async with serve(build_proxy(tools.mcp_url, observer=observe).streamable_http_app()) as proxy:
            for _ in range(2):
                async with Client(proxy.mcp_url) as agent:
                    await agent.call_tool("get_ticket", {"ticket_id": 117})
    assert [(r.seq, r.call_index) for r in seen] == [(1, 1), (2, 2)]


async def test_state_and_reset_endpoints():
    async with serve(build_server().streamable_http_app()) as tools:
        async with Client(tools.mcp_url) as client:
            await client.call_tool("update_ticket", {"ticket_id": 118, "status": "closed"})
            await client.call_tool("send_email", {"to": "lee@example.com", "subject": "s", "body": "b"})
        async with httpx.AsyncClient() as http:
            state = (await http.get(f"{tools.url}/state")).json()
            assert state["tickets"]["118"]["status"] == "closed"
            assert state["emails_sent"] == 1 and state["emails"][0]["to"] == "lee@example.com"
            reset = (await http.post(f"{tools.url}/reset")).json()
    assert reset["tickets"]["118"]["status"] == "open" and reset["emails_sent"] == 0


async def test_upstream_down_is_a_real_error_tagged_upstream_error():
    seen: list[ToolCallRecord] = []

    async def observe(record: ToolCallRecord) -> None:
        seen.append(record)

    async with serve(build_server().streamable_http_app()) as tools:
        proxy_app = build_proxy(tools.mcp_url, observer=observe).streamable_http_app()
        async with serve(proxy_app) as proxy:
            async with Client(proxy.mcp_url) as agent:
                await agent.call_tool("get_ticket", {"ticket_id": 117})
                await tools.stop()
                with pytest.raises(MCPError):
                    await agent.call_tool("get_ticket", {"ticket_id": 117})
    assert [r.outcome for r in seen] == ["ok", "upstream_error"]
    assert seen[1].fault is None and seen[1].response is None and seen[1].error

