# Tomato AI Platform: implementation audit

This audit maps the requested platform scope to the current repository. It
describes implemented code and local checks; it does not claim a production
deployment, provider failover exercise, or load-test SLO.

## Requirement coverage

| Requirement | Current implementation |
|---|---|
| M1: OpenAI-compatible gateway, streaming, tools, per-team keys | `POST /v1/chat/completions`; team/key authentication; SSE and tool-call handling |
| M2: routing and resilience | Cost/latency/quality routing, team `auto` policy, retries/backoff, circuit breakers, provider fallback, and `X-Tomato-Chaos` test hook |
| M3: limits and budgets | Team/key RPM counters, monthly token/INR budgets, in-flight reservations, provider usage accounting where the provider reports usage |
| M4: semantic cache | Embedding similarity, threshold/TTL settings, team/model isolation, cache metrics; streaming and tool-call requests bypass cache |
| M5: guardrails | Email, phone, Aadhaar, and PAN pattern redaction (including Devanagari digits in supported Indian-number patterns), blocked topics, JSON Schema validation and one repair attempt |
| M6: prompt registry and evals | Versioned templates, promotion, datasets, model/prompt comparisons; Redis-backed asynchronous evaluation jobs; the refund agent consumes the promoted `refund-resolution` prompt |
| M7: observability | Gateway/provider traces enqueued asynchronously and persisted by a separate worker; dashboard latency, errors, spend, cache, fallback, and overhead metrics |
| M8: reference agent | Refund-resolution agent uses mock orders and routes model calls through the gateway; refund behavior is simulated |
| G1: admin UI | Team/key, budget/routing, provider-health, prompts, evaluations, traces, and platform-admin screens |
| G2: 50 concurrent streams and <50 ms overhead | Load-test script reports end-to-end latency and trace-derived gateway overhead. The target must still be measured against the deployment; no result is claimed here. |
| G3: shadow traffic | Optional candidate requests, persisted aggregate comparison report, redacted-output token-overlap F1, latency, success, and cost |
| Bonus: MCP | `POST /mcp`, admin-key protected, with `initialize`, `tools/list`, and `tools/call` for spend-yesterday and provider health |
| Bonus: A/B routing | Persisted team control/candidate configuration, deterministic `auto` assignment, cache bypass, and online metrics |
| Bonus: Hindi PII | Devanagari digit normalization for supported Indian phone/Aadhaar patterns; pattern-based coverage is not universal Hindi DLP |

## Test/deployment hooks

- `POST /api/eval/team` accepts optional RPM, INR budget, and blocked topics and
  returns an API key when `EVAL_HOOKS_ENABLED=true`.
- `GET /api/eval/providers` lists the provider names accepted by the chaos
  header.
- Unknown model names, including `auto`, use the authenticated team's routing
  policy.
- Configure `ADMIN_API_KEY` only in deployment secrets. An unset key disables
  cross-team admin and MCP interfaces.

## Local verification performed

- Backend: **21 tests passed** with the repository virtual environment.
- Python: backend application and test sources compiled successfully.
- Alembic: one migration head, `a4389b2e71f0`, with a linear migration history.
- Frontend: production TypeScript/Vite build passed. Vite reports a 662.68 kB
  minified JS chunk, above its 500 kB advisory threshold.
- Docker Compose: `docker compose config -q` passed.
- Docker Compose configuration also passed with `.env.example`, and all four
  service images built successfully. The API/worker images are 1.87 GB each;
  frontend is 48.9 MB. The Dockerfile uses CPU-only PyTorch. Containers were
  not started.
- Both configured providers returned their configured model from `/models`
  when checked from a one-off API container. This confirms connectivity, not
  completion requests, token accounting, or failover behavior.

These checks do not replace running the full stack, validating
provider-reported usage, exercising chaos fallback, or running the 50-stream
benchmark in the target environment.

## Operational limits and acceptance caveats

- Configure two reachable providers and current per-token INR estimates.
  Internal spend is an estimate and does not cap or represent provider billing.
- A transparent fallback is only possible before response bytes have been
  streamed to the client. Circuit-breaker state is process-local.
- Worker queue recovery currently assumes one trace worker and one evaluation
  worker; do not horizontally scale either without changing the claim protocol.
  Use durable Redis persistence.
- Budget preflight is an estimate; provider-reported token usage is used for
  final accounting when available. Providers omitting usage cannot be charged
  accurately.
- Cache similarity can still produce a near-match. Streaming and tool calls
  bypass it; validate threshold and TTL against the actual workload.
- The sentence-transformer model downloads from Hugging Face when first
  needed. Ensure the deployment permits outbound access or pre-populate a
  persistent model cache.
- Evaluation and shadow accuracy use token-overlap F1, not a semantic judge.
  Shadow requests may be billable and count toward budgets.
- The MCP endpoint is a hand-implemented stateless JSON-RPC endpoint. Validate
  it with the intended MCP client before claiming full protocol compatibility.
- Refund orders are in-memory demo data; no real payment processor is called.
- No production secrets, target deployment, live-provider check, or 50-stream
  SLO result is included. Complete the deployment checklist in
  [DEPLOYMENT.md](DEPLOYMENT.md) before accepting real traffic.
