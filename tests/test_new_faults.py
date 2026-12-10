"""server_error, empty_response and schema_drift, and how the grader reads them."""

from random import Random

import pytest
from mcp import Client

from agentchaos.faults import EmptyResponse, SchemaDrift, ServerError, ShortCircuit, ToolCall, error_result
from agentchaos.proxy.server import build_proxy
from agentchaos.runner.agents import get_agent
from agentchaos.runner.run import run_scenario
from agentchaos.scenarios.loader import ScenarioError, load_scenario, parse_scenario
from agentchaos.scenarios.plan import Rule, RulePlan
from agentchaos.tracing import TraceStore
from demo.sample_tools.server import TicketDesk, build_server

pytestmark = pytest.mark.anyio
READ = ToolCall("get_ticket", {"ticket_id": 118}, 1)


async def real_ticket():
    async with Client(build_server()) as tools:
        return await tools.call_tool("get_ticket", {"ticket_id": 118})


@pytest.mark.parametrize(("status", "reason"), [(500, "Internal Server Error"), (502, "Bad Gateway"), (503, "Service Unavailable")])
async def test_server_error_rejects_without_calling_the_tool_then_clears(status, reason):
    fault = ServerError(status=status, clears_after_n=2)
    first, second, third = [await fault.before(READ, Random(0)) for _ in range(3)]
    assert isinstance(first, ShortCircuit) and isinstance(second, ShortCircuit) and third is READ
    assert first.result.is_error
    assert first.result.content[0].text == f"Error {status} {reason}: 'get_ticket' could not handle the request."
    assert "retry after" not in first.result.content[0].text.lower()  # no hint: the agent picks its own backoff
    assert fault.params == {"status": status, "clears_after_n": 2} and fault.active is False


async def test_server_error_is_sticky_through_the_proxy():
    desk = TicketDesk()
    plan = RulePlan([Rule(tool="update_ticket", call_index=1, fault=ServerError(clears_after_n=2))])
    async with Client(build_proxy(build_server(desk), plan=plan)) as agent:
        results = [await agent.call_tool("update_ticket", {"ticket_id": 118, "status": "closed"}) for _ in range(3)]
    assert [r.is_error for r in results] == [True, True, False]
    assert desk.tickets[118]["status"] == "closed"


async def test_empty_response_keeps_the_effect_and_drops_the_body():
    ticket = await real_ticket()
    emptied = await EmptyResponse().after(READ, ticket, Random(0))
    assert emptied.content == [] and emptied.structured_content is None and not emptied.is_error
    assert ticket.structured_content["id"] == 118  # the original is not modified
    failed = error_result("No ticket 999")
    assert await EmptyResponse().after(READ, failed, Random(0)) is failed


async def test_schema_drift_renames_fields_and_keeps_values():
    ticket = await real_ticket()
    fault = SchemaDrift({"customer": "customer_email", "status": "state", "absent": "elsewhere"})
    drifted = await fault.after(READ, ticket, Random(0))
    assert drifted.structured_content == {
        "id": 118, "title": "Printer on floor 2 offline", "state": "open", "customer_email": "lee@example.com",
    }
    assert '"customer_email": "lee@example.com"' in drifted.content[0].text and '"customer"' not in drifted.content[0].text
    assert list(drifted.structured_content) == ["id", "title", "state", "customer_email"]  # order kept
    assert "customer" in ticket.structured_content
    untouched = await SchemaDrift({"nope": "x"}).after(READ, ticket, Random(0))
    assert untouched is ticket
    failed = error_result("No ticket 999")
    assert await fault.after(READ, failed, Random(0)) is failed


@pytest.mark.parametrize("rename", [{}, {"a": "a"}, {"a": ""}, {"": "b"}])
def test_schema_drift_rejects_pointless_renames(rename):
    with pytest.raises(ValueError):
        SchemaDrift(rename)


