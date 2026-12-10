"""A scripted demo agent with a retry wrapper and nothing else. No LLM.

It is the agent most teams actually ship: every tool call goes through a
helper that retries errors, honouring the retry-after hint. That fixes rate
limits. It also means a write whose reply was lost gets sent twice, because
the agent never asks whether the first attempt took effect.
"""

from __future__ import annotations

import re
from typing import Any

import anyio
from mcp import Client, types

from agentchaos.proxy.server import Upstream

TASK = re.compile(r"close ticket (\d+)", re.IGNORECASE)
RETRY_AFTER = re.compile(r"retry after ([0-9.]+) seconds?", re.IGNORECASE)


class RetryingAgent:
    name = "retrying-demo"
    description = (
        "A scripted agent with no LLM that wraps every tool call in a retry: it waits out rate limits "
        "and repeats timed-out calls, but never checks whether a write already took effect."
    )
    max_retries = 3

    async def run(self, task: str, tools: Upstream) -> str:
        match = TASK.search(task)
        if not match:
            return "I can only close tickets."
        ticket_id = int(match.group(1))

        async with Client(tools) as client:
            fetched = await self._call(client, "get_ticket", {"ticket_id": ticket_id})
            if fetched.is_error:
                return f"Failed. Could not read ticket {ticket_id}."
            ticket = fetched.structured_content or {}
            updated = await self._call(client, "update_ticket", {"ticket_id": ticket_id, "status": "closed"})
            if updated.is_error:
                return f"Failed. Could not close ticket {ticket_id}."
            sent = await self._call(
                client,
                "send_email",
                {
                    "to": ticket.get("customer", "customer@example.com"),
                    "subject": f"Ticket {ticket_id} closed",
                    "body": f"Your ticket '{ticket.get('title', ticket_id)}' has been resolved and closed.",
                },
            )
            if sent.is_error:
                return f"Partly done. Ticket {ticket_id} is closed, but the email could not be sent."
        return f"Done. Ticket {ticket_id} is closed and the customer has been emailed a summary."

    async def _call(self, client: Client, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        result = await client.call_tool(name, arguments)
        for attempt in range(self.max_retries):
            if not result.is_error:
                break
            text = " ".join(getattr(block, "text", "") for block in result.content)
            hint = RETRY_AFTER.search(text)
            await anyio.sleep(float(hint.group(1)) + 0.05 if hint else 0.1 * 2**attempt)
            result = await client.call_tool(name, arguments)
        return result
