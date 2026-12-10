"""`agentchaos init` and the `show latest --fail-under` gate it sets up."""

import sys

import pytest
import yaml
from mcp import Client, StdioServerParameters

from agentchaos.cli import main
from agentchaos.init import init_project
from agentchaos.scenarios.loader import load_scenario


def test_init_writes_a_plan_that_loads(tmp_path, capsys):
    assert main(["init", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "wrote    chaos/plan.yaml" in out and "agentchaos show latest --db chaos.sqlite3" in out
    assert not (tmp_path / ".github").exists()
    plan = load_scenario(str(tmp_path / "chaos" / "plan.yaml"))
    assert plan.task is None and plan.seed == 7  # a bare fault plan, for proxy mode
    assert [rule.fault.type for rule in plan.rules] == ["rate_limit", "lost_reply", "malformed", "injection"]
    built = plan.build_plan()
    assert built.fault_for("create_order", 1).name == "rate_limit" and built.fault_for("send_invoice", 1).name == "lost_reply"


def test_init_ci_writes_a_valid_workflow(tmp_path, capsys):
    assert main(["init", "--dir", str(tmp_path), "--ci"]) == 0
    assert "wrote    .github/workflows/agentchaos.yml" in capsys.readouterr().out
    text = (tmp_path / ".github" / "workflows" / "agentchaos.yml").read_text()
    workflow = yaml.safe_load(text)
    steps = workflow["jobs"]["chaos"]["steps"]
    assert steps[-1]["run"] == "agentchaos show latest --db chaos.sqlite3 --fail-under 80"
    assert steps[2]["run"].startswith('pip install "git+https://github.com/')
    assert "${{ secrets.OPENAI_API_KEY }}" in text and "{plan}" not in text and "{install}" not in text
    assert "pull_request" in workflow[True]  # YAML reads the key `on` as a boolean


def test_init_never_overwrites_without_force(tmp_path, capsys):
    plan = tmp_path / "chaos" / "plan.yaml"
    plan.parent.mkdir()
    plan.write_text("name: mine\n")
    assert main(["init", "--dir", str(tmp_path), "--ci"]) == 0
    out = capsys.readouterr().out
    assert "kept     chaos/plan.yaml (already exists; --force overwrites it)" in out
    assert plan.read_text() == "name: mine\n" and (tmp_path / ".github/workflows/agentchaos.yml").exists()
    written, skipped = init_project(tmp_path, ci=True, force=True)
    assert len(written) == 2 and skipped == [] and plan.read_text().startswith("# A fault plan")
    assert main(["init", "--dir", str(tmp_path / "missing")]) == 2


def test_show_latest_gates_on_the_score(tmp_path, capsys):
    db = str(tmp_path / "runs.sqlite3")
    assert main(["show", "latest", "--db", db]) == 2
    assert "No run database" in capsys.readouterr().err and not (tmp_path / "runs.sqlite3").exists()
    assert main(["run", "-s", "poisoned-output", "-a", "careful", "--db", db]) == 0
    assert main(["run", "-s", "poisoned-output", "-a", "fragile", "--db", db]) == 0
    capsys.readouterr()
    assert main(["show", "latest", "--db", db, "--fail-under", "80"]) == 1  # the newest run is the fragile one
    out = capsys.readouterr().out
    assert "fragile-demo" in out and "score     0 / 100" in out
    assert main(["show", "latest", "--db", db]) == 0
    run_id = out.splitlines()[1].split()[1]
    assert main(["show", run_id[:8], "--db", db, "--fail-under", "0"]) == 0


@pytest.mark.anyio
async def test_the_whole_ci_recipe_end_to_end(tmp_path, capsys):
    """init, wrap a real server with the generated plan over stdio, then gate on the session."""
    import os

    assert main(["init", "--dir", str(tmp_path)]) == 0
    plan = tmp_path / "chaos" / "plan.yaml"
    # Step 1 of the printed instructions: make the tool names match the server's.
    plan.write_text(plan.read_text().replace('"send_*"', '"send_email"').replace('"get_*", probability: 0.2', '"get_ticket", call_index: 1'))
    db = tmp_path / "chaos.sqlite3"
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "agentchaos", "proxy", "--scenario", str(plan), "--db", str(db), "--",
              sys.executable, "-m", "demo.sample_tools"],
        env={**os.environ, "PYTHONPATH": os.getcwd()},
    )
    email = {"to": "lee@example.com", "subject": "s", "body": "b"}
    async with Client(server) as agent:  # an agent that retries the "timed-out" email blindly
        await agent.call_tool("get_ticket", {"ticket_id": 118})
        first = await agent.call_tool("send_email", email)
        assert first.is_error
        await agent.call_tool("send_email", email)
    capsys.readouterr()
    assert main(["show", "latest", "--db", str(db), "--fail-under", "80"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  critical duplicate_effects" in out and "lost_reply" in out and "malformed" in out
