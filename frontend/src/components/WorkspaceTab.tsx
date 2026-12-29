import { useState } from 'react';
import { ExternalLink, Play } from 'lucide-react';
import { api } from '../api';
import type { PromptRecord, TraceRecord } from '../types';

interface Props {
  prompts: PromptRecord[];
  onExecuted: (trace: TraceRecord) => void;
}

const DEFAULT_QUERIES: Record<string, string> = {
  support_agent: 'I was charged twice on my monthly plan 5 days ago and used 400 requests. Can I get a refund?',
  research_agent: 'How does Northstar Telemetry batch OpenTelemetry spans and what is the average ingestion lag?',
  ops_analysis_agent: 'Summarize current operational reliability, error rate, and estimated cost across regions.',
};

export function WorkspaceTab({ prompts, onExecuted }: Props) {
  const [workflow, setWorkflow] = useState('support_agent');
  const [provider, setProvider] = useState('groq');
  const [promptName, setPromptName] = useState('');
  const [query, setQuery] = useState(DEFAULT_QUERIES.support_agent);
  const [sessionId, setSessionId] = useState('demo-session-1');
  const [allowFallback, setAllowFallback] = useState(true);
  const [simulateFailure, setSimulateFailure] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastOutput, setLastOutput] = useState<{ trace: TraceRecord; result: Record<string, unknown> } | null>(null);

  const uniquePromptNames = Array.from(new Set(prompts.map((p) => p.name)));

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const selectedPrompt = promptName ? prompts.find((p) => p.name === promptName) : undefined;
      const res = await api.runWorkflow({
        workflow,
        query,
        provider,
        session_id: sessionId || undefined,
        prompt_name: selectedPrompt?.name,
        prompt_version: selectedPrompt?.version,
        allow_fallback: allowFallback,
        simulate_failure: simulateFailure,
      });
      setLastOutput(res);
      if (res.trace) {
        onExecuted(res.trace);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div>
      <div className="header-row">
        <h2>AI Workspace</h2>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Execute Instrumented LangGraph Workflow</div>
          <div style={{ display: 'grid', gap: 12 }}>
            <div>
              <label className="kpi-sub">Workflow</label>
              <select
                className="select"
                value={workflow}
                onChange={(e) => {
                  const wf = e.target.value;
                  setWorkflow(wf);
                  setQuery(DEFAULT_QUERIES[wf] ?? '');
                }}
              >
                <option value="support_agent">Workflow A — Customer Support Agent</option>
                <option value="research_agent">Workflow B — Research &amp; Knowledge Agent</option>
                <option value="ops_analysis_agent">Workflow C — Operational Analysis Agent</option>
              </select>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <div>
                <label className="kpi-sub">Primary Provider</label>
                <select className="select" value={provider} onChange={(e) => setProvider(e.target.value)}>
                  <option value="groq">Groq (openai/gpt-oss-20b)</option>
                  <option value="gemini">Gemini (gemini-3.5-flash-lite)</option>
                </select>
              </div>
              <div>
                <label className="kpi-sub">Prompt Template (Optional)</label>
                <select className="select" value={promptName} onChange={(e) => setPromptName(e.target.value)}>
                  <option value="">Default workflow prompt</option>
                  {uniquePromptNames.map((n) => (
                    <option key={n} value={n}>{n}</option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="kpi-sub">Session ID</label>
              <input className="input" value={sessionId} onChange={(e) => setSessionId(e.target.value)} />
            </div>

            <div>
              <label className="kpi-sub">Input Query</label>
              <textarea className="textarea" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>

            <div style={{ display: 'flex', gap: 16, fontSize: 13 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input type="checkbox" checked={allowFallback} onChange={(e) => setAllowFallback(e.target.checked)} />
                Allow automatic fallback
              </label>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input type="checkbox" checked={simulateFailure} onChange={(e) => setSimulateFailure(e.target.checked)} />
                Fault-injection test (simulate primary failure)
              </label>
            </div>

            <button className="btn btn-primary" onClick={handleRun} disabled={running || !query.trim()}>
              <Play size={14} /> {running ? 'Running LangGraph...' : 'Run Workflow'}
            </button>

            {error && <div className="badge badge-err">{error}</div>}
          </div>
        </div>

        <div className="card">
          <div className="card-title">Execution Result &amp; Trace Link</div>
          {!lastOutput ? (
            <div className="empty-state">Execute a workflow to inspect structured output and Langfuse trace metadata.</div>
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <span className={`badge ${lastOutput.trace?.status === 'success' ? 'badge-ok' : 'badge-err'}`}>
                  {lastOutput.trace?.status}
                </span>
                <span className="badge badge-info">{lastOutput.trace?.delivery_status}</span>
                {lastOutput.trace?.duration_ms != null && (
                  <span className="kpi-sub">{lastOutput.trace.duration_ms} ms</span>
                )}
                {lastOutput.trace?.langfuse_url && (
                  <a
                    href={lastOutput.trace.langfuse_url}
                    target="_blank"
                    rel="noreferrer"
                    className="btn"
                    style={{ marginLeft: 'auto', textDecoration: 'none' }}
                  >
                    <ExternalLink size={13} /> Open in Langfuse
                  </a>
                )}
              </div>
              <div className="mono">Trace ID: {lastOutput.trace?.trace_id}</div>
              <pre className="json-box">{JSON.stringify(lastOutput.result, null, 2)}</pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
