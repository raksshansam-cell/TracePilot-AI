import { useState } from 'react';
import { FlaskConical, Play } from 'lucide-react';
import { api } from '../api';
import type { EvalRun } from '../types';

interface Props {
  runs: EvalRun[];
  onRefresh: () => void;
}

export function EvaluationsTab({ runs, onRefresh }: Props) {
  const [provider, setProvider] = useState('groq');
  const [limit, setLimit] = useState(5);
  const [running, setRunning] = useState(false);
  const [selectedRun, setSelectedRun] = useState<EvalRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await api.runEvaluation({
        name: `Benchmark (${provider})`,
        provider,
        limit,
      });
      setSelectedRun(res);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  const handleCompareProviders = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await api.compareProviders({
        name: 'Groq vs Gemini Benchmark',
        limit,
      });
      setSelectedRun(res.groq);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  const loadRunDetail = async (runId: string) => {
    const detail = await api.getEvalRun(runId);
    setSelectedRun(detail);
  };

  return (
    <div>
      <div className="header-row">
        <h2>Evaluation Lab</h2>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <select className="select" style={{ width: 140 }} value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="groq">Groq</option>
            <option value="gemini">Gemini</option>
          </select>
          <select className="select" style={{ width: 130 }} value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
            <option value={5}>5 Tasks</option>
            <option value={10}>10 Tasks</option>
            <option value={20}>All 20 Tasks</option>
          </select>
          <button className="btn btn-primary" onClick={handleRun} disabled={running}>
            <Play size={14} /> {running ? 'Running...' : 'Run Benchmark'}
          </button>
          <button className="btn" onClick={handleCompareProviders} disabled={running}>
            <FlaskConical size={14} /> Compare Groq vs Gemini
          </button>
        </div>
      </div>

      {error && <div className="badge badge-err" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Evaluation Runs ({runs.length})</div>
          {runs.length === 0 ? (
            <div className="empty-state">No evaluation runs recorded yet.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Provider</th>
                    <th>Pass Rate</th>
                    <th>Avg Latency</th>
                    <th>Est. Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((r) => (
                    <tr key={r.run_id} style={{ cursor: 'pointer' }} onClick={() => loadRunDetail(r.run_id)}>
                      <td>{r.name}</td>
                      <td>{r.provider} / {r.model}</td>
                      <td>
                        <span className="badge badge-info">
                          {r.success_rate != null ? `${(r.success_rate * 100).toFixed(1)}%` : '—'}
                        </span>
                      </td>
                      <td>{r.avg_latency_ms != null ? `${r.avg_latency_ms} ms` : '—'}</td>
                      <td>{r.estimated_cost_usd != null ? `$${r.estimated_cost_usd.toFixed(5)}` : 'unknown'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Per-Task Deterministic Results</div>
          {!selectedRun || !selectedRun.results ? (
            <div className="empty-state">Select an evaluation run to inspect per-question deterministic scores.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Task</th>
                    <th>Category</th>
                    <th>Passed</th>
                    <th>Scores</th>
                    <th>Latency</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedRun.results.map((res) => (
                    <tr key={res.id}>
                      <td className="mono">{res.task_id}</td>
                      <td>{res.category}</td>
                      <td>
                        <span className={`badge ${res.passed ? 'badge-ok' : 'badge-err'}`}>
                          {res.passed ? 'PASS' : 'FAIL'}
                        </span>
                      </td>
                      <td className="mono">{JSON.stringify(res.deterministic_scores)}</td>
                      <td>{res.latency_ms != null ? `${res.latency_ms} ms` : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
