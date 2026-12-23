# Deploy Tomato AI Platform

The repository includes both a multi-container Docker Compose stack and a
temporary free-tier cloud setup: a Render API service, Vercel static frontend,
Neon PostgreSQL with pgvector, and Upstash Redis.

## Required configuration

Copy `.env.example` to `.env`, then replace placeholders. Never commit `.env`
or provider/database credentials.

Required before accepting real traffic:

- A strong `POSTGRES_PASSWORD`. If it contains URL-reserved characters, encode
  it for the `DATABASE_URL` user/password component.
- A long random `ADMIN_API_KEY` stored only in the deployment secret manager.
  It protects all `/api/admin/*` routes and `/mcp`; leaving it empty disables
  those interfaces.
- Two reachable providers for cross-provider routing/fallback. Configure
  Ollama or another reachable OpenAI-compatible endpoint, and an external
  provider with `EXTERNAL_PROVIDER_ENABLED=true`, base URL, model, and API key.
  The checked-in example disables the external provider by default.
- For host-installed Ollama with Docker Desktop, set
  `OLLAMA_DOCKER_BASE_URL=http://host.docker.internal:11434/v1`; the normal
  `OLLAMA_BASE_URL` is used when running the API directly on the host. For a
  remote Ollama service, set the Docker URL to that service's reachable URL.
- Accurate `OLLAMA_*_COST_PER_1K_TOKENS_INR` and
  `EXTERNAL_PROVIDER_*_COST_PER_1K_TOKENS_INR` values. They are Tomato's
  accounting estimates, not provider billing controls.
- Exact browser origins in `CORS_ORIGINS`; do not use `["*"]` for a public
  browser deployment.
- `VITE_API_BASE_URL` set to the API's public HTTPS origin before building the
  frontend image. Vite embeds this value at build time.

Recommended settings:

```env
APP_ENV=production
DEBUG=false
POSTGRES_PASSWORD=<secret>
ADMIN_API_KEY=<separate-long-random-secret>
OLLAMA_ENABLED=true
OLLAMA_BASE_URL=<reachable-ollama-openai-compatible-url>
OLLAMA_DOCKER_BASE_URL=<reachable-from-container-ollama-url>
EXTERNAL_PROVIDER_ENABLED=true
EXTERNAL_PROVIDER_NAME=groq
EXTERNAL_PROVIDER_BASE_URL=https://api.groq.com/openai/v1
EXTERNAL_PROVIDER_API_KEY=<provider-secret>
EXTERNAL_PROVIDER_DEFAULT_MODEL=<provider-model>
EVAL_HOOKS_ENABLED=false
DEMO_WORKSPACE_ENABLED=false
TRACING_ENABLED=true
SEMANTIC_CACHE_ENABLED=true
CORS_ORIGINS=["https://admin.example.com"]
VITE_API_BASE_URL=https://api.example.com
```

The sample Groq INR accounting rates are for `openai/gpt-oss-20b`, based on
published USD prices converted at the 2026-12-22 USD/INR reference rate. They
are accounting estimates and must be checked against current provider pricing
before deployment. The Gemini example reports zero only for the configured
free-tier model/quota; update it if the account is billed or the model's rates
change.

Enable `EVAL_HOOKS_ENABLED=true` only on the dedicated deployment where
automated evaluators need `POST /api/eval/team`. The hook is intentionally
unauthenticated and creates a new team/key per call. `DEMO_WORKSPACE_ENABLED`
is also unauthenticated; its IP throttle requires Redis and a correctly
configured trusted reverse proxy before relying on forwarded client IPs.

## Temporary free recruiter demo

The checked-in [render.yaml](render.yaml) configures one free Render Docker web
service. It disables local Ollama, uses Groq as the primary hosted provider and
Gemini as the fallback, enables the evaluation hooks and short-lived demo
workspaces, and runs the trace/evaluation consumers in the API process. The
[Vercel config](tomato-ai-admin-frontend/vercel.json) is for a static frontend;
it has no backend secrets.

1. Create a Neon PostgreSQL database with the `vector` extension available and
   an Upstash Redis database. Copy their connection URLs directly from their
   dashboards; never place them in Git or chat.
2. In Render, create a Blueprint from `harshitha04a/tomato-ai-platform` on
   `main`. When prompted, enter `DATABASE_URL`, `REDIS_URL`, `ADMIN_API_KEY`,
   `EXTERNAL_PROVIDER_API_KEY` (Groq), `GEMINI_API_KEY`, and `CORS_ORIGINS`
   directly into Render's environment-variable form. Use the asyncpg-compatible
   SQLAlchemy URL for Neon (`postgresql+asyncpg://...`) and the TLS `rediss://`
   URL for Upstash. `CORS_ORIGINS` must be a JSON array containing the exact
   Vercel origin; update it and redeploy after Vercel creates the project URL.
3. In Vercel, import the same GitHub repository and set the project root to
   `tomato-ai-admin-frontend`. Add `VITE_API_BASE_URL` as the Render API's
   public HTTPS origin (no trailing slash), then deploy.
