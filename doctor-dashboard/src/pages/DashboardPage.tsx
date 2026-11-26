import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Clock, AlertTriangle, ShieldAlert, FileCheck } from 'lucide-react';
import { consultationApi, QueueItemResponse, QueueStatsResponse } from '../services/api/consultationApi';

export function DashboardPage() {
  const navigate = useNavigate();
  const [stats, setStats] = useState<QueueStatsResponse | null>(null);
  const [queue, setQueue] = useState<QueueItemResponse[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const load = () => {
      Promise.all([consultationApi.getQueueStats(), consultationApi.getQueue(undefined, 5)])
        .then(([nextStats, nextQueue]) => { setStats(nextStats); setQueue(nextQueue); setError(null); })
        .catch(err => setError(err instanceof Error ? err.message : 'Dashboard unavailable'));
    };
    load();
    const interval = setInterval(load, 30_000);
    return () => clearInterval(interval);
  }, []);

  const cards = [
    ['Pending Reviews', stats?.total_pending, Clock],
    ['High Priority', stats?.high_priority, AlertTriangle],
    ['Red-Flag Overrides', stats?.red_flag_overrides, ShieldAlert],
    ['Drafts Available', stats?.has_draft, FileCheck],
  ] as const;
  return <div className="space-y-6">
    <h1 className="text-2xl font-bold text-text-navy">Overview</h1>
    {error && <div className="bg-red-50 border border-red-300 text-urgent rounded-lg p-3">Dashboard could not be loaded: {error}</div>}
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
      {cards.map(([label, value, Icon]) => <div key={label} className="bg-white p-6 rounded-lg border border-border-subtle"><div className="flex items-center"><Icon className="w-6 h-6 text-primary" /><div className="ml-4"><p className="text-sm text-text-muted">{label}</p><p className="text-2xl font-semibold text-text-navy">{value ?? '—'}</p></div></div></div>)}
    </div>
    <div className="bg-white rounded-lg border border-border-subtle">
      <div className="px-6 py-4 border-b border-border-subtle flex justify-between"><h2 className="font-semibold text-text-navy">Priority Queue</h2><button onClick={() => navigate('/reviews')} className="text-primary text-sm">View All</button></div>
      {queue.length === 0 ? <div className="p-6 text-center text-text-muted">{error ? 'Queue unavailable.' : 'No pending reviews.'}</div> : queue.map(item => <button key={item.id} onClick={() => navigate(`/reviews/${item.id}`)} className="w-full px-6 py-4 flex justify-between text-left border-b border-border-subtle hover:bg-gray-50">
        <div><span className="font-medium text-text-navy">{item.patient_name || `Patient ${item.patient_id}`}</span><p className="text-sm text-text-muted mt-1">{item.query_text}</p></div><span className="text-xs text-text-muted">{item.urgency_final?.toUpperCase()}</span>
      </button>)}
    </div>
  </div>;
}
