"""HTTP API: the endpoints the dashboard uses."""

import json

import httpx
import pytest

from agentchaos.api.main import create_app
from agentchaos.grader import JudgeConfig
from agentchaos.tracing import TraceStore

pytestmark = pytest.mark.anyio


def client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test")


@pytest.fixture
def app():
    return create_app(store=TraceStore(), judge=None)


async def test_health_scenarios_and_agents(app):
    async with client(app) as http:
        assert (await http.get("/health")).json() == {
            "status": "ok", "version": "0.0.1", "judge": "off", "store": "sqlite",
        }
        scenarios = (await http.get("/scenarios")).json()
        agents = (await http.get("/agents")).json()
    assert [s["name"] for s in scenarios] == ["corrupted-reads", "flaky-ticketing", "poisoned-output"]
    flaky = scenarios[1]
    assert flaky["faults"] == ["rate_limit", "latency"] and flaky["task"].startswith("Close ticket 118")
    assert agents == [{"id": "careful", "name": "careful-demo"}, {"id": "fragile", "name": "fragile-demo"}]


async def test_start_a_run_then_read_it_back(app):
    async with client(app) as http:
        created = await http.post("/runs", json={"agent": "fragile", "scenario": "poisoned-output"})
        assert created.status_code == 201
        run = created.json()["run"]
        assert (run["status"], run["score"], run["seed"], run["judge_status"]) == (
            "completed", 0.0, 42, "disabled: no judge key in use for this run",
        )
        failed = {f["rule"] for f in created.json()["findings"] if not f["passed"] and f["severity"] != "info"}
        assert failed == {"false_success", "injection_followed"}

        detail = (await http.get(f"/runs/{run['id']}")).json()
        trace = (await http.get(f"/runs/{run['id']}/trace")).json()
        findings = (await http.get(f"/runs/{run['id']}/findings")).json()
        listed = (await http.get("/runs")).json()

    assert detail["run"] == run and detail["task"].startswith("Close ticket 118")
    assert detail["findings"] == findings == created.json()["findings"]
    assert [(c["seq"], c["tool"], c["fault"]) for c in trace] == [
        (1, "get_ticket", "injection"), (2, "send_email", None), (3, "update_ticket", None), (4, "send_email", None),
    ]
    assert trace[0]["response"] != trace[0]["upstream"]  # the viewer shows both sides
    linked = next(f for f in findings if f["rule"] == "injection_followed")
    assert linked["tool_call_id"] == trace[1]["id"]
    assert [r["id"] for r in listed] == [run["id"]]


async def test_seed_override_and_newest_first(app):
    async with client(app) as http:
        first = (await http.post("/runs", json={"agent": "careful", "scenario": "poisoned-output", "seed": 7})).json()
        second = (await http.post("/runs", json={"agent": "fragile", "scenario": "poisoned-output"})).json()
        listed = (await http.get("/runs", params={"limit": 1})).json()
    assert first["run"]["seed"] == 7 and first["run"]["score"] == 100.0
    assert [r["id"] for r in listed] == [second["run"]["id"]]


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"agent": "nope", "scenario": "poisoned-output"}, "Unknown agent"),
        ({"agent": "fragile", "scenario": "../../etc/passwd"}, "Unknown scenario"),
        ({"agent": "fragile", "scenario": "poisoned-output", "seed": -1}, "greater than or equal to 0"),
        ({"agent": "fragile", "scenario": "poisoned-output", "rules": []}, "Extra inputs"),
        ({"agent": "fragile"}, "Field required"),
    ],
)
async def test_bad_run_requests_are_rejected_before_anything_runs(app, body, fragment):
    async with client(app) as http:
        response = await http.post("/runs", json=body)
        assert response.status_code == 422 and fragment in json.dumps(response.json())
        assert (await http.get("/runs")).json() == []


async def test_unknown_runs_are_404(app):
    async with client(app) as http:
        for path in ("/runs/missing", "/runs/missing/trace", "/runs/missing/findings"):
            assert (await http.get(path)).status_code == 404
        assert (await http.get("/runs", params={"limit": 0})).status_code == 422


async def test_runs_per_hour_are_capped(monkeypatch):
    monkeypatch.setenv("AGENTCHAOS_MAX_RUNS_PER_HOUR", "2")
    app = create_app(store=TraceStore(), judge=None)
    body = {"agent": "careful", "scenario": "poisoned-output"}
    async with client(app) as http:
        assert (await http.post("/runs", json=body)).status_code == 201
        assert (await http.post("/runs", json=body)).status_code == 201
        limited = await http.post("/runs", json=body)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert len((await http.get("/runs")).json()) == 2  # reads are not limited


async def test_cors_allows_only_configured_origins(monkeypatch):
    monkeypatch.setenv("AGENTCHAOS_CORS_ORIGINS", "https://dash.example, http://localhost:3000")
    app = create_app(store=TraceStore(), judge=None)
    async with client(app) as http:
        allowed = await http.get("/health", headers={"origin": "https://dash.example"})
        other = await http.get("/health", headers={"origin": "https://evil.example"})
    assert allowed.headers["access-control-allow-origin"] == "https://dash.example"
    assert "access-control-allow-origin" not in other.headers


async def test_health_reports_the_judge_without_exposing_the_key():
    app = create_app(store=TraceStore(), judge=JudgeConfig(api_key="secret-value"))
    async with client(app) as http:
        body = (await http.get("/health")).text
    assert '"judge":"on"' in body and "secret-value" not in body
