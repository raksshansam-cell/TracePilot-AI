import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  BarChart3,
  Bell,
  Coins,
  FileText,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  PlayCircle,
  Settings,
} from 'lucide-react';
import { api } from './api';
import { AlertsTab } from './components/AlertsTab';
import { CostsTab } from './components/CostsTab';
import { EvaluationsTab } from './components/EvaluationsTab';
import { OverviewTab } from './components/OverviewTab';
import { PerformanceTab } from './components/PerformanceTab';
import { PromptsTab } from './components/PromptsTab';
import { SettingsTab } from './components/SettingsTab';
import { TraceExplorerTab } from './components/TraceExplorerTab';
import { WorkspaceTab } from './components/WorkspaceTab';
import type {
  AlertItem,
  AlertRule,
  AnalyticsSummary,
  EvalRun,
  PricingEntry,
  PromptRecord,
  SettingsState,
  TabId,
  TraceRecord,
} from './types';

const NAV_ITEMS: Array<{ id: TabId; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'workspace', label: 'AI Workspace', icon: PlayCircle },
  { id: 'traces', label: 'Trace Explorer', icon: GitBranch },
  { id: 'performance', label: 'Performance', icon: BarChart3 },
  { id: 'costs', label: 'Token & Cost', icon: Coins },
  { id: 'prompts', label: 'Prompts', icon: FileText },
  { id: 'evaluations', label: 'Evaluation Lab', icon: FlaskConical },
  { id: 'alerts', label: 'Alert Center', icon: Bell },
  { id: 'settings', label: 'History & Settings', icon: Settings },
];

export function App() {
  const [tab, setTab] = useState<TabId>('overview');
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null);
  const [traces, setTraces] = useState<TraceRecord[]>([]);
  const [selectedTrace, setSelectedTrace] = useState<TraceRecord | null>(null);
  const [pricing, setPricing] = useState<PricingEntry[]>([]);
  const [prompts, setPrompts] = useState<PromptRecord[]>([]);
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [settings, setSettings] = useState<SettingsState | null>(null);
  const [providerFilter, setProviderFilter] = useState('');
  const [workflowFilter, setWorkflowFilter] = useState('');

  const refreshAll = useCallback(async () => {
    const params: Record<string, string> = {};
    if (providerFilter) params.provider = providerFilter;
    if (workflowFilter) params.workflow = workflowFilter;

    try {
      const [an, tr, pr, pm, ev, al, st] = await Promise.all([
        api.getAnalytics(params),
        api.listTraces({ limit: '100' }),
        api.listPricing(),
        api.listPrompts(),
        api.listEvalRuns(),
        api.listAlerts(),
        api.getSettings(),
      ]);
      setAnalytics(an);
      setTraces(tr.traces);
      setPricing(pr.pricing);
      setPrompts(pm.prompts);
      setEvalRuns(ev.runs);
      setAlerts(al.alerts);
      setRules(al.rules);
      setSettings(st);
    } catch {
      // Backend might still be starting during initial mount
    }
  }, [providerFilter, workflowFilter]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const handleSelectTrace = async (traceId: string) => {
    const detail = await api.getTrace(traceId);
    setSelectedTrace(detail);
    setTab('traces');
  };

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <Activity size={22} color="#38bdf8" />
          <div>
            <h1>TracePilot AI</h1>
            <span>LLMOps &amp; Observability</span>
          </div>
        </div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              className={`nav-btn ${tab === item.id ? 'active' : ''}`}
              onClick={() => setTab(item.id)}
            >
              <Icon size={16} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </aside>

      <main className="main">
        {tab === 'overview' && (
          <OverviewTab analytics={analytics} traces={traces} onSelectTrace={handleSelectTrace} />
        )}
        {tab === 'workspace' && (
          <WorkspaceTab
            prompts={prompts}
            onExecuted={(trace) => {
              setSelectedTrace(trace);
              void refreshAll();
            }}
          />
        )}
        {tab === 'traces' && (
          <TraceExplorerTab
            traces={traces}
            selectedTrace={selectedTrace}
            onSelectTrace={handleSelectTrace}
            onRefresh={() => void refreshAll()}
          />
        )}
        {tab === 'performance' && (
          <PerformanceTab
            analytics={analytics}
            providerFilter={providerFilter}
            workflowFilter={workflowFilter}
            onFilterChange={(p, w) => {
              setProviderFilter(p);
              setWorkflowFilter(w);
            }}
          />
        )}
        {tab === 'costs' && (
          <CostsTab analytics={analytics} pricing={pricing} onRefresh={() => void refreshAll()} />
        )}
        {tab === 'prompts' && <PromptsTab prompts={prompts} onRefresh={() => void refreshAll()} />}
        {tab === 'evaluations' && (
          <EvaluationsTab runs={evalRuns} onRefresh={() => void refreshAll()} />
        )}
        {tab === 'alerts' && (
          <AlertsTab alerts={alerts} rules={rules} onRefresh={() => void refreshAll()} />
        )}
        {tab === 'settings' && (
          <SettingsTab settings={settings} onRefresh={() => void refreshAll()} />
        )}
      </main>
    </div>
  );
}
export default App;
