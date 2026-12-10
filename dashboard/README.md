# AgentChaos dashboard

Next.js app that reads the AgentChaos API: start a run, list runs, and open a
run's verdict, checks and trace.

```bash
# terminal 1, from the repo root
agentchaos api --port 8080

# terminal 2
cd dashboard
cp .env.example .env.local
npm install
npm run dev
```

Open http://localhost:3000.

`NEXT_PUBLIC_API_URL` is the API's address. The API must list this app's
origin in `AGENTCHAOS_CORS_ORIGINS` (the default allows http://localhost:3000).

All data is fetched in the browser, so the app deploys as static pages and
needs no server-side secrets.
