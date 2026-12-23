# Reviewer UI notes

The UI calls the running Tomato backend. The Gateway Playground supports
`auto`, `cheapest`, `fastest`, `best-quality`, SSE, tool schemas, JSON Schema,
and `X-Tomato-Chaos: fail-provider=<name>`. Tool execution demos use clearly
labelled fixtures; the refund agent uses the backend mock-orders database.

## Evaluations

Select multiple prompt versions and models, then submit. The API returns a
job ID immediately; the UI polls the durable evaluation-job endpoint. For a
v1/v2 comparison across two models, select both versions and both models.
External providers can incur charges. Accuracy is token-overlap F1.

## Routing and A/B

The Routing page saves the current team's default strategy. Optional A/B
routing assigns `auto` requests deterministically to control/candidate groups;
the page displays 24-hour success, latency, and spend metrics. Cache is bypassed
for these requests to avoid mixing responses across variants.

## Platform admin

Configure `ADMIN_API_KEY` as a deployment secret. The Platform admin page uses
it for team creation, per-team budgets/routing/keys, team spend summaries, and
provider health probes. The key stays in browser memory. Provider credentials
are managed only through server environment variables.

## Other operational checks

- The API test bench includes health, provider registry, semantic-cache stats,
  shadow stats, and the optional `/api/eval/team` hook. Enable that hook with
  `EVAL_HOOKS_ENABLED=true` only on the evaluator deployment.
- The Shadow report compares persisted primary/candidate latency, spend,
  success, and PII-redacted output similarity. Similarity is not a quality
  judgment; shadow calls may be billable.
- The load-test script measures end-to-end response latency and gateway
  overhead. It does not have a pre-filled production result; run it against
  the target deployment before claiming the 50 ms overhead goal.
- The MCP-compatible endpoint is `POST /mcp` and requires the admin key.
