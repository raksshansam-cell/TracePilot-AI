export type TabId =
  | 'overview'
  | 'workspace'
  | 'traces'
  | 'performance'
  | 'costs'
  | 'prompts'
  | 'evaluations'
  | 'alerts'
  | 'settings';

export interface Observation {
  observation_id: string;
  trace_id: string;
  parent_observation_id: string | null;
  name: string;
  obs_type: string;
  provider: string | null;
  model: string | null;
  status: string;
  start_time: string;
  end_time: string | null;
  duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  reasoning_tokens: number | null;
  cached_tokens: number | null;
  level: string;
  status_message: string | null;
  input: unknown;
  output: unknown;
  metadata: Record<string, unknown> | null;
}

export interface TraceRecord {
  trace_id: string;
  langfuse_trace_id: string | null;
  name: string;
  workflow: string | null;
  session_id: string | null;
  user_id: string | null;
  requested_provider?: string | null;
  requested_model?: string | null;
  provider: string | null;
  model: string | null;
  status: string;
  is_fault_injection?: boolean;
  start_time: string;
  end_time: string | null;
  duration_ms: number | null;
  llm_latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  reasoning_tokens: number | null;
  cached_tokens: number | null;
  estimated_cost_usd: number | null;
  prompt_name: string | null;
  prompt_version: number | null;
  error_category: string | null;
  error_message: string | null;
  retry_count: number;
  fallback_used: boolean;
  delivery_status: string;
  metadata: Record<string, unknown> | null;
  input: unknown;
  output: unknown;
  langfuse_url: string | null;
  created_at: string;
  observations?: Observation[];
}

export interface AnalyticsSummary {
  sample_size: number;
  low_sample_size?: boolean;
  sample_size_label?: string;
  include_fault_injection?: boolean;
  fault_injection_count?: number;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  workflow_failures?: number;
  workflow_failure_rate?: number;
  total_provider_attempts?: number;
  provider_attempt_failures?: number;
  provider_attempt_failure_rate?: number;
  error_rate: number;
  retry_rate: number;
  fallback_rate: number;
  avg_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  p99_latency_ms: number | null;
  avg_llm_latency_ms: number | null;
  p95_llm_latency_ms: number | null;
  requests_per_minute: number;
  tokens: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    reasoning_tokens: number;
    cached_tokens: number;
    known_token_traces: number;
  };
  estimated_cost_usd: number;
  known_cost_traces: number;
  by_provider_model: Array<{
    provider: string;
    model: string;
    requests: number;
    error_rate: number;
    avg_latency_ms: number | null;
    p95_latency_ms: number | null;
    avg_llm_latency_ms: number | null;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    estimated_cost_usd: number | null;
  }>;
  by_requested_vs_actual?: Array<{
    requested_provider: string;
    actual_provider: string;
    requests: number;
    fallback_count: number;
  }>;
  by_workflow: Array<{
    workflow: string;
    requests: number;
    error_rate: number;
    avg_latency_ms: number | null;
    total_tokens: number;
  }>;
  timeseries: Array<{
    bucket: string;
    requests: number;
    errors: number;
    error_rate: number;
    avg_latency_ms: number | null;
    total_tokens: number;
  }>;
}

export interface PricingEntry {
  model_id: string;
  provider: string;
  input_price_per_1m: number;
  output_price_per_1m: number;
  currency: string;
  pricing_date: string;
  pricing_source: string;
  pricing_verified?: boolean;
}

export interface PromptRecord {
  id: string;
  name: string;
  version: number;
  prompt_text: string;
  config: Record<string, unknown> | null;
  labels: string[];
  commit_message: string | null;
  sync_status: string;
  langfuse_version: number | null;
  created_at: string;
}

export interface EvalRun {
  run_id: string;
  name: string;
  dataset_name: string;
  provider: string;
  model: string;
  prompt_name: string | null;
  prompt_version: number | null;
  total_tasks: number;
  completed_tasks: number;
  success_rate: number | null;
  avg_latency_ms: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
  metrics: { category_pass_rates?: Record<string, number> } | null;
  status: string;
  created_at: string;
  results?: Array<{
    id: string;
    task_id: string;
    category: string;
    trace_id: string | null;
    passed: boolean;
    deterministic_scores: Record<string, number>;
    judge_scores: Record<string, unknown> | null;
    latency_ms: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
    estimated_cost_usd: number | null;
    output_text: string | null;
    error_message: string | null;
  }>;
}

export interface AlertItem {
  alert_id: string;
  rule_id: string;
  rule_name: string;
  severity: string;
  metric: string;
  triggering_value: number;
  threshold: number;
  message: string;
  status: string;
  acknowledged_at: string | null;
  created_at: string;
}

export interface AlertRule {
  rule_id: string;
  name: string;
  metric: string;
  threshold: number;
  comparison: string;
  severity: string;
  enabled: boolean;
  window_minutes: number;
}

export interface SettingsState {
  privacy: {
    external_ai_consent: boolean;
    external_langfuse_consent: boolean;
    metadata_only_tracing: boolean;
  };
  providers: Array<{
    provider: string;
    configured: boolean;
    reachable: boolean;
    model: string;
    detail: string;
  }>;
  langfuse: {
    configured: boolean;
    export_allowed: boolean;
    is_external: boolean;
    base_url: string;
    reachable: boolean;
    authenticated: boolean;
    detail: string | null;
  };
  telemetry_queue: {
    pending: number;
    exported: number;
    confirmed_in_langfuse: number;
    failed_delivery: number;
    queue_pending: number;
  };
  models: Record<string, string>;
}