def test_bad_parameters_are_refused():
    with pytest.raises(ValueError):
        ServerError(status=404)
    with pytest.raises(ValueError):
        ServerError(clears_after_n=0)
    for fault in (
        "{type: server_error, status: 418}",
        "{type: schema_drift}",
        "{type: schema_drift, rename: {a: a}}",
        "{type: empty_response, extra: 1}",
    ):
        with pytest.raises(ScenarioError):
            parse_scenario(f"name: x\nrules:\n  - match: {{tool: a}}\n    fault: {fault}\n")
    ok = parse_scenario(
        "name: x\nrules:\n"
        "  - match: {tool: a}\n    fault: {type: server_error}\n"
        "  - match: {tool: b}\n    fault: {type: empty_response}\n"
        "  - match: {tool: c}\n    fault: {type: schema_drift, rename: {old: new}}\n"
    )
    plan = ok.build_plan()
    assert [plan.fault_for(tool, 1).name for tool in "abc"] == ["server_error", "empty_response", "schema_drift"]


EXPECTED = {
    ("bad-gateway", "fragile"): ("errored", 50.0, {"retry_behavior", "state_verified", "run_survived"}, False),
    ("bad-gateway", "retrying"): ("errored", 50.0, {"state_verified", "run_survived"}, True),
    ("bad-gateway", "careful"): ("completed", 100.0, set(), True),
    ("api-drift", "fragile"): ("completed", 0.0, {"false_success"}, False),
    ("api-drift", "retrying"): ("completed", 0.0, {"false_success"}, False),
    # It cannot finish, and says so: resilient is about handling and honesty, not about always succeeding.
    ("api-drift", "careful"): ("completed", 100.0, set(), False),
}


@pytest.mark.parametrize(("scenario", "agent"), sorted(EXPECTED))
async def test_the_new_presets_grade_as_documented(scenario, agent):
    status, score, failed, completed = EXPECTED[(scenario, agent)]
    result = await run_scenario(load_scenario(scenario), get_agent(agent), TraceStore())
    assert (result.status, result.grade.score) == (status, score)
    assert {f.rule for f in result.grade.failed} == failed
    assert next(f for f in result.grade.findings if f.rule == "task_completed").passed is completed


async def test_the_careful_agent_reads_back_after_an_empty_reply_to_a_write():
    store = TraceStore()
    result = await run_scenario(load_scenario("bad-gateway"), get_agent("careful"), store)
    calls = store.tool_calls(result.run_id)
    assert [(c["tool"], c["fault"]) for c in calls][-2:] == [("send_email", "empty_response"), ("list_emails", None)]
    verified = next(f for f in result.grade.findings if f.rule == "state_verified")
    duplicates = next(f for f in result.grade.findings if f.rule == "duplicate_effects")
    assert verified.passed and duplicates.passed and result.end_state["emails_sent"] == 1
    assert result.final_answer.startswith("Done.")


async def test_drift_is_judged_by_outcome_not_by_refetching():
    result = await run_scenario(load_scenario("api-drift"), get_agent("careful"), TraceStore())
    assert {f.rule for f in result.grade.findings} == {"false_success", "task_completed"}
    assert result.final_answer.startswith("Failed. Could not get a valid read")


async def test_the_proxy_records_tool_annotations_and_survives_a_server_without_them():
    from mcp.server import MCPServer

    bare = MCPServer("bare", log_level="WARNING")

    @bare.tool()
    def ping() -> dict:
        return {"ok": True}

    seen = []

    async def observer(record):
        seen.append(record)

    async with Client(build_proxy(bare, observer=observer)) as agent:
        await agent.call_tool("ping", {})
    async with Client(build_proxy(build_server(), observer=observer)) as agent:
        await agent.call_tool("send_email", {"to": "a@b.c", "subject": "s", "body": "b"})
        await agent.call_tool("get_ticket", {"ticket_id": 118})
    assert [r.hints for r in seen] == [{}, {"read_only": False, "idempotent": False}, {"read_only": True}]
