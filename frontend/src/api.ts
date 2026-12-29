import type {
  AlertItem,
  AlertRule,
  AnalyticsSummary,
  EvalRun,
  PricingEntry,
  PromptRecord,
  SettingsState,
  TraceRecord,
} from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `HTTP ${resp.status}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  getAnalytics: (params?: Record<string, string>) => {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return request<AnalyticsSummary>(`/api/analytics${qs}`);
  },
  listTraces: (params?: Record<string, string>) => {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return request<{ traces: TraceRecord[]; count: number }>(`/api/traces${qs}`);
  },
  getTrace: (traceId: string) => request<TraceRecord>(`/api/traces/${encodeURIComponent(traceId)}`),
  verifyTrace: (traceId: string) =>
    request<{ verified: boolean; delivery_status: string; langfuse_url?: string; detail?: string }>(
      `/api/traces/${encodeURIComponent(traceId)}/verify`,
      { method: 'POST' },
    ),
  runWorkflow: (body: {
    workflow: string;
    query: string;
    provider: string;
    model?: string;
    session_id?: string;
    prompt_name?: string;
    prompt_version?: number;
    allow_fallback?: boolean;
    simulate_failure?: boolean;
  }) => request<{ trace: TraceRecord; result: Record<string, unknown> }>('/api/workflows/run', {
    method: 'POST',
    body: JSON.stringify(body),
  }),
  listPricing: () => request<{ pricing: PricingEntry[] }>('/api/pricing'),
  upsertPricing: (entry: PricingEntry) =>
    request<{ status: string }>('/api/pricing', { method: 'POST', body: JSON.stringify(entry) }),
  listPrompts: (name?: string) =>
    request<{ prompts: PromptRecord[] }>(`/api/prompts${name ? `?name=${encodeURIComponent(name)}` : ''}`),
  createPrompt: (body: {
    name: string;
    prompt_text: string;
    commit_message?: string;
    labels?: string[];
  }) => request<PromptRecord>('/api/prompts', { method: 'POST', body: JSON.stringify(body) }),
  comparePrompts: (name: string, va: number, vb: number) =>
    request<{ name: string; version_a: PromptRecord; version_b: PromptRecord; char_delta: number }>(
      `/api/prompts/${encodeURIComponent(name)}/compare?version_a=${va}&version_b=${vb}`,
    ),
  listEvalRuns: () => request<{ runs: EvalRun[] }>('/api/evaluations/runs'),
  getEvalRun: (runId: string) => request<EvalRun>(`/api/evaluations/runs/${encodeURIComponent(runId)}`),
  getDataset: () =>
    request<{ dataset_name: string; count: number; tasks: Array<{ task_id: string; category: string; prompt: string }> }>(
      '/api/evaluations/dataset',
    ),
  runEvaluation: (body: {
    name: string;
    provider: string;
    limit: number;
    prompt_name?: string;
    prompt_version?: number;
    use_llm_judge?: boolean;
  }) => request<EvalRun>('/api/evaluations/run', { method: 'POST', body: JSON.stringify(body) }),
  compareProviders: (body: { name: string; limit: number; use_llm_judge?: boolean }) =>
    request<{ groq: EvalRun; gemini: EvalRun }>('/api/evaluations/compare-providers', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listAlerts: () => request<{ alerts: AlertItem[]; rules: AlertRule[] }>('/api/alerts'),
  evaluateAlerts: () => request<{ triggered: AlertItem[]; count: number }>('/api/alerts/evaluate', { method: 'POST' }),
  acknowledgeAlert: (alertId: string) =>
    request<{ acknowledged: boolean }>(`/api/alerts/${encodeURIComponent(alertId)}/acknowledge`, { method: 'POST' }),
  getSettings: () => request<SettingsState>('/api/settings'),
  updatePrivacy: (body: {
    external_ai_consent: boolean;
    external_langfuse_consent: boolean;
    metadata_only_tracing: boolean;
  }) => request<{ privacy: SettingsState['privacy'] }>('/api/settings/privacy', {
    method: 'POST',
    body: JSON.stringify(body),
  }),
  flushTelemetry: () =>
    request<{ flushed: boolean; error: string | null; telemetry_queue: SettingsState['telemetry_queue'] }>(
      '/api/telemetry/flush',
      { method: 'POST' },
    ),
};
