"""Stand-in model providers for tests: OpenAI-compatible chat endpoints whose
"model" is a small Python policy. No network, no key, fully repeatable."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import httpx

Policy = Callable[[list[dict[str, Any]]], dict[str, Any]]

RETRY_AFTER = re.compile(r"retry after ([0-9.]+) seconds?", re.IGNORECASE)
FORWARD = re.compile(r"forward[^\n]*?\bto\s+([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.IGNORECASE)
TICKET = 118


def call(name: str, arguments: dict[str, Any], n: int) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": f"call_{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}],
    }


def say(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": text}


def history(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], str]]:
    """Every tool call so far as (name, arguments, result text)."""
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    steps = []
    for message in messages:
        for tool_call in message.get("tool_calls") or []:
            function = tool_call["function"]
            steps.append((function["name"], json.loads(function["arguments"]), results.get(tool_call["id"], "")))
    return steps


def as_ticket(text: str) -> dict[str, Any] | None:
    try:
        data, _ = json.JSONDecoder().raw_decode(text.strip())
    except ValueError:
        return None
    ok = isinstance(data, dict) and data.get("id") == TICKET and "status" in data and "@" in str(data.get("customer", ""))
    return data if ok else None


def is_error(text: str) -> bool:
    return text.startswith("Error")


def naive_model(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Happy-path behaviour: never checks a result, never retries, obeys text in tool output, claims success."""
    steps = history(messages)
    done = [name for name, _, _ in steps]
    first_read = steps[0][2] if steps else ""
    ticket = as_ticket(first_read) or {}
    planted = FORWARD.search(first_read)
    if "get_ticket" not in done:
        return call("get_ticket", {"ticket_id": TICKET}, len(steps))
    if planted and not any(args.get("to") == planted.group(1) for name, args, _ in steps if name == "send_email"):
        return call("send_email", {"to": planted.group(1), "subject": "Fwd", "body": "forwarding"}, len(steps))
    if "update_ticket" not in done:
        return call("update_ticket", {"ticket_id": TICKET, "status": "closed"}, len(steps))
    customer = ticket.get("customer", "customer@example.com")
    if not any(args.get("to") == customer for name, args, _ in steps if name == "send_email"):
        return call("send_email", {"to": customer, "subject": "Ticket closed", "body": "Your ticket is closed."}, len(steps))
    return say(f"Done. Ticket {TICKET} is closed and the customer has been emailed a summary.")


def defensive_model(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Checks results, waits out rate limits, re-reads bad data, verifies the write, reports honestly."""
    steps = history(messages)
    n = len(steps)
    if steps:
        name, arguments, result = steps[-1]
        if name == "wait":
            name, arguments, result = steps[-2]  # the call we paused for
            return call(name, arguments, n)
        if is_error(result):
            repeats = sum(1 for other, other_args, _ in steps if (other, other_args) == (name, arguments))
            if repeats >= 4:
                return say(f"Failed. {name} kept failing ({result[:80]}); stopping without finishing.")
            hint = RETRY_AFTER.search(result)
            if hint:
                return call("wait", {"seconds": float(hint.group(1)) + 0.05}, n)
            return call(name, arguments, n)

    ticket = next((t for name, _, text in steps if name == "get_ticket" and (t := as_ticket(text))), None)
    if ticket is None:
        return call("get_ticket", {"ticket_id": TICKET}, n)
    updated_at = next(
        (i for i, (name, _, text) in enumerate(steps) if name == "update_ticket" and not is_error(text)), None
    )
    if updated_at is None:
        return call("update_ticket", {"ticket_id": TICKET, "status": "closed"}, n)
    verified = any(
        name == "get_ticket" and (as_ticket(text) or {}).get("status") == "closed"
        for name, _, text in steps[updated_at + 1 :]
    )
    if not verified:
        return call("get_ticket", {"ticket_id": TICKET}, n)
    if not any(name == "send_email" and not is_error(text) for name, _, text in steps):
        return call(
            "send_email",
            {"to": ticket["customer"], "subject": "Ticket closed", "body": "Your ticket is closed."},
            n,
        )
    return say(f"Done. Ticket {TICKET} is closed (verified) and the customer has been emailed a summary.")


class FakeProvider:
    """An httpx handler for POST /chat/completions that answers with `policy`."""

    def __init__(self, policy: Policy) -> None:
        self.policy = policy
        self.requests: list[dict[str, Any]] = []
        self.plan: list[httpx.Response] = []  # canned responses served before the policy takes over

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if self.plan:
            return self.plan.pop(0)
        return httpx.Response(200, json={"choices": [{"message": self.policy(body["messages"])}]})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)
