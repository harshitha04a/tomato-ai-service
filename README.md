# Tomato AI Platform

Tomato is a team-scoped OpenAI-compatible LLM gateway, control plane, and
reference refund-resolution agent. It provides provider routing and fallback,
budgets and rate limits, semantic caching, PII/topic guardrails, structured
output repair, prompts and evaluations, async traces, shadow comparisons, and
optional A/B traffic.

## Architecture

- **API/gateway:** FastAPI handles OpenAI-compatible chat completions, auth,
  routing, resilience, governance, and guardrails.
- **Control plane/admin UI:** React/Vite manages team-owned keys, budgets,
  routing, prompts, evaluations, traces, and platform-admin operations.
- **Trace worker:** Redis queue consumer persists request/provider spans to
  PostgreSQL without blocking gateway responses.
- **Evaluation worker:** Durable Redis-backed jobs execute prompt/model runs
  outside API requests and persist status/results in PostgreSQL.
- **Storage:** PostgreSQL + pgvector for platform data and semantic cache;
  Redis for limits, reservations, queues, and cache metrics.
- **Reference agent:** Refund workflow uses mock orders and sends all LLM calls
  through the gateway.

Workers use a Redis list with recovery and a dead-letter queue. Run one
instance of each worker unless queue claiming is upgraded for multi-worker
concurrency. Redis persistence is required to retain queued work across
infrastructure restarts.

## Run locally with Docker Compose

1. Copy `.env.example` to `.env`. Set `POSTGRES_PASSWORD`, a deployment-only
   `ADMIN_API_KEY`, and provider credentials. Keep `.env` out of source control.
2. Configure **two reachable providers** for fallback tests. For example, use
   reachable Ollama plus an OpenAI-compatible provider (Groq settings are
   included in `.env.example`). Set provider cost rates for accurate Tomato
   spend estimates; these rates do not change provider billing.
3. Start the stack:

   ```powershell
   docker compose up --build
   ```

4. Open the console at `http://localhost:5173`, API docs at
   `http://localhost:8000/docs`, and readiness at `http://localhost:8000/health`.
   Sign in with a team key. The quota-limited demo is disabled by default and
   must be explicitly enabled. Platform-wide controls require the configured
   admin key in **Platform admin**.

The API container applies Alembic migrations before starting. The Compose
stack includes PostgreSQL, Redis, API, separate trace/evaluation workers, and
the static frontend. See [DEPLOYMENT.md](DEPLOYMENT.md) for cloud settings,
secrets, health checks, and operational caveats.

For the temporary free recruiter deployment, use the root `render.yaml` for
the API and set the Vercel project root to `tomato-ai-admin-frontend`. The
frontend requires `VITE_API_BASE_URL`; Render requires Neon/Upstash URLs and
provider/admin secrets configured in its dashboard. Follow the step-by-step
instructions and free-tier limitations in [DEPLOYMENT.md](DEPLOYMENT.md).

## Run API and frontend from source (PowerShell)

With PostgreSQL and Redis running at the URLs in `.env`, use separate
terminals. Use the repository virtualenv interpreter rather than a global
`python` installation:

```powershell
# Backend terminal, from the repository root
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --app-dir backend --env-file .env
```

```powershell
# Frontend terminal, from the repository root
Set-Location tomato-ai-admin-frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://localhost:5173`. To process queued evaluations locally, start a
third terminal with `$env:PYTHONPATH = "backend"` and
`.\.venv\Scripts\python.exe -m app.workers.eval_worker`.

## Important endpoints

- `POST /v1/chat/completions` — OpenAI-compatible chat, SSE, tools, routing,
  guardrails, cache, budgets and chaos fallback.
- `POST /api/eval/team` and `GET /api/eval/providers` — automated-test hooks;
  enable team provisioning with `EVAL_HOOKS_ENABLED=true`.
- `/api/workspace/*` — authenticated team settings, API keys, and A/B metrics.
- `/api/admin/*` — cross-team controls, protected by `X-Tomato-Admin-Key`.
- `/api/evaluations/*` — datasets, queued jobs, results, and comparisons.
- `/api/traces/*` and `/api/eval/shadow/report` — trace and shadow reporting.
- `POST /mcp` — stateless MCP-compatible JSON-RPC endpoint, protected by the
  platform admin key.

## Checks and load test

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm --prefix tomato-ai-admin-frontend run build
```

For the 50-concurrent-stream benchmark, use a dedicated team and a provider
sized for the test:

```powershell
$env:TOMATO_API_KEY = "<dedicated-team-key>"
$env:TOMATO_BASE_URL = "https://your-api.example"
.\.venv\Scripts\python.exe backend\tests\load_test_gateway.py
```

The script reports end-to-end latency and gateway overhead (total request time
minus measured upstream-provider await time) from persisted traces. No
gateway-overhead SLO is claimed until this is run against the target deployment.

The semantic accuracy score used by prompt evaluations and shadow comparisons
is token-overlap F1, not a semantic judge. Refund execution is simulated and
does not call a payment processor. Never use the demo order database for real
customer operations.
