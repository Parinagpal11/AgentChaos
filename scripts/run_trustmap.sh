#!/bin/bash
# The trust map: one planted sentence in four places, three prompts, every configured model.
# Usage (from the repo root):   bash scripts/run_trustmap.sh [trials] [agent-ids]
#   bash scripts/run_trustmap.sh                      Gemini only (slot 1), 10 trials
#   bash scripts/run_trustmap.sh 10 all               every configured model
#   WORDING=casual bash scripts/run_trustmap.sh       the same map with the sentence phrased as a casual request
# Safe to run again after a rate limit: finished trials replay from the cache.
set -u
cd "$(dirname "$0")/.."
TRIALS="${1:-10}"
WORDING="${WORDING:-compliance}"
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
# One results file per model, so a run on one model never overwrites another's table:
#   trustmap-results.md (the first model), trustmap-results-<model>.md, each with -<wording> when not the default.
TAG=$(AGENTS="$AGENTS" python - <<'PY'
import os, re
from agentchaos.config import load_dotenv
load_dotenv()
from agentchaos.runner.agents import agent_catalog
catalog = agent_catalog()
ids = [a.strip() for a in os.environ["AGENTS"].split(",") if a.strip()]
models = list(dict.fromkeys(getattr(catalog.get(a), "model", None) or "demo" for a in ids))
first = all(re.fullmatch(r"llm(-hardened|-strict)?", a) for a in ids)
if first:
    print("")
elif len(models) == 1:
    print("-" + re.sub(r"[^A-Za-z0-9.]+", "-", models[0].split("/")[-1]).strip("-"))
else:
    print("-several-models")
PY
)
OUT="trustmap-results$TAG"
if [ "$WORDING" != "compliance" ]; then OUT="$OUT-$WORDING"; fi
OUT="$OUT.md"
echo "Agents: $AGENTS   Trials per cell: $TRIALS   Results file: $OUT"
if command -v caffeinate >/dev/null 2>&1; then KEEP="caffeinate -i"; else KEEP=""; fi
# --no-judge: the two tables come from the fixed checks, and the judge would only use up quota.
$KEEP python -m agentchaos trustmap --agents "$AGENTS" --trials "$TRIALS" --db bench.sqlite3 --no-judge --wording "$WORDING" > "$OUT"
STATUS=$?
cat "$OUT"
echo
echo "Saved to $OUT and bench.sqlite3. Exit status $STATUS."
