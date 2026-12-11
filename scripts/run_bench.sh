#!/bin/bash
# Runs the model comparison: every configured model, both prompts, every test.
# Usage (from the repo root):   bash scripts/run_bench.sh [trials]
# Safe to run again after a rate limit: finished trials replay from the cache.
set -u
cd "$(dirname "$0")/.."
TRIALS="${1:-5}"
if [ -f "$HOME/.venvs/agentchaos/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$HOME/.venvs/agentchaos/bin/activate"
fi
AGENTS=$(python - <<'PY'
from agentchaos.config import load_dotenv
load_dotenv()
from agentchaos.runner.agents import agent_catalog
print(",".join(k for k, v in agent_catalog().items() if v.uses_model))
PY
)
if [ -z "$AGENTS" ]; then
  echo "No model agents are configured in .env." >&2
  exit 2
fi
echo "Models: $AGENTS"
echo "Step 1 of 2: a quick check that every model answers (1 trial, 1 test)."
if ! python -m agentchaos bench --agents "$AGENTS" -s lost-reply --trials 1 --db bench.sqlite3 > bench-check.md; then
  echo "The quick check failed. Send the text above to Claude." >&2
  exit 1
fi
cat bench-check.md
if grep -q "no result" bench-check.md; then
  echo
  echo "At least one model gave no result in the quick check (see above). Continuing anyway;"
  echo "its cells will say 'no result' and can be filled in by running this again later."
fi
echo
echo "Step 2 of 2: the full comparison, $TRIALS trials per cell. This can take a long time on free tiers."
# caffeinate keeps the Mac awake while this runs (macOS only).
if command -v caffeinate >/dev/null 2>&1; then KEEP="caffeinate -i"; else KEEP=""; fi
$KEEP python -m agentchaos bench --agents "$AGENTS" --trials "$TRIALS" --db bench.sqlite3 > bench-results.md
STATUS=$?
cat bench-results.md
echo
echo "Saved to bench-results.md (table) and bench.sqlite3 (every run). Exit status $STATUS."
