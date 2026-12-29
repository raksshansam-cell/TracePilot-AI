import { useState } from 'react';
import { CheckCircle2, ExternalLink, Search } from 'lucide-react';
import { api } from '../api';
import type { TraceRecord } from '../types';

interface Props {
  traces: TraceRecord[];
  selectedTrace: TraceRecord | null;
  onSelectTrace: (traceId: string) => void;
  onRefresh: () => void;
}

export function TraceExplorerTab({ traces, selectedTrace, onSelectTrace, onRefresh }: Props) {
  const [search, setSearch] = useState('');
  const [verifying, setVerifying] = useState(false);
  const [verifyMsg, setVerifyMsg] = useState<string | null>(null);

  const filtered = traces.filter((t) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      t.trace_id.toLowerCase().includes(q) ||
      (t.workflow ?? '').toLowerCase().includes(q) ||
      t.name.toLowerCase().includes(q) ||
      (t.session_id ?? '').toLowerCase().includes(q)
    );
  });

  const handleVerify = async (traceId: string) => {
    setVerifying(true);
    setVerifyMsg(null);
    try {
      const res = await api.verifyTrace(traceId);
      setVerifyMsg(
        res.verified
          ? `Confirmed in Langfuse (${res.delivery_status})`
          : `Not yet confirmed: ${res.detail ?? res.delivery_status}`,
      );
      onRefresh();
      onSelectTrace(traceId);
    } catch (err) {
      setVerifyMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setVerifying(false);
    }
  };

  const obsList = selectedTrace?.observations ?? [];
  const traceStartMs = selectedTrace ? new Date(selectedTrace.start_time).getTime() : 0;
  const totalDur = Math.max(1, selectedTrace?.duration_ms ?? 1);

  return (
    <div>
      <div className="header-row">
        <h2>Trace Explorer</h2>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Search size={15} />
          <input
            className="input"
            style={{ width: 260 }}
            placeholder="Search trace ID, workflow, session..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>

      <div className="explorer-grid">
        <div className="card">
          <div className="card-title">Traces ({filtered.length})</div>
          {filtered.length === 0 ? (
            <div className="empty-state">No matching traces found.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Status</th>
                    <th>Latency</th>
                    <th>Delivery</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((t) => (
                    <tr
                      key={t.trace_id}
                      onClick={() => onSelectTrace(t.trace_id)}
                      style={{
                        cursor: 'pointer',
                        background: selectedTrace?.trace_id === t.trace_id ? 'rgba(56,189,248,0.08)' : undefined,
                      }}
                    >
                      <td>
                        <div>{t.workflow ?? t.name}</div>
                        <div className="mono" style={{ color: 'var(--text-muted)' }}>{t.trace_id.slice(0, 12)}</div>
                      </td>
                      <td>
                        <span className={`badge ${t.status === 'success' ? 'badge-ok' : 'badge-err'}`}>
                          {t.status}
                        </span>
                      </td>
                      <td>{t.duration_ms != null ? `${t.duration_ms} ms` : '—'}</td>
                      <td><span className="badge badge-info">{t.delivery_status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Trace Detail &amp; Waterfall Timeline</div>
          {!selectedTrace ? (
            <div className="empty-state">Select a trace to inspect its span hierarchy, waterfall, and metadata.</div>
          ) : (
            <div style={{ display: 'grid', gap: 12 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <span className="mono">{selectedTrace.trace_id}</span>
                <button className="btn" onClick={() => handleVerify(selectedTrace.trace_id)} disabled={verifying}>
                  <CheckCircle2 size={14} /> {verifying ? 'Checking...' : 'Verify in Langfuse'}
                </button>
                {selectedTrace.langfuse_url && (
                  <a
                    href={selectedTrace.langfuse_url}
                    target="_blank"
                    rel="noreferrer"
                    className="btn"
                    style={{ textDecoration: 'none' }}
                  >
                    <ExternalLink size={13} /> Langfuse
                  </a>
                )}
              </div>
              {verifyMsg && <div className="kpi-sub">{verifyMsg}</div>}

              <div className="kpi-sub">
                Requested: {selectedTrace.requested_provider ?? selectedTrace.provider ?? '—'} | Actual:{' '}
                {selectedTrace.provider ?? '—'} / {selectedTrace.model ?? '—'} | Retries:{' '}
                {selectedTrace.retry_count} | Fallback: {selectedTrace.fallback_used ? 'Yes' : 'No'} | Prompt:{' '}
                {selectedTrace.prompt_name ? `${selectedTrace.prompt_name} v${selectedTrace.prompt_version}` : 'default'}
                {selectedTrace.is_fault_injection && (
                  <span className="badge badge-warn" style={{ marginLeft: 8 }}>Fault Injection</span>
                )}
              </div>

              <div>
                <div className="card-title">Hierarchical Spans &amp; Waterfall ({obsList.length})</div>
                {obsList.length === 0 ? (
                  <div className="kpi-sub">No child observations recorded.</div>
                ) : (
                  <div style={{ display: 'grid', gap: 8 }}>
                    {obsList.map((o) => {
                      const offsetMs = Math.max(0, new Date(o.start_time).getTime() - traceStartMs);
                      const leftPct = Math.min(90, (offsetMs / totalDur) * 100);
                      const widthPct = Math.max(3, Math.min(100 - leftPct, ((o.duration_ms ?? 1) / totalDur) * 100));
                      return (
                        <div key={o.observation_id} style={{ borderBottom: '1px solid var(--border)', paddingBottom: 6, minWidth: 0 }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6, fontSize: 12.5 }}>
                            <span style={{ wordBreak: 'break-word' }}>
                              {o.parent_observation_id ? '↳ ' : ''}
                              <strong>{o.name}</strong> <span className="badge badge-info">{o.obs_type}</span>
                            </span>
                            <span className="mono">
                              {o.duration_ms != null ? `${o.duration_ms} ms` : '—'}
                              {o.total_tokens != null ? ` · ${o.total_tokens} tok` : ''}
                            </span>
                          </div>
                          <div className="waterfall-track">
                            <div
                              className="waterfall-bar"
                              style={{
                                marginLeft: `${leftPct}%`,
                                width: `${widthPct}%`,
                                background: o.status === 'error' ? 'var(--danger)' : o.obs_type === 'retry' || o.obs_type === 'fallback' ? 'var(--warning)' : 'var(--accent)',
                              }}
                            />
                          </div>
                          {o.status_message && <div className="kpi-sub" style={{ color: 'var(--danger)' }}>{o.status_message}</div>}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div>
                <div className="card-title">Input / Output &amp; Metadata</div>
                <pre className="json-box">
                  {JSON.stringify(
                    {
                      input: selectedTrace.input,
                      output: selectedTrace.output,
                      error: selectedTrace.error_message,
                      metadata: selectedTrace.metadata,
                    },
                    null,
                    2,
                  )}
                </pre>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
