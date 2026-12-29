import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { AnalyticsSummary } from '../types';

interface Props {
  analytics: AnalyticsSummary | null;
  providerFilter: string;
  workflowFilter: string;
  onFilterChange: (provider: string, workflow: string) => void;
}

export function PerformanceTab({ analytics, providerFilter, workflowFilter, onFilterChange }: Props) {
  return (
    <div>
      <div className="header-row">
        <div>
          <h2>Performance Analytics</h2>
          {analytics?.sample_size_label && (
            <span className={`badge ${analytics.low_sample_size ? 'badge-warn' : 'badge-info'}`} style={{ marginTop: 6 }}>
              {analytics.sample_size_label}
              {(analytics.fault_injection_count ?? 0) > 0
                ? ` · ${analytics.fault_injection_count} fault-injection trace(s) excluded`
                : ''}
            </span>
          )}
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <select
            className="select"
            style={{ width: 150 }}
            value={providerFilter}
            onChange={(e) => onFilterChange(e.target.value, workflowFilter)}
          >
            <option value="">All Providers</option>
            <option value="groq">Groq</option>
            <option value="gemini">Gemini</option>
          </select>
          <select
            className="select"
            style={{ width: 190 }}
            value={workflowFilter}
            onChange={(e) => onFilterChange(providerFilter, e.target.value)}
          >
            <option value="">All Workflows</option>
            <option value="support_agent">Support Agent</option>
            <option value="research_agent">Research Agent</option>
            <option value="ops_analysis_agent">Ops Analysis Agent</option>
            <option value="evaluation">Evaluation</option>
          </select>
        </div>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="card-title">End-to-End Avg / P95</div>
          <p className="kpi-val">{analytics?.avg_latency_ms != null ? `${analytics.avg_latency_ms} ms` : '—'}</p>
          <p className="kpi-sub">P95: {analytics?.p95_latency_ms != null ? `${analytics.p95_latency_ms} ms` : '—'}</p>
        </div>
        <div className="card">
          <div className="card-title">Model-Only Avg / P95</div>
          <p className="kpi-val">{analytics?.avg_llm_latency_ms != null ? `${analytics.avg_llm_latency_ms} ms` : '—'}</p>
          <p className="kpi-sub">P95: {analytics?.p95_llm_latency_ms != null ? `${analytics.p95_llm_latency_ms} ms` : '—'}</p>
        </div>
        <div className="card">
          <div className="card-title">Throughput</div>
          <p className="kpi-val">{analytics?.requests_per_minute ?? 0} rpm</p>
          <p className="kpi-sub">Sample size: {analytics?.sample_size ?? 0}</p>
        </div>
        <div className="card">
          <div className="card-title">Workflow vs Attempt Failures</div>
          <p className="kpi-val">{analytics ? `${(analytics.error_rate * 100).toFixed(1)}%` : '0.0%'}</p>
          <p className="kpi-sub">
            Workflow: {analytics?.workflow_failures ?? analytics?.failed_requests ?? 0} | Provider Attempts:{' '}
            {analytics?.provider_attempt_failures ?? 0}/{analytics?.total_provider_attempts ?? 0}
          </p>
        </div>
      </div>

      {!analytics || analytics.sample_size === 0 ? (
        <div className="card empty-state">No trace data available for the selected filters.</div>
      ) : (
        <div className="grid-2">
          <div className="card">
            <div className="card-title">Latency Trend (ms)</div>
            <div style={{ width: '100%', height: 260 }}>
              <ResponsiveContainer>
                <LineChart data={analytics.timeseries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#222e44" />
                  <XAxis dataKey="bucket" stroke="#94a3b8" fontSize={11} />
                  <YAxis stroke="#94a3b8" fontSize={11} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="avg_latency_ms" stroke="#38bdf8" strokeWidth={2} name="Avg E2E ms" />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card">
            <div className="card-title">Request Volume &amp; Errors</div>
            <div style={{ width: '100%', height: 260 }}>
              <ResponsiveContainer>
                <BarChart data={analytics.timeseries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#222e44" />
                  <XAxis dataKey="bucket" stroke="#94a3b8" fontSize={11} />
                  <YAxis stroke="#94a3b8" fontSize={11} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="requests" fill="#38bdf8" name="Requests" />
                  <Bar dataKey="errors" fill="#ef4444" name="Errors" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
