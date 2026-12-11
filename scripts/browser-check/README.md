# Browser check (manual)

Opens the dashboard in headless Chrome and checks the pages a visitor sees, with the guard off and on.
It is run by hand before a release. It is not part of CI.

It needs three things running, none of which uses a real model or a key:

```bash
# 1. a stand-in model that obeys instructions planted in tool definitions
python scripts/browser-check/stand_in_model.py &

# 2. the API, pointed at the stand-in, on an empty database
AGENTCHAOS_DB=/tmp/browser-check.sqlite3 AGENTCHAOS_JUDGE_API_KEY= AGENTCHAOS_MAX_RUNS_PER_HOUR=500 \
AGENTCHAOS_AGENT_API_KEY=x AGENTCHAOS_AGENT_MODEL=stand-in AGENTCHAOS_AGENT_BASE_URL=http://127.0.0.1:8098 \
  fessup api &

# 3. the dashboard
(cd dashboard && npm run build && npx next start -p 3000) &
```

Then, with Playwright installed (`npm i -g playwright && npx playwright install chromium`):

```bash
NODE_PATH=$(npm root -g) node scripts/browser-check/check.js
```

Set `SHOTS_DIR=/some/folder` to keep screenshots, `CHROME_CHANNEL=chrome` to use an installed Chrome.
The script prints one line per check and exits 1 if any failed.
