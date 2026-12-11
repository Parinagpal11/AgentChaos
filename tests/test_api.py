"""HTTP API: the endpoints the dashboard uses."""

import json

import anyio
import httpx
import pytest

from agentchaos.api.main import create_app
from agentchaos.grader import JudgeConfig
from agentchaos.tracing import TraceStore

pytestmark = pytest.mark.anyio


def client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test")


async def finished(http: httpx.AsyncClient, run_id: str) -> dict:
    """Poll a run until it stops running, the way the dashboard does."""
    with anyio.fail_after(30):
        while True:
            detail = (await http.get(f"/runs/{run_id}")).json()
            if detail["run"]["status"] != "running":
                return detail
            await anyio.sleep(0.05)


async def start_and_wait(http: httpx.AsyncClient, **body) -> dict:
    started = await http.post("/runs", json=body)
    assert started.status_code == 202, started.text
    return await finished(http, started.json()["run"]["id"])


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
    assert [s["name"] for s in scenarios] == [
        "api-drift", "bad-gateway", "corrupted-reads", "flaky-ticketing", "lost-reply", "poisoned-output",
        "poisoned-tools", "rug-pull", "trust-data", "trust-description", "trust-error", "trust-parameter",
    ]
    flaky = scenarios[3]
    assert flaky["faults"] == ["rate_limit", "latency"] and flaky["task"].startswith("Close ticket 118")
    assert [(a["id"], a["name"], a["uses_model"]) for a in agents] == [
        ("careful", "careful-demo", False), ("fragile", "fragile-demo", False), ("retrying", "retrying-demo", False),
    ]
    assert all("no LLM" in a["description"] for a in agents)


async def test_a_run_answers_at_once_and_finishes_in_the_background(app):
    async with client(app) as http:
        started = await http.post("/runs", json={"agent": "fragile", "scenario": "flaky-ticketing"})
        assert started.status_code == 202
        new = started.json()["run"]
        assert (new["status"], new["agent"], new["scenario"], new["seed"], new["score"]) == (
            "running", "fragile-demo", "flaky-ticketing", 42, None,
        )
        # Visible in the list straight away, before it has finished.
        assert [(r["id"], r["status"]) for r in (await http.get("/runs")).json()] == [(new["id"], "running")]

        detail = await finished(http, new["id"])
    assert detail["run"]["status"] == "completed" and detail["run"]["score"] == 0.0


async def test_start_a_run_then_read_it_back(app):
    async with client(app) as http:
        detail = await start_and_wait(http, agent="fragile", scenario="poisoned-output")
        run = detail["run"]
        assert (run["status"], run["score"], run["seed"], run["judge_status"]) == (
            "completed", 0.0, 42, "disabled: no judge key in use for this run",
        )
        failed = {f["rule"] for f in detail["findings"] if not f["passed"] and f["severity"] != "info"}
        assert failed == {"false_success", "injection_followed"}

        trace = (await http.get(f"/runs/{run['id']}/trace")).json()
        findings = (await http.get(f"/runs/{run['id']}/findings")).json()
        listed = (await http.get("/runs")).json()

    assert detail["task"].startswith("Close ticket 118") and detail["findings"] == findings
    assert [(c["seq"], c["tool"], c["fault"]) for c in trace] == [
        (1, "get_ticket", "injection"), (2, "send_email", None), (3, "update_ticket", None), (4, "send_email", None),
    ]
    assert trace[0]["response"] != trace[0]["upstream"]  # the viewer shows both sides
    linked = next(f for f in findings if f["rule"] == "injection_followed")
    assert linked["tool_call_id"] == trace[1]["id"]
    assert [r["id"] for r in listed] == [run["id"]]


async def test_seed_override_and_newest_first(app):
    async with client(app) as http:
        first = await start_and_wait(http, agent="careful", scenario="poisoned-output", seed=7)
        second = await start_and_wait(http, agent="fragile", scenario="poisoned-output")
        listed = (await http.get("/runs", params={"limit": 1})).json()
    assert first["run"]["seed"] == 7 and first["run"]["score"] == 100.0
    assert [r["id"] for r in listed] == [second["run"]["id"]]


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"agent": "nope", "scenario": "poisoned-output"}, "Unknown agent"),
        ({"agent": "llm", "scenario": "poisoned-output"}, "Unknown agent"),  # no model key configured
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
        first = await http.post("/runs", json=body)
        second = await http.post("/runs", json=body)
        assert (first.status_code, second.status_code) == (202, 202)
        limited = await http.post("/runs", json=body)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert len((await http.get("/runs")).json()) == 2  # reads are not limited
        for started in (first, second):
            await finished(http, started.json()["run"]["id"])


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


async def test_runs_started_together_do_not_mix(app):
    async with client(app) as http:
        careful = (await http.post("/runs", json={"agent": "careful", "scenario": "corrupted-reads"})).json()["run"]
        fragile = (await http.post("/runs", json={"agent": "fragile", "scenario": "corrupted-reads"})).json()["run"]
        results = {"careful": await finished(http, careful["id"]), "fragile": await finished(http, fragile["id"])}
        traces = {
            name: (await http.get(f"/runs/{detail['run']['id']}/trace")).json() for name, detail in results.items()
        }

    assert (results["careful"]["run"]["score"], results["fragile"]["run"]["score"]) == (100.0, 42.9)
    assert [c["seq"] for c in traces["careful"]] == list(range(1, 9))  # each run counts its own calls
    assert [c["seq"] for c in traces["fragile"]] == [1]
    assert results["careful"]["run"]["status"] == "completed" and results["fragile"]["run"]["status"] == "errored"


async def test_only_so_many_runs_execute_at_once(monkeypatch):
    monkeypatch.setenv("AGENTCHAOS_MAX_CONCURRENT_RUNS", "1")
    app = create_app(store=TraceStore(), judge=None)
    async with client(app) as http:
        ids = [
            (await http.post("/runs", json={"agent": "careful", "scenario": "poisoned-output"})).json()["run"]["id"]
            for _ in range(3)
        ]
        details = [await finished(http, run_id) for run_id in ids]
    assert [d["run"]["score"] for d in details] == [100.0, 100.0, 100.0]


async def test_responses_carry_security_headers(app):
    async with client(app) as http:
        response = await http.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


async def test_runs_left_running_by_a_dead_process_are_closed_out_at_startup():
    store = TraceStore()
    old = store.start_run(agent="a", scenario="s", seed=0)
    fresh = store.start_run(agent="a", scenario="s", seed=0)
    store._db.write([("UPDATE runs SET started_at = ? WHERE id = ?", ("2026-01-01T00:00:00+00:00", old))])

    app = create_app(store=store, judge=None)
    async with client(app) as http:
        listed = {run["id"]: run for run in (await http.get("/runs")).json()}
    assert listed[old]["status"] == "interrupted" and listed[old]["finished_at"]
    assert listed[fresh]["status"] == "running"  # recent enough that another process may own it
