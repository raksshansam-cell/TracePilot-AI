import { useState } from 'react';
import { GitCompare, Plus } from 'lucide-react';
import { api } from '../api';
import type { PromptRecord } from '../types';

interface Props {
  prompts: PromptRecord[];
  onRefresh: () => void;
}

export function PromptsTab({ prompts, onRefresh }: Props) {
  const [name, setName] = useState('support-agent-system');
  const [promptText, setPromptText] = useState('');
  const [commitMsg, setCommitMsg] = useState('');
  const [saving, setSaving] = useState(false);
  const [compareResult, setCompareResult] = useState<{
    name: string;
    version_a: PromptRecord;
    version_b: PromptRecord;
    char_delta: number;
  } | null>(null);

  const handleCreate = async () => {
    if (!name.trim() || !promptText.trim()) return;
    setSaving(true);
    try {
      await api.createPrompt({
        name: name.trim(),
        prompt_text: promptText,
        commit_message: commitMsg || undefined,
        labels: ['production'],
      });
      setPromptText('');
      setCommitMsg('');
      onRefresh();
    } finally {
      setSaving(false);
    }
  };

  const handleCompareLatest = async (promptName: string) => {
    const versions = prompts.filter((p) => p.name === promptName).sort((a, b) => b.version - a.version);
    if (versions.length < 2) return;
    const res = await api.comparePrompts(promptName, versions[1].version, versions[0].version);
    setCompareResult(res);
  };

  const uniqueNames = Array.from(new Set(prompts.map((p) => p.name)));

  return (
    <div>
      <div className="header-row">
        <h2>Prompt Management</h2>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Create / Update Prompt Version</div>
          <div style={{ display: 'grid', gap: 10 }}>
            <input className="input" placeholder="Prompt name" value={name} onChange={(e) => setName(e.target.value)} />
            <textarea
              className="textarea"
              placeholder="Enter prompt template text..."
              value={promptText}
              onChange={(e) => setPromptText(e.target.value)}
            />
            <input
              className="input"
              placeholder="Commit message (optional)"
              value={commitMsg}
              onChange={(e) => setCommitMsg(e.target.value)}
            />
            <button className="btn btn-primary" onClick={handleCreate} disabled={saving || !promptText.trim()}>
              <Plus size={14} /> {saving ? 'Saving...' : 'Create Prompt Version'}
            </button>
          </div>
        </div>

        <div className="card">
          <div className="card-title">Version Comparison</div>
          {!compareResult ? (
            <div className="empty-state">
              Select &ldquo;Compare Latest 2&rdquo; on any prompt with at least 2 versions to view a side-by-side comparison.
            </div>
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              <div className="kpi-sub">
                {compareResult.name}: v{compareResult.version_a.version} vs v{compareResult.version_b.version} (char delta:{' '}
                {compareResult.char_delta})
              </div>
              <pre className="json-box">{`v${compareResult.version_a.version}: ${compareResult.version_a.prompt_text}\n\n---\n\nv${compareResult.version_b.version}: ${compareResult.version_b.prompt_text}`}</pre>
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-title">Prompt Version History ({prompts.length})</div>
        <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
          {uniqueNames.map((n) => {
            const count = prompts.filter((p) => p.name === n).length;
            return (
              <button key={n} className="btn" disabled={count < 2} onClick={() => handleCompareLatest(n)}>
                <GitCompare size={13} /> Compare Latest 2: {n} ({count}v)
              </button>
            );
          })}
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Version</th>
                <th>Sync Status</th>
                <th>Commit Message</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {prompts.map((p) => (
                <tr key={p.id}>
                  <td className="mono">{p.name}</td>
                  <td>v{p.version}</td>
                  <td>
                    <span className={`badge ${p.sync_status === 'langfuse_synced' ? 'badge-ok' : 'badge-warn'}`}>
                      {p.sync_status}
                    </span>
                  </td>
                  <td>{p.commit_message ?? '—'}</td>
                  <td>{p.created_at.slice(0, 19).replace('T', ' ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
