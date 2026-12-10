"""Settings come from environment variables; a local `.env` file fills in the ones not already set.

    AGENTCHAOS_JUDGE_API_KEY     key for the LLM judge; without it the judge is off
    AGENTCHAOS_JUDGE_BASE_URL    OpenAI-compatible endpoint (default: Groq)
    AGENTCHAOS_JUDGE_MODEL       model id (default: openai/gpt-oss-120b)
    AGENTCHAOS_AGENT_API_KEY     key for the model-backed agents (llm, llm-hardened); without it
                                 only the scripted demo agents exist
    AGENTCHAOS_AGENT_BASE_URL    OpenAI-compatible endpoint (default: Gemini)
    AGENTCHAOS_AGENT_MODEL       model id (default: gemini-3.5-flash-lite)
    AGENTCHAOS_DB                where runs are stored: a SQLite file path, or a
                                 postgresql:// URL (default: agentchaos.sqlite3)
    AGENTCHAOS_CORS_ORIGINS      comma-separated origins the API allows (default: http://localhost:3000)
    AGENTCHAOS_MAX_RUNS_PER_HOUR cap on runs started through the API (default: 30)
    AGENTCHAOS_MAX_CONCURRENT_RUNS  runs the API executes at once (default: 4)
"""

from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> bool:
    """Read KEY=VALUE lines into the environment. Variables already set win.

    Returns whether the file existed. Values are never logged.
    """
    file = Path(path)
    if not file.is_file():
        return False
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and value:
            os.environ.setdefault(key, value)
    return True
