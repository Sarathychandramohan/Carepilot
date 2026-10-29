import { BarChart2, ShieldAlert } from 'lucide-react';

export function AnalyticsPage() {
  return <div className="space-y-6">
    <div><h1 className="text-2xl font-bold text-text-navy">Analytics & Evaluation</h1><p className="text-sm text-text-muted">Operational and research metrics</p></div>
    <div className="bg-white p-10 rounded-xl border border-border-subtle text-center">
      <BarChart2 className="w-10 h-10 text-text-muted mx-auto" />
      <h2 className="font-bold text-text-navy mt-4">Verified analytics are unavailable</h2>
      <p className="text-sm text-text-muted mt-2 max-w-2xl mx-auto">This dashboard has no authorized analytics API. Hard-coded consultation counts, acceptance rates, classifier metrics, and confusion matrices are intentionally not displayed as live or verified results.</p>
      <div className="mt-5 inline-flex items-center text-xs text-warning bg-amber-50 border border-amber-200 rounded-lg p-3"><ShieldAlert className="w-4 h-4 mr-2" />Run and publish separately approved evaluations before presenting research claims here.</div>
    </div>
  </div>;
}
