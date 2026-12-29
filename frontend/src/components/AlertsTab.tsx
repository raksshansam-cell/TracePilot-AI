import { Bell, Check } from 'lucide-react';
import { api } from '../api';
import type { AlertItem, AlertRule } from '../types';

interface Props {
  alerts: AlertItem[];
  rules: AlertRule[];
  onRefresh: () => void;
}

export function AlertsTab({ alerts, rules, onRefresh }: Props) {
  const handleEvaluate = async () => {
    await api.evaluateAlerts();
    onRefresh();
  };

  const handleAck = async (alertId: string) => {
    await api.acknowledgeAlert(alertId);
    onRefresh();
  };

  return (
    <div>
      <div className="header-row">
        <h2>Alert Center</h2>
        <button className="btn btn-primary" onClick={handleEvaluate}>
          <Bell size={14} /> Evaluate Rules Now
        </button>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-title">Alerts ({alerts.length})</div>
          {alerts.length === 0 ? (
            <div className="empty-state">No alerts triggered. All monitored thresholds are within limits.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Severity</th>
                    <th>Message</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {alerts.map((a) => (
                    <tr key={a.alert_id}>
                      <td>
                        <span className={`badge ${a.severity === 'critical' ? 'badge-err' : 'badge-warn'}`}>
                          {a.severity}
                        </span>
                      </td>
                      <td>
                        <div>{a.message}</div>
                        <div className="kpi-sub">{a.created_at.slice(0, 19).replace('T', ' ')}</div>
                      </td>
                      <td>
                        <span className={`badge ${a.status === 'active' ? 'badge-err' : 'badge-ok'}`}>
                          {a.status}
                        </span>
                      </td>
                      <td>
                        {a.status === 'active' && (
                          <button className="btn" onClick={() => handleAck(a.alert_id)}>
                            <Check size={13} /> Acknowledge
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Configured Monitoring Rules</div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Rule</th>
                  <th>Metric</th>
                  <th>Threshold</th>
                  <th>Severity</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.rule_id}>
                    <td>{r.name}</td>
                    <td className="mono">{r.metric}</td>
                    <td>{r.comparison} {r.threshold}</td>
                    <td><span className="badge badge-info">{r.severity}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
