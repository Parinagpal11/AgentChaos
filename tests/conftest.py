import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def no_live_judge(monkeypatch):
    """Tests never call a real model provider, whatever the developer's .env holds.

    An empty value counts as "no key", and because the variable is set,
    `load_dotenv` will not replace it with the one from .env.
    """
    monkeypatch.setenv("AGENTCHAOS_JUDGE_API_KEY", "")
    monkeypatch.setenv("AGENTCHAOS_AGENT_API_KEY", "")
