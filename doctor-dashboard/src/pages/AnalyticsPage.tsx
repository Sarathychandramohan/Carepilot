import { useQuery } from '@tanstack/react-query';
import { Activity, CheckCircle2, Clock, FileCheck, ShieldAlert } from 'lucide-react';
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

export function AnalyticsPage() {
  const { data: summary, error, isLoading } = useQuery({
    queryKey: ['analytics', 'summary'],
    queryFn: () => apiClient.get<AnalyticsSummary>('/api/analytics/summary'),
    refetchInterval: 30_000,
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-text-navy">Analytics &amp; Evaluation</h1>
        <p className="text-sm text-text-muted">Live operational metrics from non-evaluation consultations</p>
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
      )}
    </div>
  );
}
