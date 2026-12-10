# Deploying AgentChaos for free

Three pieces, each on a free plan: the database on Neon, the API on Render,
the dashboard on Vercel. Do them in this order, because each step needs a
value from the one before.

Free plans change. Check each provider's current limits when you sign up.

## 1. Database: Neon

1. Create a Neon account and a project. Any region close to your Render
   region is fine.
2. Copy the project's **pooled** connection string. It starts with
   `postgresql://` and its host contains `-pooler`.
3. Keep it for step 2. It contains the database password, so treat it like
   one: never commit it, never paste it into chat.

The API creates its tables on first start. There is nothing to run by hand.

## 2. API: Render

1. Create a Render account and connect your GitHub account.
2. New Web Service, from the `AgentChaos` repository.
3. Settings:

   | Setting | Value |
   | --- | --- |
   | Runtime / language | Docker (it uses the `Dockerfile` in the repo root) |
   | Branch | `main` |
   | Instance type | Free |
   | Health check path | `/health` |

4. Environment variables:

   | Name | Value |
   | --- | --- |
   | `AGENTCHAOS_DB` | the Neon pooled connection string |
   | `AGENTCHAOS_JUDGE_API_KEY` | your Groq key |
   | `AGENTCHAOS_JUDGE_BASE_URL` | `https://api.groq.com/openai/v1` |
   | `AGENTCHAOS_JUDGE_MODEL` | `openai/gpt-oss-120b` |
   | `AGENTCHAOS_CORS_ORIGINS` | leave as `http://localhost:3000` for now; step 4 changes it |
   | `AGENTCHAOS_MAX_RUNS_PER_HOUR` | `30` (an experiment counts each of its runs) |
   | `AGENTCHAOS_AGENT_API_KEY` | optional: your Gemini key, to offer the `llm` and `llm-hardened` agents on the site |
   | `AGENTCHAOS_AGENT_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai` (only with the key) |
   | `AGENTCHAOS_AGENT_MODEL` | `gemini-3.5-flash-lite` (only with the key) |

5. Deploy, then open `https://<your-service>.onrender.com/health`. It should
   answer `{"status":"ok", ..., "judge":"on","store":"postgres"}`.
   If `store` says `sqlite`, the `AGENTCHAOS_DB` variable is missing or misspelled.

A free Render service sleeps after a quiet spell and takes about a minute to
wake. The dashboard shows a "waking the backend" message while that happens.

## 3. Dashboard: Vercel

1. Create a Vercel account and import the `AgentChaos` repository.
2. Settings:

   | Setting | Value |
   | --- | --- |
   | Root directory | `dashboard` |
   | Framework | Next.js (detected) |

3. Environment variable:

   | Name | Value |
   | --- | --- |
   | `NEXT_PUBLIC_API_URL` | your Render URL, e.g. `https://<your-service>.onrender.com` (no trailing slash) |

4. Deploy and note the site's URL, e.g. `https://<your-project>.vercel.app`.

`NEXT_PUBLIC_API_URL` is baked in at build time. If you change it later,
redeploy the dashboard.

## 4. Let the dashboard call the API

Back on Render, set `AGENTCHAOS_CORS_ORIGINS` to the Vercel URL from step 3
(exactly, with `https://` and no trailing slash). Render redeploys the service.

## 5. Check it and add a few runs

1. Open the Vercel URL. After the wake-up message, the home page loads.
2. Start one run per scenario for each agent, so visitors land on a list
   with both failing and passing runs.
3. Open a run and confirm the two judge rows appear under Checks.

## If something is off

| Symptom | Likely cause |
| --- | --- |
| Dashboard stays on "waking the backend", then says it did not answer | Wrong `NEXT_PUBLIC_API_URL`, or the Render service failed to start (read its logs) |
| Home page loads nothing and the browser console shows a CORS error | `AGENTCHAOS_CORS_ORIGINS` does not match the dashboard's URL exactly |
| `/health` shows `"store":"sqlite"` | `AGENTCHAOS_DB` not set on Render; runs will vanish on every restart |
| Scorecards say "LLM judge unavailable: the provider answered HTTP 401" | Wrong or missing Groq key on Render |
| "Run limit reached" | The hourly cap; raise `AGENTCHAOS_MAX_RUNS_PER_HOUR` or wait |

## Security notes for the public deployment

- The API has no login. Anyone can read every run and start new ones, so only
  demo data belongs here.
- Starting runs is limited to the bundled scenarios and agents, and capped per
  hour by `AGENTCHAOS_MAX_RUNS_PER_HOUR`. The cap is per process and resets
  when the service restarts.
- The Groq key and the database URL live only in Render's environment
  settings. Neither is returned by any endpoint or written to logs.
- Browsers may call the API only from the origins in `AGENTCHAOS_CORS_ORIGINS`.
  Other clients (curl, scripts) are not restricted by this.
- A run the service was in the middle of when it restarted is marked
  "interrupted" at the next start.

## Run the container locally (optional)

```bash
docker build -t agentchaos-api .
docker run --rm -p 8080:8080 --env-file .env agentchaos-api
```
