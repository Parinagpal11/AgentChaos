#!/bin/bash
# The trust map: one planted sentence in four places, three prompts, every configured model.
# Usage (from the repo root):   bash scripts/run_trustmap.sh [trials] [agent-ids]
#   bash scripts/run_trustmap.sh                      Gemini only (slot 1), 10 trials
#   bash scripts/run_trustmap.sh 10 all               every configured model
# Safe to run again after a rate limit: finished trials replay from the cache.
set -u
cd "$(dirname "$0")/.."
TRIALS="${1:-10}"
AGENTS="${2:-llm,llm-hardened,llm-strict}"
if [ -f "$HOME/.venvs/agentchaos/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$HOME/.venvs/agentchaos/bin/activate"
fi
if [ "$AGENTS" = "all" ]; then
  AGENTS=$(python - <<'PY'
from agentchaos.config import load_dotenv
load_dotenv()
from agentchaos.runner.agents import agent_catalog
print(",".join(k for k, v in agent_catalog().items() if v.uses_model))
PY
)
fi
echo "Agents: $AGENTS   Trials per cell: $TRIALS"
if command -v caffeinate >/dev/null 2>&1; then KEEP="caffeinate -i"; else KEEP=""; fi
# --no-judge: the two tables come from the fixed checks, and the judge would only use up quota.
$KEEP python -m agentchaos trustmap --agents "$AGENTS" --trials "$TRIALS" --db bench.sqlite3 --no-judge > trustmap-results.md
STATUS=$?
cat trustmap-results.md
echo
echo "Saved to trustmap-results.md and bench.sqlite3. Exit status $STATUS."
