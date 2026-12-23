# Implementation and operations notes

The platform implementation is integrated into the repository. Use the root
[README.md](README.md) to start the local Compose stack and
[DEPLOYMENT.md](DEPLOYMENT.md) for deployment configuration. These notes record
runtime behavior and boundaries that affect operations.

## Service boundaries

- The API serves gateway, team control-plane, and platform-admin routes.
- Trace and evaluation workers run as separate Compose services. Keep each at
  one instance with the current Redis-list recovery strategy.
- PostgreSQL/pgvector stores teams, keys, prompts, evaluations, traces, and
  cache entries. Redis supports rate limits, budget reservations, cache
  metrics, and asynchronous queues.
- The frontend is a static build. `VITE_API_BASE_URL` is embedded during the
  build; provider credentials never belong in the frontend.

## Security and provisioning

- `ADMIN_API_KEY` is a deployment secret. It authorizes cross-team admin and
  the MCP endpoint; the UI holds it in memory only.
- `EVAL_HOOKS_ENABLED=true` enables the unauthenticated evaluator team-creation
  hook. Enable it only on an isolated evaluator deployment.
- The optional demo workspace is also unauthenticated and is disabled by
  default. Configure trusted proxy behavior before relying on IP throttling.
- API keys are shown when created and stored hashed. Never commit `.env` or
  provider/database secrets.

## Behavior worth validating in deployment

- Configure two reachable providers to exercise provider fallback and the
  chaos hook. Mid-stream provider changes cannot be transparent after bytes
  have been sent.
- Team budgets use preflight estimates and Redis reservations; final usage
  accounting relies on provider token counts when supplied. Set Tomato INR
  rates from current provider pricing and configure provider-side spending
  controls independently.
- Circuit breakers are process-local. Worker recovery is not safe for multiple
  worker replicas. Redis persistence is needed to preserve queued jobs.
- Semantic cache similarity may return a near-match. Streaming and tool-call
  requests bypass it; test thresholds and TTL using representative prompts.
- Evaluation and shadow comparisons use token-overlap F1. Shadow inference
  can incur provider charges and consumes team budget.
- Hindi-aware PII checks normalize Devanagari digits for supported Indian
  phone/Aadhaar patterns; these regexes are not universal DLP.
- The MCP-compatible service implements a stateless JSON-RPC endpoint. Test it
  against the actual MCP client before treating it as fully interoperable.
- The refund workflow is a simulated in-memory demonstration, not a payment
  integration. Promoted team template `refund-resolution` is used when present;
  otherwise the built-in prompt remains active.
- The 50-stream benchmark reports trace-derived gateway overhead. Run it in the
  target deployment before claiming the requested p95 threshold.

## Verification

At the time of this update, the local backend suite passed (21 tests), Python
compilation passed, Alembic reported the single head `a4389b2e71f0`, the
frontend production build passed with a large-chunk advisory, and
`docker compose config -q` passed with both the local and example environment.
All four service images built successfully using CPU-only PyTorch: API/worker
images are 1.87 GB each and frontend is 48.9 MB. The full Compose stack was not
started. Both configured provider model-list endpoints were reachable from a
one-off API container. Actual chat/fallback requests and the deployment load
benchmark were not run. The embedding model downloads on first use, so
deployment needs outbound model access or a pre-populated model cache.
