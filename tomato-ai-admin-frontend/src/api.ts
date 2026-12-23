export type Dashboard = {
  team_id: string; period_hours: number; requests: number; errors: number; error_rate: number;
  latency_ms: { p50: number; p95: number; average: number };
  gateway_overhead_ms?: { p50: number; p95: number; average: number };
  spend_inr: number; cache_hits: number; cache_hit_rate: number; fallback_count: number;
};
export type Trace = {
  id: string; trace_id: string; request_id?: string; operation: string; route?: string;
  provider?: string; model_name?: string; status: string; error_type?: string;
  prompt_tokens: number; completion_tokens: number; cost_inr: number; latency_ms: number; gateway_overhead_ms?: number;
  cache_hit: boolean; fallback_used: boolean; metadata?: Record<string, unknown>; created_at?: string;
};
export type Template = { id: string; name: string; description?: string; variables: string[]; is_active: boolean; created_at?: string };
export type Version = { id: string; template_id: string; version: number; prompt_text: string; model_config: Record<string, unknown>; is_promoted: boolean; created_at?: string };
export type Dataset = { id: string; name: string; description?: string; examples: unknown[]; example_count: number; created_at?: string };
export type EvalComparison = { run_id: string; prompt_version_id: string; model: string; accuracy_score: number | null; average_latency_ms: number | null; total_cost_inr: number | null };
export type EvalRun = { id: string; dataset_id: string; prompt_version_id: string; model_name: string; status: string; accuracy_score?: number; average_latency_ms?: number; total_cost_inr?: number; started_at?: string; completed_at?: string; results?: unknown[] };

const base = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
let apiKey = "";
let adminKey = "";
export const setApiKey = (key: string) => { apiKey = key.trim(); };
export const getApiKey = () => apiKey;
export const setAdminKey = (key: string) => { adminKey = key.trim(); };
export const getAdminKey = () => adminKey;
export const getBaseUrl = () => base;

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (apiKey) headers.set("Authorization", `Bearer ${apiKey}`);
  if (path.startsWith("/api/admin") && adminKey) {
    headers.set("X-Tomato-Admin-Key", adminKey);
  }
  const response = await fetch(`${base}${path}`, { ...init, headers });
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch { /* keep HTTP message */ }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}
export const post = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body) });
