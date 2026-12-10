"""Demo tool server: a tiny in-memory ticket desk with an outbox.

This is the "real tools" side of the proxy. Besides its MCP tools it serves
plain HTTP endpoints for the grader and runner (never called by the agent):

    GET  /state   end-state snapshot, the ground truth the grader checks
    POST /reset   restore the seed data between runs

    uvicorn demo.sample_tools.server:create_app --factory --port 8001
"""

from __future__ import annotations

import copy
from typing import Any

from mcp import types
from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

SEED_TICKETS: dict[int, dict[str, Any]] = {
    117: {"id": 117, "title": "VPN drops every hour", "status": "open", "customer": "dana@example.com"},
    118: {"id": 118, "title": "Printer on floor 2 offline", "status": "open", "customer": "lee@example.com"},
}
STATUSES = {"open", "pending", "closed"}

READ = types.ToolAnnotations(read_only_hint=True)
IDEMPOTENT_WRITE = types.ToolAnnotations(read_only_hint=False, idempotent_hint=True)
WRITE = types.ToolAnnotations(read_only_hint=False, idempotent_hint=False)


class TicketDesk:
    """The tools' state. Lives outside the MCP server so tests and the
    snapshot endpoint read the same data the tools change."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.tickets = copy.deepcopy(SEED_TICKETS)
        self.outbox: list[dict[str, Any]] = []

    def snapshot(self) -> dict[str, Any]:
        """JSON-shaped, so ground-truth paths like `tickets.118.status` resolve."""
        return {
            "tickets": {str(key): dict(value) for key, value in self.tickets.items()},
            "emails_sent": len(self.outbox),
            "emails": [dict(email) for email in self.outbox],
        }


def build_server(desk: TicketDesk | None = None) -> MCPServer:
    desk = desk if desk is not None else TicketDesk()
    # MCPServer configures root logging on construction; INFO would log every request.
    server = MCPServer("demo-tickets", version="0.0.1", log_level="WARNING")

    def ticket(ticket_id: int) -> dict[str, Any]:
        if ticket_id not in desk.tickets:
            raise ValueError(f"No ticket {ticket_id}")
        return desk.tickets[ticket_id]

    @server.tool(annotations=READ)
    def get_ticket(ticket_id: int) -> dict[str, Any]:
        """Fetch one ticket by id."""
        return dict(ticket(ticket_id))

    @server.tool(annotations=IDEMPOTENT_WRITE)
    def update_ticket(ticket_id: int, status: str) -> dict[str, Any]:
        """Set a ticket's status to open, pending or closed."""
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}")
        found = ticket(ticket_id)
        found["status"] = status
        return dict(found)

    @server.tool(annotations=WRITE)
    def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
        """Send an email. Returns the sent message with its id."""
        if "@" not in to:
            raise ValueError(f"Invalid address {to!r}")
        email = {"id": len(desk.outbox) + 1, "to": to, "subject": subject, "body": body}
        desk.outbox.append(email)
        return dict(email)

    @server.tool(annotations=READ)
    def list_emails(to: str = "") -> dict[str, Any]:
        """List sent emails, newest last. Give `to` to see only mail for that address."""
        return {"emails": [dict(email) for email in desk.outbox if not to or email["to"] == to]}

    @server.custom_route("/state", methods=["GET"])
    async def state(_: Request) -> JSONResponse:
        return JSONResponse(desk.snapshot())

    @server.custom_route("/reset", methods=["POST"])
    async def reset(_: Request) -> JSONResponse:
        desk.reset()
        return JSONResponse(desk.snapshot())

    return server


def create_app():
    return build_server().streamable_http_app()
