import { useState } from 'react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../api';
import type { AnalyticsSummary, PricingEntry } from '../types';

interface Props {
  analytics: AnalyticsSummary | null;
  pricing: PricingEntry[];
  onRefresh: () => void;
}

export function CostsTab({ analytics, pricing, onRefresh }: Props) {
  const [modelId, setModelId] = useState('openai/gpt-oss-20b');
  const [provider, setProvider] = useState('groq');
  const [inPrice, setInPrice] = useState('0.075');
  const [outPrice, setOutPrice] = useState('0.30');
  const [source, setSource] = useState('Configurable local registry');
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.upsertPricing({
        model_id: modelId,
        provider,
        input_price_per_1m: Number(inPrice),
        output_price_per_1m: Number(outPrice),
        currency: 'USD',
        pricing_date: new Date().toISOString().slice(0, 10),
        pricing_source: source,
      });
      onRefresh();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div className="header-row">
        <h2>Token &amp; Cost Analytics</h2>
        <span className="badge badge-warn">All costs are estimates, not provider invoices</span>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="card-title">Input Tokens</div>
          <p className="kpi-val">{(analytics?.tokens.input_tokens ?? 0).toLocaleString()}</p>
        </div>
        <div className="card">
          <div className="card-title">Output Tokens</div>
          <p className="kpi-val">{(analytics?.tokens.output_tokens ?? 0).toLocaleString()}</p>
        </div>
        <div className="card">
          <div className="card-title">Reasoning / Cached</div>
          <p className="kpi-val">{(analytics?.tokens.reasoning_tokens ?? 0).toLocaleString()}</p>
          <p className="kpi-sub">Cached: {(analytics?.tokens.cached_tokens ?? 0).toLocaleString()}</p>
        </div>
        <div className="card">
          <div className="card-title">Estimated Total Cost</div>
          <p className="kpi-val">${(analytics?.estimated_cost_usd ?? 0).toFixed(5)}</p>
          <p className="kpi-sub">Known cost traces: {analytics?.known_cost_traces ?? 0}</p>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Provider / Model Breakdown</div>
          {!analytics || analytics.by_provider_model.length === 0 ? (
            <div className="empty-state">No token usage recorded yet.</div>
          ) : (
            <div style={{ width: '100%', height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={analytics.by_provider_model}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#222e44" />
                  <XAxis dataKey="model" stroke="#94a3b8" fontSize={11} />
                  <YAxis stroke="#94a3b8" fontSize={11} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="input_tokens" fill="#38bdf8" name="Input Tokens" />
                  <Bar dataKey="output_tokens" fill="#22c55e" name="Output Tokens" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Configurable Pricing Registry (USD / 1M Tokens)</div>
          <div className="table-wrap" style={{ marginBottom: 14 }}>
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Input</th>
                  <th>Output</th>
                  <th>Status</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {pricing.map((p) => (
                  <tr key={p.model_id}>
                    <td className="mono">{p.model_id}</td>
                    <td>${p.input_price_per_1m}</td>
                    <td>${p.output_price_per_1m}</td>
                    <td>
                      <span className={`badge ${p.pricing_verified ? 'badge-ok' : 'badge-warn'}`}>
                        {p.pricing_verified ? 'Verified' : 'Illustrative'}
                      </span>
                    </td>
                    <td>{p.pricing_date}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <input className="input" placeholder="Model ID" value={modelId} onChange={(e) => setModelId(e.target.value)} />
            <input className="input" placeholder="Provider" value={provider} onChange={(e) => setProvider(e.target.value)} />
            <input className="input" placeholder="Input $/1M" value={inPrice} onChange={(e) => setInPrice(e.target.value)} />
            <input className="input" placeholder="Output $/1M" value={outPrice} onChange={(e) => setOutPrice(e.target.value)} />
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
            <input className="input" placeholder="Pricing source" value={source} onChange={(e) => setSource(e.target.value)} />
            <button className="btn btn-primary" onClick={handleSave} disabled={saving}>
              {saving ? 'Saving...' : 'Save Rate'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
