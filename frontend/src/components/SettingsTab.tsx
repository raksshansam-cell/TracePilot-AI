import { useState } from 'react';
import { RefreshCw, Shield } from 'lucide-react';
import { api } from '../api';
import type { SettingsState } from '../types';

interface Props {
  settings: SettingsState | null;
  onRefresh: () => void;
}

export function SettingsTab({ settings, onRefresh }: Props) {
  const [saving, setSaving] = useState(false);
  const [flushing, setFlushing] = useState(false);

  if (!settings) {
    return <div className="empty-state">Loading settings...</div>;
  }

  const togglePrivacy = async (key: keyof SettingsState['privacy']) => {
    setSaving(true);
    try {
      await api.updatePrivacy({
        ...settings.privacy,
        [key]: !settings.privacy[key],
      });
      onRefresh();
    } finally {
      setSaving(false);
    }
  };

  const handleFlush = async () => {
    setFlushing(true);
    try {
      await api.flushTelemetry();
      onRefresh();
    } finally {
      setFlushing(false);
    }
  };

  return (
    <div>
      <div className="header-row">
        <h2>History &amp; Settings</h2>
        <button className="btn" onClick={onRefresh}>
          <RefreshCw size={14} /> Refresh Status
        </button>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title"><Shield size={14} /> Privacy &amp; Consent Controls</div>
          <div style={{ display: 'grid', gap: 12 }}>
            <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>External AI Provider Consent (Groq / Gemini)</span>
              <input
                type="checkbox"
                checked={settings.privacy.external_ai_consent}
                disabled={saving}
                onChange={() => togglePrivacy('external_ai_consent')}
              />
            </label>
            <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>External Langfuse Telemetry Consent</span>
              <input
                type="checkbox"
                checked={settings.privacy.external_langfuse_consent}
                disabled={saving}
                onChange={() => togglePrivacy('external_langfuse_consent')}
              />
            </label>
            <label style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>Metadata-Only Tracing (Default Redaction)</span>
              <input
                type="checkbox"
                checked={settings.privacy.metadata_only_tracing}
                disabled={saving}
                onChange={() => togglePrivacy('metadata_only_tracing')}
              />
            </label>
          </div>
        </div>

        <div className="card">
          <div className="card-title">Langfuse &amp; Telemetry Delivery Status</div>
          <div style={{ display: 'grid', gap: 8, fontSize: 13.5 }}>
            <div>Base URL: <span className="mono">{settings.langfuse.base_url}</span></div>
            <div>
              Status:{' '}
              <span className={`badge ${settings.langfuse.authenticated ? 'badge-ok' : 'badge-warn'}`}>
                {settings.langfuse.authenticated ? 'Authenticated' : settings.langfuse.detail ?? 'Disconnected'}
              </span>
            </div>
            <div className="kpi-sub">
              Confirmed: {settings.telemetry_queue.confirmed_in_langfuse} | Exported: {settings.telemetry_queue.exported} |
              Pending: {settings.telemetry_queue.pending} | Failed: {settings.telemetry_queue.failed_delivery}
            </div>
            <button className="btn btn-primary" onClick={handleFlush} disabled={flushing} style={{ width: 'fit-content' }}>
              {flushing ? 'Flushing & Verifying...' : 'Flush & Verify Telemetry Queue'}
            </button>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-title">AI Provider Connectivity</div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Provider</th>
                <th>Default Model</th>
                <th>Key Configured</th>
                <th>Reachable</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {settings.providers.map((p) => (
                <tr key={p.provider}>
                  <td>{p.provider}</td>
                  <td className="mono">{p.model}</td>
                  <td>{p.configured ? 'Yes' : 'No'}</td>
                  <td>
                    <span className={`badge ${p.reachable ? 'badge-ok' : 'badge-warn'}`}>
                      {p.reachable ? 'Reachable' : 'Unavailable'}
                    </span>
                  </td>
                  <td>{p.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
