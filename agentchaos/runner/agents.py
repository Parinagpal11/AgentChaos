"""Agent adapters the runner can launch.

An adapter has a `name` and `async run(task, tools) -> str`, where `tools` is
anything `mcp.Client` accepts (the proxy's URL, or the proxy in-process) and
the return value is the agent's final answer. Sprint 4 adds adapters for
real open-source agents here.
"""

from __future__ import annotations

from typing import Protocol

from agentchaos.proxy.server import Upstream
from demo.agent import CarefulAgent, FragileAgent


class Agent(Protocol):
    name: str

    async def run(self, task: str, tools: Upstream) -> str: ...


AGENTS: dict[str, type] = {"fragile": FragileAgent, "careful": CarefulAgent}


def get_agent(name: str) -> Agent:
    if name not in AGENTS:
        raise KeyError(f"Unknown agent {name!r}. Available: {', '.join(sorted(AGENTS))}")
    return AGENTS[name]()
