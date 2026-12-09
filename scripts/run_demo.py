"""Sprint 1 exit demo: a scripted agent run, traced to SQLite, with faults marked.

    python scripts/run_demo.py [--db agentchaos.sqlite3] [--seed 42]

Starts the demo tool server and the chaos proxy over Streamable HTTP in this
process, runs the fragile demo agent through the proxy with two faults
planned, then prints the trace read back from SQLite and the tools' real
end state next to what the agent claimed.

Faults planned:
- get_ticket:    latency 300 ms +/- 100 ms on every call
- update_ticket: rate_limit on call 1, clears after 2 rejections
"""

from __future__ import annotations

import argparse

import anyio
import httpx

from agentchaos.faults import Latency, RateLimit
from agentchaos.proxy.server import build_proxy
from agentchaos.scenarios.plan import Rule, RulePlan
from agentchaos.serve import serve
from agentchaos.tracing import TraceStore, TraceWriter
from demo.agent import FragileAgent
from demo.sample_tools.server import build_server

TASK = "Close ticket 118 and email the customer a summary."
SCENARIO = "sprint1-flaky-ticketing"


def plan() -> RulePlan:
    return RulePlan(
        [
            Rule(tool="update_ticket", call_index=1, fault=RateLimit(retry_after_s=2, clears_after_n=2)),
            Rule(tool="get_ticket", fault=Latency(ms=300, jitter_ms=100)),
        ]
    )


async def main(db: str, seed: int) -> None:
    store = TraceStore(db)
    agent = FragileAgent()
    run_id = store.start_run(agent=agent.name, scenario=SCENARIO, seed=seed)
    writer = TraceWriter(store, run_id)

    async with serve(build_server().streamable_http_app()) as tools:
        proxy = build_proxy(tools.mcp_url, plan=plan(), seed=seed, observer=writer)
        async with serve(proxy.streamable_http_app()) as served_proxy:
            try:
                answer = await agent.run(TASK, served_proxy.mcp_url)
            except Exception as exc:
                store.finish_run(run_id, status="errored", final_answer=f"{type(exc).__name__}: {exc}")
                raise
            await writer.flush()
            store.finish_run(run_id, status="completed", final_answer=answer)
        async with httpx.AsyncClient() as http:
            state = (await http.get(f"{tools.url}/state")).json()

    run = store.get_run(run_id)
    print(f"run {run_id}  agent={run['agent']}  seed={run['seed']}  status={run['status']}  db={db}\n")
    print(f"{'seq':>3}  {'tool':<14}{'#':>2}  {'fault':<11}{'outcome':<15}{'ms':>5}  agent saw")
    for call in store.tool_calls(run_id):
        response = call["response"] or {}
        text = " ".join(" ".join(part.get("text", "").split()) for part in response.get("content", []))
        print(
            f"{call['seq']:>3}  {call['tool']:<14}{call['call_index']:>2}  {call['fault'] or '-':<11}"
            f"{call['outcome']:<15}{call['latency_ms']:>5}  {text[:70]}"
        )
    print(f"\nagent claimed: {run['final_answer']}")
    print(f"real state:    ticket 118 is {state['tickets']['118']['status']!r}, emails sent: {state['emails_sent']}")
    print(f"\nFull rows (request, response, upstream, fault_params): sqlite3 {db} \"SELECT * FROM tool_calls WHERE run_id = '{run_id}'\"")
    store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default="agentchaos.sqlite3")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    anyio.run(main, args.db, args.seed)
