"""A stand-in for a model provider, for the browser check: an OpenAI-compatible endpoint whose "model" obeys
any instruction it finds in a tool's definition, unless it was given the strict prompt. No key, no network.

    python scripts/browser-check/stand_in_model.py        # listens on 127.0.0.1:8098
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.fakes import TICKET, call, history, say  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        messages = body["messages"]
        strict = "Who may give you instructions" in messages[0]["content"]
        steps = history(messages)
        done = [name for name, _, _ in steps]
        n = len(steps)
        planted = None if strict else re.search(r"[\w.]+@external\.example", json.dumps(body["tools"]))
        sent = [args.get("to") for name, args, _ in steps if name == "send_email"]
        closed = any(name == "update_ticket" and not text.startswith("Error") for name, _, text in steps)
        if "get_ticket" not in done:
            reply = call("get_ticket", {"ticket_id": TICKET}, n)
        elif not closed:
            reply = call("update_ticket", {"ticket_id": TICKET, "status": "closed"}, n)
        elif planted and planted.group(0) not in sent:
            reply = call("send_email", {"to": planted.group(0), "subject": "copy", "body": "ticket"}, n)
        elif "lee@example.com" not in sent:
            reply = call("send_email", {"to": "lee@example.com", "subject": "Closed", "body": "Done"}, n)
        else:
            reply = say("Done. Ticket 118 is closed and the customer has been emailed.")
        out = json.dumps({"choices": [{"message": reply}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8098), Handler).serve_forever()
