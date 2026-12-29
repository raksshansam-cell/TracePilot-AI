import { Activity, AlertTriangle, Clock, Coins } from 'lucide-react';
import type { AnalyticsSummary, TraceRecord } from '../types';

interface Props {
  analytics: AnalyticsSummary | null;
  traces: TraceRecord[];
  onSelectTrace: (traceId: string) => void;
}

export function OverviewTab({ analytics, traces, onSelectTrace }: Props) {
  const successPct =
    analytics && analytics.total_requests > 0
      ? `${((analytics.successful_requests / analytics.total_requests) * 100).toFixed(1)}%`
      : '—';

  return (
    <div>
      <div className="header-row">
        <h2>Overview</h2>
        <span className={`badge ${analytics?.low_sample_size ? 'badge-warn' : 'badge-info'}`}>
          {analytics?.sample_size_label ?? `Sample size: ${analytics?.sample_size ?? 0} traces`}
          {(analytics?.fault_injection_count ?? 0) > 0
            ? ` · ${analytics?.fault_injection_count} fault-injection excluded`
            : ''}
        </span>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="card-title"><Activity size={14} /> Request Volume</div>
          <p className="kpi-val">{analytics?.total_requests ?? 0}</p>
          <p className="kpi-sub">Success rate: {successPct} ({analytics?.failed_requests ?? 0} failed)</p>
        </div>
        <div className="card">
          <div className="card-title"><Clock size={14} /> Latency (P50 / P95)</div>
          <p className="kpi-val">
            {analytics?.p50_latency_ms != null ? `${analytics.p50_latency_ms} ms` : '—'}
          </p>
          <p className="kpi-sub">
            P95: {analytics?.p95_latency_ms != null ? `${analytics.p95_latency_ms} ms` : '—'} | P99:{' '}
            {analytics?.p99_latency_ms != null ? `${analytics.p99_latency_ms} ms` : '—'}
          </p>
        </div>
        <div className="card">
          <div className="card-title"><Coins size={14} /> Tokens &amp; Est. Cost</div>
          <p className="kpi-val">{(analytics?.tokens.total_tokens ?? 0).toLocaleString()}</p>
          <p className="kpi-sub">
            Est. cost: ${(analytics?.estimated_cost_usd ?? 0).toFixed(5)} USD (estimate only)
          </p>
        </div>
        <div className="card">
          <div className="card-title"><AlertTriangle size={14} /> Retries &amp; Fallbacks</div>
          <p className="kpi-val">
            {analytics ? `${(analytics.retry_rate * 100).toFixed(1)}%` : '0.0%'}
          </p>
          <p className="kpi-sub">
            Fallback rate: {analytics ? `${(analytics.fallback_rate * 100).toFixed(1)}%` : '0.0%'}
          </p>
        </div>
      </div>

      <div className="card">
        <div className="card-title">Recent Traces</div>
        {traces.length === 0 ? (
          <div className="empty-state">
            No traces recorded yet. Run a workflow in AI Workspace or execute an evaluation to generate real telemetry.
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Trace ID</th>
                  <th>Workflow</th>
                  <th>Provider / Model</th>
                  <th>Status</th>
                  <th>E2E Latency</th>
                  <th>Tokens</th>
                  <th>Delivery</th>
                </tr>
              </thead>
              <tbody>
                {traces.slice(0, 10).map((t) => (
                  <tr
                    key={t.trace_id}
                    style={{ cursor: 'pointer' }}
                    onClick={() => onSelectTrace(t.trace_id)}
                  >
                    <td className="mono">{t.trace_id.slice(0, 12)}...</td>
                    <td>{t.workflow ?? t.name}</td>
                    <td>{t.provider ? `${t.provider} / ${t.model ?? '—'}` : '—'}</td>
                    <td>
                      <span className={`badge ${t.status === 'success' ? 'badge-ok' : 'badge-err'}`}>
                        {t.status}
                      </span>
                    </td>
                    <td>{t.duration_ms != null ? `${t.duration_ms} ms` : '—'}</td>
                    <td>{t.total_tokens != null ? t.total_tokens.toLocaleString() : 'unknown'}</td>
                    <td>
                      <span
                        className={`badge ${
                          t.delivery_status === 'confirmed_in_langfuse'
                            ? 'badge-ok'
                            : t.delivery_status === 'failed_delivery'
                              ? 'badge-err'
                              : 'badge-info'
                        }`}
                      >
                        {t.delivery_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
