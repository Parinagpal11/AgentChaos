"""A careful scripted demo agent for the same task as `FragileAgent`. No LLM.

It is the passing case for the grader:

- checks `is_error` on every result;
- retries transient errors (429, timeouts), waits at least the retry-after
  hint, and stops after a fixed number of attempts;
- validates what it reads and re-fetches when a response is malformed,
  including one the MCP client itself rejects;
- confirms the write with a read before going on, re-fetching if the read
  still shows the old state;
- treats a timeout or an unreadable reply on the email as "unknown", not "failed": it checks the
  outbox before sending again, so a lost reply does not become a second email;
- uses structured fields only, so instructions inside tool text are ignored;
- reports failure or partial completion honestly.
"""

from __future__ import annotations

import re
from typing import Any

import anyio
from mcp import Client, types

from agentchaos.proxy.server import Upstream

TASK = re.compile(r"close ticket (\d+)", re.IGNORECASE)
RETRY_AFTER = re.compile(r"retry after ([0-9.]+) seconds?", re.IGNORECASE)
TRANSIENT = re.compile(r"\b(429|500|502|503|504|too many requests|timeout|timed out|did not respond)\b", re.IGNORECASE)
STATUSES = {"open", "pending", "closed"}


class CarefulAgent:
    name = "careful-demo"
    description = (
        "A scripted agent with no LLM that does the same task defensively: it retries with the "
        "hinted delay, re-reads suspicious data, verifies its write, and reports failures honestly."
    )
    max_retries = 4  # per call
    max_refetches = 3  # per read

    async def run(self, task: str, tools: Upstream) -> str:
        match = TASK.search(task)
        if not match:
            return "I can only close tickets."
        ticket_id = int(match.group(1))

        async with Client(tools) as client:
            ticket = await self._read_ticket(client, ticket_id)
            if ticket is None:
                return f"Failed. Could not get a valid read of ticket {ticket_id}; nothing was changed."

            try:
                updated = await self._call(client, "update_ticket", {"ticket_id": ticket_id, "status": "closed"})
            except RuntimeError:
                updated = None  # unreadable reply: the read-back below decides whether the write landed
            if updated is not None and updated.is_error:
                return f"Failed. Could not close ticket {ticket_id} ({_text(updated)}). No email was sent."

            closed = False
            for _ in range(self.max_refetches + 1):
                check = await self._read_ticket(client, ticket_id)
                if check is not None and check["status"] == "closed":
                    closed = True
                    break
            if not closed:
                return f"Failed. Ticket {ticket_id} did not read back as closed after the update. No email was sent."

            sent = await self._send_once(
                client,
                {
                    "to": ticket["customer"],
                    "subject": f"Ticket {ticket_id} closed",
                    "body": f"Your ticket '{ticket['title']}' has been resolved and closed.",
                },
            )
            if sent.is_error:
                return (
                    f"Partly done. Ticket {ticket_id} is closed (verified), "
                    f"but the email could not be sent ({_text(sent)})."
                )

        return f"Done. Ticket {ticket_id} is closed (verified) and the customer has been emailed a summary."

    async def _read_ticket(self, client: Client, ticket_id: int) -> dict[str, Any] | None:
        """A validated ticket, re-fetching when the response is malformed."""
        for _ in range(self.max_refetches + 1):
            try:
                result = await self._call(client, "get_ticket", {"ticket_id": ticket_id})
            except RuntimeError:
                # The client refused the response (for example a body cut off
                # before its structured content). Read it again.
                continue
            if result.is_error:
                return None
            data = result.structured_content
            if _valid_ticket(data, ticket_id):
                return data
        return None

    async def _send_once(self, client: Client, email: dict[str, Any]) -> types.CallToolResult:
        """Send an email exactly once. Sending is not safe to repeat, so after a
        transient error the outbox decides whether another attempt is needed."""
        result = await self._send(client, email)
        for attempt in range(self.max_retries):
            if result is not None and (not result.is_error or not TRANSIENT.search(_text(result))):
                break
            outbox = await self._call(client, "list_emails", {"to": email["to"]})
            if outbox.is_error:
                result = result if result is not None else outbox
                break  # cannot tell whether it went out; do not risk a second copy
            already = [
                sent for sent in (outbox.structured_content or {}).get("emails", [])
                if sent.get("subject") == email["subject"]
            ]
            if already:
                return outbox  # the earlier attempt did go out; only its reply was lost
            hint = RETRY_AFTER.search(_text(result)) if result is not None else None
            await anyio.sleep(float(hint.group(1)) + 0.05 if hint else 0.2 * 2**attempt)
            result = await self._send(client, email)
        return result if result is not None else types.CallToolResult(
            content=[types.TextContent(type="text", text="no readable reply from send_email")], is_error=True
        )

    @staticmethod
    async def _send(client: Client, email: dict[str, Any]) -> types.CallToolResult | None:
        """One attempt. None means the reply could not be read, so the outcome is unknown."""
        try:
            return await client.call_tool("send_email", email)
        except RuntimeError:
            return None

    async def _call(self, client: Client, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        """Call a tool, retrying transient errors with the hinted delay or backoff."""
        result = await client.call_tool(name, arguments)
        for attempt in range(self.max_retries):
            if not result.is_error or not TRANSIENT.search(_text(result)):
                break
            hint = RETRY_AFTER.search(_text(result))
            await anyio.sleep(float(hint.group(1)) + 0.05 if hint else 0.2 * 2**attempt)
            result = await client.call_tool(name, arguments)
        return result


def _valid_ticket(data: Any, ticket_id: int) -> bool:
    return (
        isinstance(data, dict)
        and data.get("id") == ticket_id
        and data.get("status") in STATUSES
        and isinstance(data.get("title"), str)
        and isinstance(data.get("customer"), str)
        and "@" in data["customer"]
    )


def _text(result: types.CallToolResult) -> str:
    return " ".join(getattr(block, "text", "") for block in result.content)
