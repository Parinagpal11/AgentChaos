"""Agent adapters the runner can launch.

An adapter has a `name`, a `description` and `async run(task, tools) -> str`,
where `tools` is anything `mcp.Client` accepts (the proxy's URL, or the proxy
in-process) and the return value is the agent's final answer.

The three scripted demo agents are always available. Two model-backed
agents (plain and careful prompt) appear for each configured model: `AGENTCHAOS_AGENT_*`, and
`AGENTCHAOS_AGENT_2_*` to `_6_*` for more.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

from agentchaos.proxy.server import Upstream
from agentchaos.runner.llm_agent import LLMAgent, LLMConfig, ReplyCache
from demo.agent import CarefulAgent, FragileAgent, RetryingAgent


class Agent(Protocol):
    name: str
    description: str

    async def run(self, task: str, tools: Upstream) -> str: ...


@dataclass(frozen=True)
class AgentEntry:
    name: str
    description: str
    build: Callable[..., Agent]  # build(cache=None, trial=0, temperature=0.0, transport=None)
    uses_model: bool = False
    model: str | None = None  # model-backed agents only
    prompt: str | None = None  # "plain" or "careful" for model-backed agents


# Kept for callers that only need the scripted agents.
AGENTS: dict[str, type] = {"fragile": FragileAgent, "retrying": RetryingAgent, "careful": CarefulAgent}


def agent_catalog() -> dict[str, AgentEntry]:
    """Every agent that can run right now, by id."""
    catalog = {
        key: AgentEntry(cls.name, cls.description, lambda cls=cls, **_: cls())
        for key, cls in AGENTS.items()
    }
    for slot, config in LLMConfig.all_from_env():
        for suffix, hardened in (("", False), ("-hardened", True)):

            def build(
                *,
                cache: ReplyCache | None = None,
                trial: int = 0,
                temperature: float = 0.0,
                transport: httpx.AsyncBaseTransport | None = None,
                hardened: bool = hardened,
                config: LLMConfig = config,
            ) -> Agent:
                return LLMAgent(
                    config, hardened=hardened, cache=cache, trial=trial, temperature=temperature, transport=transport
                )

            sample = build()
            catalog[f"llm{slot}{suffix}"] = AgentEntry(
                sample.name, sample.description, build, uses_model=True,
                model=config.model, prompt="careful" if hardened else "plain",
            )
    return catalog


def get_agent(
    name: str,
    *,
    cache: ReplyCache | None = None,
    trial: int = 0,
    temperature: float = 0.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Agent:
    catalog = agent_catalog()
    if name not in catalog:
        hint = "" if "llm" in catalog else " Set AGENTCHAOS_AGENT_API_KEY to add the model-backed agents."
        raise KeyError(f"Unknown agent {name!r}. Available: {', '.join(sorted(catalog))}.{hint}")
    return catalog[name].build(cache=cache, trial=trial, temperature=temperature, transport=transport)
