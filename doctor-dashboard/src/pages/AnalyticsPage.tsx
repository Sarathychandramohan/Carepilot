import { useQuery } from '@tanstack/react-query';
import { Activity, CheckCircle2, Clock, FileCheck, ShieldAlert } from 'lucide-react';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { apiClient } from '../services/api/apiClient';

interface AnalyticsSummary {
  total_consultations: number;
  awaiting_doctor: number;
  approved: number;
  delivered: number;
  rejected: number;
  approved_no_edit: number;
  edited: number;
  red_flag_overrides: number;
  manual_required: number;
  avg_faithfulness: number | null;
  avg_entailment: number | null;
  avg_latency_ms: number | null;
  avg_edit_weight: number | null;
}

interface EvalRunRow {
  id: number;
  run_name: string;
  ablation_arm: string | null;
  split: string | null;
  status: string;
  seed: number | null;
  kb_snapshot_id: string | null;
  started_at: string | null;
  finished_at: string | null;
}

interface NliCalibrationStatus {
  active_thresholds: Record<string, number>;
  source: string;
  calibrated_manifest_active: boolean;
  clinician_reviewed_samples: number;
  min_samples_required: number;
  min_kappa_required: number;
}

export function AnalyticsPage() {
  const { data: summary, error, isLoading } = useQuery({
    queryKey: ['analytics', 'summary'],
    queryFn: () => apiClient.get<AnalyticsSummary>('/api/analytics/summary'),
    refetchInterval: 30_000,
  });

  const { data: evalRuns = [] } = useQuery({
    queryKey: ['analytics', 'eval-runs'],
    queryFn: () => apiClient.get<EvalRunRow[]>('/api/analytics/eval-runs'),
    refetchInterval: 60_000,
  });

  const { data: nliCal } = useQuery({
    queryKey: ['analytics', 'nli-calibration'],
    queryFn: () => apiClient.get<NliCalibrationStatus>('/api/analytics/nli-calibration'),
    refetchInterval: 60_000,
  });

  const cards = summary
    ? [
        { label: 'Total Clinical Consultations', value: summary.total_consultations, icon: Activity },
        { label: 'Awaiting Doctor Review', value: summary.awaiting_doctor, icon: Clock },
        { label: 'Delivered to Patients', value: summary.delivered, icon: CheckCircle2 },
        { label: 'Red-Flag Overrides', value: summary.red_flag_overrides, icon: ShieldAlert },
        {
          label: 'Avg Citation Coverage',
          value: summary.avg_faithfulness !== null ? `${Math.round(summary.avg_faithfulness * 100)}%` : '—',
          icon: FileCheck,
        },
        {
          label: 'Avg NLI Entailment',
          value: summary.avg_entailment !== null ? summary.avg_entailment.toFixed(3) : '—',
          icon: FileCheck,
        },
        {
          label: 'Avg Generation Latency',
          value: summary.avg_latency_ms !== null ? `${Math.round(summary.avg_latency_ms)} ms` : '—',
          icon: Clock,
        },
        {
          label: 'Avg Clinician Edit Weight',
          value: summary.avg_edit_weight !== null ? summary.avg_edit_weight.toFixed(2) : '—',
          icon: Activity,
        },
      ]
    : [];

  const workflowData = summary
    ? [
        { stage: 'Awaiting', count: summary.awaiting_doctor },
        { stage: 'Approved', count: summary.approved },
        { stage: 'Delivered', count: summary.delivered },
        { stage: 'Rejected', count: summary.rejected },
        { stage: 'No-Edit', count: summary.approved_no_edit },
        { stage: 'Edited', count: summary.edited },
        { stage: 'Manual Gate', count: summary.manual_required },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-text-navy">Analytics &amp; Evaluation</h1>
        <p className="text-sm text-text-muted">Live operational metrics from non-evaluation consultations and recorded eval runs</p>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-300 text-urgent rounded-lg p-3 text-sm">
          Analytics could not be loaded: {error instanceof Error ? error.message : 'Analytics unavailable'}
        </div>
      )}

      {isLoading && !summary && (
        <div className="bg-white p-8 rounded-xl border border-border-subtle text-center text-text-muted">
          Loading live operational metrics…
        </div>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            {cards.map(({ label, value, icon: Icon }) => (
              <div key={label} className="bg-white p-5 rounded-xl border border-border-subtle">
                <div className="flex items-center">
                  <Icon className="w-5 h-5 text-primary shrink-0" />
                  <div className="ml-3">
                    <p className="text-xs text-text-muted">{label}</p>
                    <p className="text-xl font-bold text-text-navy mt-0.5">{value}</p>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="bg-white p-6 rounded-xl border border-border-subtle">
            <h2 className="text-base font-bold text-text-navy mb-4">Clinical Workflow &amp; HITL Distribution</h2>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={workflowData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="stage" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#2563EB" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      )}

      {nliCal && (
        <div className="bg-white p-5 rounded-xl border border-border-subtle">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <h2 className="text-base font-bold text-text-navy">NLI Gate Calibration Status</h2>
            <span className="px-2.5 py-1 rounded-full text-xs font-semibold bg-blue-50 text-primary border border-blue-200">
              Source: {nliCal.source}
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <div className="p-3 bg-gray-50 rounded-lg border border-border-subtle">
              <div className="text-text-muted">Reviewed Clinical Samples</div>
              <div className="text-base font-bold text-text-navy mt-0.5">
                {nliCal.clinician_reviewed_samples} / {nliCal.min_samples_required} required
              </div>
            </div>
            <div className="p-3 bg-gray-50 rounded-lg border border-border-subtle">
              <div className="text-text-muted">Minimum Agreement (Cohen&apos;s κ)</div>
              <div className="text-base font-bold text-text-navy mt-0.5">{nliCal.min_kappa_required}</div>
            </div>
            <div className="p-3 bg-gray-50 rounded-lg border border-border-subtle">
              <div className="text-text-muted">Active Thresholds</div>
              <div className="font-mono text-[11px] text-text-navy mt-0.5">
                {Object.entries(nliCal.active_thresholds)
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(' · ')}
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-border-subtle overflow-hidden">
        <div className="px-6 py-4 border-b border-border-subtle">
          <h2 className="text-base font-bold text-text-navy">Recent Recorded Evaluation Runs</h2>
        </div>
        {evalRuns.length === 0 ? (
          <div className="p-6 text-sm text-text-muted">No recorded evaluation runs found in eval_runs.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-border-subtle text-sm">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">ID</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Run Name</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Arm</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Split</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">Status</th>
                  <th className="px-4 py-2.5 text-left text-xs font-medium text-text-muted uppercase">KB Snapshot</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {evalRuns.map((run) => (
                  <tr key={run.id} className="hover:bg-gray-50">
                    <td className="px-4 py-2.5 font-mono text-xs">{run.id}</td>
                    <td className="px-4 py-2.5 font-medium text-text-navy">{run.run_name}</td>
                    <td className="px-4 py-2.5 text-xs">{run.ablation_arm || '—'}</td>
                    <td className="px-4 py-2.5 text-xs">{run.split || '—'}</td>
                    <td className="px-4 py-2.5">
                      <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-gray-100 text-text-navy">
                        {run.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs">{run.kb_snapshot_id || '—'}</td>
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
