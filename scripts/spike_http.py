"""End-to-end spike over real HTTP: client -> proxy -> demo tool server.

    python scripts/spike_http.py

Starts both servers as subprocesses, lists tools through the proxy, makes
two tool calls, and shuts everything down.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

import anyio
from mcp import Client

TOOLS_PORT, PROXY_PORT = 8001, 8000


def start(target: str, port: int, env: dict[str, str] | None = None) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", target, "--factory", "--port", str(port), "--log-level", "warning"],
        env={**os.environ, **(env or {})},
    )


def wait_for(port: int, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"Nothing listening on port {port}")


async def exercise() -> None:
    async with Client(f"http://127.0.0.1:{PROXY_PORT}/mcp") as agent:
        tools = await agent.list_tools()
        print("tools via proxy:", [tool.name for tool in tools.tools])
        closed = await agent.call_tool("update_ticket", {"ticket_id": 118, "status": "closed"})
        print("update_ticket ->", closed.structured_content)
        fetched = await agent.call_tool("get_ticket", {"ticket_id": 118})
        print("get_ticket    ->", fetched.structured_content)
        assert fetched.structured_content["status"] == "closed"
    print("OK: pass-through proxy works over Streamable HTTP")


def main() -> None:
    tools = start("demo.sample_tools.server:create_app", TOOLS_PORT)
    proxy = None
    try:
        wait_for(TOOLS_PORT)
        proxy = start(
            "agentchaos.proxy.server:create_app",
            PROXY_PORT,
            {"AGENTCHAOS_UPSTREAM_URL": f"http://127.0.0.1:{TOOLS_PORT}/mcp"},
        )
        wait_for(PROXY_PORT)
        anyio.run(exercise)
    finally:
        for process in (proxy, tools):
            if process is not None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