4. Put the final Vercel origin into Render's `CORS_ORIGINS` and redeploy the
   API. In the UI, create/connect a team, choose `auto`, and use the advanced
   chaos selector to fail Groq and verify fallback to Gemini. Check
   `/health`, `/api/eval/providers`, traces, and an evaluation job.

Render's free web service sleeps after inactivity and has limited CPU/RAM. The
single-instance setup is intentional: scaling replicas would duplicate the
in-process Redis queue consumers and the circuit breaker is process-local.
Evaluation/trace work pauses while the service sleeps and resumes when Render
wakes it. The semantic embedding model is loaded lazily; cache errors bypass
the cache, but model downloads, cold starts, and the free instance's memory
cap can cause cache misses or require caching to be disabled. Do not claim a
cache hit-rate or latency SLO without measuring the deployed service.

Neon, Upstash, Render, and Vercel free-tier quotas and terms can change and are
not guaranteed through January 31, 2027. Gemini free-tier quota can be exhausted;
Google's free-tier data-use terms may allow prompts to improve Google products.
The UI warns users, but use synthetic data only. This setup is a recruiter demo,
not a production or availability commitment. For production, use paid,
durable database/queue/cache plans, independent workers, multiple API
instances, provider billing/limits, and monitored backups.

## Docker Compose deployment

From the repository root in PowerShell:

```powershell
Copy-Item .env.example .env
# Edit .env and set real secrets, providers, CORS origins, and API URL.
docker compose config -q
docker compose up --build -d
docker compose ps
Invoke-WebRequest http://localhost:8000/health
```

Open the UI at `http://localhost:5173`, the API docs at
`http://localhost:8000/docs`, and the evaluator provider hook at
`http://localhost:8000/api/eval/providers`. Sign in with a team key or use the
optional demo workspace.

Compose runs Alembic migrations during API container startup. For a scaled
production deployment, run migrations once as a release job before starting
multiple API replicas, rather than allowing every replica to migrate at boot.
The Docker backend image is also used by the independent trace and evaluation
worker containers.

## Worker and queue operations

- The gateway enqueues traces to Redis and returns without waiting for database
  persistence. The trace worker persists them and uses a processing list,
  recovery, retries, and a dead-letter list.
- Evaluation requests persist job/run rows, enqueue work, and return a job ID.
  The evaluation worker updates job and run status/results; poll
  `GET /api/evaluations/jobs/{job_id}`.
- Redis AOF/persistence is enabled by the local Compose service. Use equivalent
  durable persistence for a managed Redis deployment.
- Run one trace worker and one evaluation worker with the current list-queue
  recovery strategy. Do not scale either worker horizontally until queue
  claiming is changed to a multi-consumer-safe protocol.
- Keep provider credentials and the admin key out of frontend variables.
  The admin key is sent only to `/api/admin/*` and `/mcp` and stays in browser
  memory.

## Operational behavior and limitations

- `/health` checks PostgreSQL and Redis. Configure it as the API readiness
  probe.
- RPM uses atomic Redis fixed-window counters. Team token/INR budgets include
  in-flight reservations; estimates use a character/token heuristic and the
  requested completion limit. Actual accounting uses provider-reported token
  usage where available.
- Semantic caching is disabled for streaming and tool-call requests. Cache
  entries are isolated by team/model and include request parameters, but
  similarity thresholds still require workload-specific validation. The
  sentence-transformer model downloads from Hugging Face when first needed;
  allow outbound model access or pre-populate a persistent model cache.
- Provider fallback is available before the first stream chunk. A transparent
  provider switch after bytes have been sent is not possible.
- Circuit-breaker state is process-local; replicas do not share breaker state.
- The refund workflow uses an in-memory mock orders repository. It is not a
  real refund integration. The agent uses a promoted team prompt named
  `refund-resolution` if one exists; otherwise it uses the built-in safe
  prompt. The prompt may use `{order_id}`.
- Evaluations and shadow comparisons report token-overlap F1. It is a useful
  baseline, not a semantic quality or safety judgment.
- Shadow requests are billable and count against team budgets. The report
  stores aggregate metrics and PII-redacted output similarity only, not raw
  prompts or model responses.
- Hindi-aware PII redaction supports Devanagari digits in Indian phone and
  Aadhaar patterns. It remains pattern-based, not a universal DLP system.
- MCP endpoint: `POST /mcp`, with `X-Tomato-Admin-Key`. It supports JSON-RPC
  `initialize`, `tools/list`, and `tools/call` for team spend yesterday and
  provider health.

## Verification

```powershell
$env:PYTHONPATH = "backend"
python -m compileall -q backend/app backend/tests
python -m pytest backend/tests -q
npm --prefix tomato-ai-admin-frontend run build
python -m alembic -c alembic.ini heads
```

The 50-stream benchmark is:

```powershell
$env:TOMATO_API_KEY = "<dedicated-test-team-key>"
$env:TOMATO_BASE_URL = "https://api.example.com"
python backend/tests/load_test_gateway.py
```

It reports both end-to-end response latency and gateway overhead computed as
request time minus measured upstream-provider await time, using persisted
traces. Run it against the target deployment before claiming the requested
gateway-overhead p95 below 50 ms; no result is assumed here.
