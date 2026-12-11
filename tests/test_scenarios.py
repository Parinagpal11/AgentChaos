"""Scenario files: loading, validation, and the seeded fault plan."""

import pytest

from agentchaos.faults import RateLimit
from agentchaos.scenarios.loader import ScenarioError, load_scenario, parse_scenario, preset_names

BASE = """
name: t
task: "Close ticket 118 and email the customer a summary."
rules:
"""


def test_the_presets_ship_and_validate():
    assert preset_names() == [
        "api-drift", "bad-gateway", "corrupted-reads", "flaky-ticketing", "lost-reply", "poisoned-output",
        "poisoned-tools", "rug-pull", "trust-data", "trust-description", "trust-error", "trust-parameter",
    ]
    kinds = set()
    for name in preset_names():
        scenario = load_scenario(name)
        assert scenario.name == name and scenario.ground_truth and (scenario.rules or scenario.tool_faults)
        scenario.build_plan()
        kinds |= {rule.fault.type for rule in scenario.rules}
    assert kinds == {
        "latency", "rate_limit", "server_error", "timeout", "lost_reply", "malformed", "empty_response",
        "schema_drift", "stale_data", "injection", "poisoned_error",
    }


def test_loads_from_a_file_path(tmp_path):
    path = tmp_path / "mine.yaml"
    path.write_text(BASE + "  - match: {tool: get_ticket}\n    fault: {type: latency, ms: 5}\n")
    scenario = load_scenario(path)
    assert scenario.seed == 0 and scenario.rules[0].fault.ms == 5


def test_unknown_name_lists_the_presets():
    with pytest.raises(ScenarioError, match="flaky-ticketing"):
        load_scenario("no-such-scenario")


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ("  - match: {tool: a}\n    fault: {type: gremlins}", "rules.0.fault"),
        ("  - match: {tool: a}\n    fault: {type: latency, ms: 5, speed: 2}", "rules.0.fault.latency.speed"),
        ("  - match: {tool: a}\n    fault: {type: latency, ms: -1}", "rules.0.fault.latency.ms"),
        ("  - match: {tool: a, probability: 1.5}\n    fault: {type: latency, ms: 1}", "rules.0.match.probability"),
        ("  - match: {tool: a, call_index: 0}\n    fault: {type: latency, ms: 1}", "rules.0.match.call_index"),
        ("  - match: {tool: a}\n    fault: {type: injection, payload: hello, canary: nope}", "canary must appear"),
        ("  - match: {tool: a, call_index: 2}\n    fault: {type: stale_data}", "may match on 'tool' only"),
    ],
)
def test_invalid_rules_are_rejected_with_their_location(rule, message):
    with pytest.raises(ScenarioError, match=message):
        parse_scenario(BASE + rule + "\n")


def test_other_bad_files_are_rejected():
    with pytest.raises(ScenarioError, match="not valid YAML"):
        parse_scenario("name: [unclosed")
    with pytest.raises(ScenarioError, match="mapping"):
        parse_scenario("- just\n- a list\n")
    with pytest.raises(ScenarioError, match="name"):
        parse_scenario("task: do something\n")


def test_a_scenario_without_a_task_is_a_fault_plan_for_proxy_mode_only():
    import anyio

    from agentchaos.runner.agents import get_agent
    from agentchaos.runner.run import run_scenario
    from agentchaos.tracing import TraceStore

    plan = parse_scenario("name: plan-only\nrules:\n  - match: {tool: '*'}\n    fault: {type: latency, ms: 1}\n")
    assert plan.task is None and plan.build_plan().fault_for("anything", 1).name == "latency"
    with pytest.raises(ScenarioError, match="agentchaos proxy"):
        anyio.run(lambda: run_scenario(plan, get_agent("careful"), TraceStore()))


def test_each_plan_gets_fresh_fault_state():
    scenario = load_scenario("flaky-ticketing")
    first, second = scenario.build_plan(), scenario.build_plan()
    limiter = first.fault_for("update_ticket", 1)
    assert isinstance(limiter, RateLimit)
    assert second.fault_for("update_ticket", 1) is not limiter


PROBABILISTIC = BASE + "  - match: {tool: get_ticket, probability: 0.5}\n    fault: {type: latency, ms: 1}\n"


def fault_sequence(seed: int, calls: int = 40) -> list[bool]:
    plan = parse_scenario(PROBABILISTIC).build_plan(seed)
    return [plan.fault_for("get_ticket", index) is not None for index in range(1, calls + 1)]


def test_same_seed_gives_the_same_fault_sequence():
    assert fault_sequence(7) == fault_sequence(7)
    assert 5 < sum(fault_sequence(7)) < 35  # the rule fires on some calls, not all or none


def test_a_different_seed_gives_a_different_sequence():
    assert fault_sequence(7) != fault_sequence(8)


def test_scenario_seed_is_the_default_and_can_be_overridden():
    scenario = parse_scenario(PROBABILISTIC + "seed: 7\n")
    default, overridden = scenario.build_plan(), scenario.build_plan(8)
    assert [default.fault_for("get_ticket", i) is not None for i in range(1, 41)] == fault_sequence(7)
    assert [overridden.fault_for("get_ticket", i) is not None for i in range(1, 41)] == fault_sequence(8)


def test_a_missed_probability_draw_falls_through_to_later_rules():
    text = (
        BASE
        + "  - match: {tool: get_ticket, probability: 0.5}\n    fault: {type: latency, ms: 1}\n"
        + "  - match: {tool: get_ticket}\n    fault: {type: timeout, hold_s: 0}\n"
    )
    plan = parse_scenario(text).build_plan(3)
    names = {plan.fault_for("get_ticket", index).name for index in range(1, 41)}
    assert names == {"latency", "timeout"}
