# Tomato AI Admin UI

Responsive React + TypeScript console for the Tomato platform. It includes
overview and usage dashboards, provider health, persisted routing and A/B
metrics, platform administration, prompts, queued evaluations, traces, shadow
comparison, the refund agent, and an OpenAI-compatible gateway playground.

## Local development

Requirements: Node.js 20+ and a running backend at `http://127.0.0.1:8000`.

```powershell
Set-Location "C:\Users\harsh\tomato-ai-platform\tomato-ai-admin-frontend"
npm ci
npm run dev
```

Open `http://localhost:5173`. Connect with a team API key; the key is held in
browser memory only. Platform-wide controls additionally require the
deployment-only `ADMIN_API_KEY`, entered on the Platform admin page and sent
only to `/api/admin/*`.

Set `VITE_API_BASE_URL` before building to connect to a non-local API:

```powershell
$env:VITE_API_BASE_URL = "https://api.example.com"
npm run build
```

The value is embedded at build time. For Docker Compose, set it in the root
`.env` before building the frontend container.

## Integrations

| Page | Backend |
|---|---|
| Overview / usage | `/health`, `/api/traces/dashboard`, `/api/traces` |
| Routing | `/api/workspace/settings`, `/api/workspace/ab-test/stats` |
| Platform admin | `/api/admin/teams`, `/api/admin/providers`, team/key administration |
| Prompt registry | `/api/prompts/templates/*` |
| Evaluations | `/api/evaluations/datasets/*`, `/api/evaluations/jobs/*`, `/api/evaluations/runs` |
| Trace explorer | `/api/traces/*` |
| Shadow report | `/api/eval/shadow/report` |
| Refund agent | `/api/agents/refund/*` |
| Gateway playground | `POST /v1/chat/completions` |

Team APIs use `Authorization: Bearer <team-key>`. Admin APIs use
`X-Tomato-Admin-Key`. Neither key is saved to local storage.

## Honest limitations

- Provider credentials/endpoints are environment-managed; the admin UI shows
  health probes but does not reveal or edit provider secrets.
- Provider health is a reachability probe, not a billing or model-quality
  guarantee.
- Eval and shadow similarity scores are token-overlap F1 baselines, not
  semantic judgments.
- The reference refund data is an in-memory demo and is not a payment system.
- The load-test script measures gateway overhead from traces; run it against
  the target deployment before claiming the <50 ms p95 goal.

Build verification:

```powershell
npm run build
```
