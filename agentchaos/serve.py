"""Serve an ASGI app over real HTTP inside the current event loop.

Used by scripts and tests to run the tool server and proxy in one process,
so they can share Python objects (trace store, tool state) while the agent
still talks to them over Streamable HTTP.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
import uvicorn


class Served:
    def __init__(self, server: uvicorn.Server, url: str) -> None:
        self._server = server
        self._stopped = anyio.Event()
        self.url = url

    @property
    def mcp_url(self) -> str:
        return f"{self.url}/mcp"

    async def stop(self) -> None:
        """Stop serving now, before the `serve` block exits."""
        self._server.should_exit = True
        await self._stopped.wait()


@asynccontextmanager
async def serve(app: Any, port: int = 0, host: str = "127.0.0.1") -> AsyncIterator[Served]:
    """Run `app` until the block exits (port 0 picks a free port)."""
    config = uvicorn.Config(
        app, host=host, port=port, log_level="warning", lifespan="on", timeout_graceful_shutdown=1
    )
    server = uvicorn.Server(config)
    served: Served | None = None

    async def run() -> None:
        try:
            await server.serve()
        finally:
            if served is not None:
                served._stopped.set()

    async with anyio.create_task_group() as tg:
        tg.start_soon(run)
        with anyio.fail_after(10):
            while not server.started:
                await anyio.sleep(0.02)
        bound = server.servers[0].sockets[0].getsockname()[1]
        served = Served(server, f"http://{host}:{bound}")
        try:
            yield served
        finally:
            server.should_exit = True
