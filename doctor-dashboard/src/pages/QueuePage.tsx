import { useState, useEffect } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Search, AlertOctagon, Wifi, WifiOff, Loader2 } from 'lucide-react';
import { UrgencyLevel, ConsultationStatus, Consultation } from '../types';
import { consultationApi } from '../services/api/consultationApi';
import { API_BASE_URL, apiClient } from '../services/api/apiClient';

const STATUS_TO_BACKEND: Record<string, string> = {
  all: 'all',
  doctor_review: 'awaiting_doctor',
  approved: 'approved',
  delivered: 'delivered',
  rejected: 'rejected',
};

function mapBackendStatus(threadStatus?: string): ConsultationStatus {
  if (threadStatus === 'approved') return 'approved';
  if (threadStatus === 'delivered') return 'delivered';
  if (threadStatus === 'rejected') return 'rejected';
  return 'doctor_review';
}

export function QueuePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchTerm, setSearchTerm] = useState('');
  const [urgencyFilter, setUrgencyFilter] = useState<UrgencyLevel | 'all'>('all');
  const [statusFilter, setStatusFilter] = useState<ConsultationStatus | 'all'>('doctor_review');
  const [wsLive, setWsLive] = useState(false);

  const backendStatus = STATUS_TO_BACKEND[statusFilter] || 'awaiting_doctor';

  const { data: backendQueue = [], error, isFetching } = useQuery({
    queryKey: ['queue', backendStatus],
    queryFn: async () => {
      const items = await consultationApi.getQueue(undefined, 50, 0, backendStatus);
      const mapped: Consultation[] = items.map((r) => ({
        id: r.id,
        patientId: r.patient_id,
        patientName: r.patient_name || `Patient ${r.patient_id.slice(0, 8)}`,
        query: r.query_text,
        status: mapBackendStatus(r.thread_status),
        threadStatus: (r.thread_status || 'awaiting_doctor') as any,
        intent: r.intent as any,
        urgency: r.urgency_final,
        validationStatus: r.validation_status,
        faithfulnessScore: r.faithfulness_score,
        hasDraft: r.has_draft,
        isHighPriorityAlert: r.is_high_priority,
        isRedFlagOverride: r.is_red_flag_override,
        alertReason: r.alert_reason || undefined,
        turnCount: r.turn_count,
        messages: [{ id: 'm1', consultationId: r.id, role: 'patient', content: r.query_text, timestamp: r.created_at }],
        createdAt: r.created_at,
        updatedAt: r.updated_at || r.created_at,
      }));
      return mapped;
    },
    refetchInterval: 15_000,
  });

  useEffect(() => {
    let ws: WebSocket | null = null;
    let active = true;
    void (async () => {
      try {
        const { ticket } = await apiClient.post<{ ticket: string }>('/ws/queue/ticket');
        if (!active || !ticket) return;
        const wsBase = API_BASE_URL
          ? API_BASE_URL.replace(/^http/, 'ws')
          : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}`;
        ws = new WebSocket(`${wsBase}/ws/queue?ticket=${encodeURIComponent(ticket)}`);
        ws.onopen = () => setWsLive(true);
        ws.onclose = () => setWsLive(false);
        ws.onerror = () => setWsLive(false);
        ws.onmessage = () => {
          void queryClient.invalidateQueries({ queryKey: ['queue'] });
        };
      } catch {
        setWsLive(false);
      }
    })();

    return () => {
      active = false;
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    };
  }, [queryClient]);

  const loadError = error instanceof Error ? error.message : error ? 'Queue unavailable' : null;

  const highPriorityAlerts = backendQueue.filter(
    (c) => c.status === 'doctor_review' && (c.urgency === 'urgent' || c.isHighPriorityAlert || c.isRedFlagOverride)
  );

  const filtered = backendQueue
    .filter((c) => {
      const matchesSearch =
        c.patientName.toLowerCase().includes(searchTerm.toLowerCase()) ||
        c.query.toLowerCase().includes(searchTerm.toLowerCase());
      const matchesUrgency = urgencyFilter === 'all' || c.urgency === urgencyFilter;
      return matchesSearch && matchesUrgency;
    })
    .sort((a, b) => {
      const weights: Record<string, number> = { urgent: 3, soon: 2, routine: 1 };
      return (weights[b.urgency || 'routine'] || 0) - (weights[a.urgency || 'routine'] || 0);
    });

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold text-text-navy">Review Queue</h1>
          <p className="text-xs text-text-muted mt-0.5">
            Human-in-the-loop clinical triage and response sign-off
          </p>
        </div>
        <div className="flex items-center space-x-2">
          <span
            className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium border ${
              wsLive
                ? 'bg-green-50 text-success border-green-200'
                : 'bg-gray-50 text-text-muted border-border-subtle'
            }`}
          >
            {wsLive ? <Wifi className="w-3.5 h-3.5 mr-1.5" /> : <WifiOff className="w-3.5 h-3.5 mr-1.5" />}
            {wsLive ? 'Live WebSocket Sync' : 'Polling Mode'}
          </span>
          {isFetching && <span className="text-xs text-text-muted">Refreshing…</span>}
        </div>
      </div>

      {loadError && (
        <div className="bg-red-50 border border-red-300 text-urgent rounded-lg p-3 text-sm">
          Review queue could not be loaded: {loadError}
        </div>
      )}

      {highPriorityAlerts.length > 0 && (
        <div className="bg-red-50 border-2 border-red-500 rounded-lg p-4 flex items-start space-x-3 shadow-md">
          <div className="p-2 bg-red-100 text-urgent rounded-full shrink-0">
            <AlertOctagon className="w-6 h-6" />
          </div>
          <div className="flex-1">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-urgent uppercase tracking-wide flex items-center">
                High Priority Alert — Red-Flag / Urgent Triage ({highPriorityAlerts.length})
              </h2>
              <span className="text-[10px] bg-urgent text-white px-2 py-0.5 rounded font-bold uppercase">
                IMMEDIATE ACTION
              </span>
            </div>
            <div className="mt-2 space-y-1">
              {highPriorityAlerts.map((a) => (
                <div
                  key={a.id}
                  onClick={() => navigate(`/reviews/${a.id}`)}
                  className="text-xs font-semibold text-urgent hover:underline cursor-pointer flex items-center"
                >
                  • {a.patientName}: "{a.query}" ({a.alertReason || 'Acute symptom risk'})
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-col sm:flex-row gap-4">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-text-muted h-5 w-5" />
          <input
            type="text"
            placeholder="Search patient or query..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="pl-10 w-full rounded-md border-border-subtle shadow-sm focus:border-primary focus:ring-primary text-black py-2 px-3 border"
          />
        </div>
        <select
          value={urgencyFilter}
          onChange={(e) => setUrgencyFilter(e.target.value as any)}
          className="rounded-md border-border-subtle shadow-sm focus:border-primary focus:ring-primary text-black py-2 px-3 border"
        >
          <option value="all">All Urgencies</option>
          <option value="urgent">Urgent</option>
          <option value="soon">Soon</option>
          <option value="routine">Routine</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as any)}
          className="rounded-md border-border-subtle shadow-sm focus:border-primary focus:ring-primary text-black py-2 px-3 border"
        >
          <option value="doctor_review">Pending Review</option>
          <option value="approved">Approved (Unreleased)</option>
          <option value="delivered">Delivered to Patient</option>
          <option value="rejected">Rejected</option>
          <option value="all">All Statuses</option>
        </select>
      </div>

      <div className="bg-white shadow-sm rounded-lg border border-border-subtle overflow-x-auto w-full">
        {filtered.length === 0 ? (
          <div className="p-8 text-center text-text-muted">No consultations match this filter.</div>
        ) : (
          <table className="min-w-full divide-y divide-border-subtle">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-text-muted uppercase tracking-wider">Patient</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-text-muted uppercase tracking-wider">Query / Thread</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-text-muted uppercase tracking-wider">Urgency &amp; Gate</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-text-muted uppercase tracking-wider">Status</th>
                <th className="px-4 py-3 text-right text-xs font-medium text-text-muted uppercase tracking-wider">Action</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-border-subtle">
              {filtered.map((c) => {
                const isHigh = c.urgency === 'urgent' || c.isHighPriorityAlert || c.isRedFlagOverride;
                return (
                  <tr
                    key={c.id}
                    onClick={() => navigate(`/reviews/${c.id}`)}
                    className={`hover:bg-gray-50 cursor-pointer transition-colors ${
                      isHigh && c.status === 'doctor_review' ? 'bg-red-50/50 border-l-4 border-l-red-500 font-medium' : ''
                    }`}
                  >
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <div className="font-bold text-text-navy flex items-center">
                        {c.patientName}
                        {isHigh && <AlertOctagon className="w-4 h-4 text-urgent ml-1.5 shrink-0" />}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="text-sm text-text-navy truncate max-w-[200px] xl:max-w-xs">{c.query}</div>
                      {c.turnCount && c.turnCount > 1 && (
                        <span className="text-[10px] text-purple-700 font-bold bg-purple-100 px-1.5 py-0.5 rounded">
                          Multi-Turn Thread ({c.turnCount} turns)
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      <div className="flex flex-col items-start space-y-1">
                        <span
                          className={`text-xs px-2.5 py-1 rounded-full font-bold ${
                            c.urgency === 'urgent'
                              ? 'bg-red-100 text-urgent border border-urgent/30'
                              : c.urgency === 'soon'
                                ? 'bg-yellow-100 text-warning border border-warning/30'
                                : 'bg-blue-100 text-primary border border-primary/30'
                          }`}
                        >
                          {c.urgency?.toUpperCase()}
                        </span>
                        {c.isRedFlagOverride && (
                          <span className="text-[9px] font-bold text-urgent uppercase bg-red-100 px-1.5 py-0.5 rounded border border-red-200">
                            RED-FLAG OVERRIDE
                          </span>
                        )}
                        {c.validationStatus && (
                          <span className="text-[10px] text-text-muted font-mono">
                            gate: {c.validationStatus}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap">
                      {c.threadStatus === 'processing' ? (
                        <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 bg-blue-50 text-primary border border-blue-200 rounded-full font-semibold">
                          <Loader2 className="w-3 h-3 animate-spin" /> AI Drafting…
                        </span>
                      ) : (
                        <span className="text-xs px-2 py-1 bg-gray-100 rounded-full font-medium text-text-muted capitalize">
                          {String(c.threadStatus || c.status).replace(/_/g, ' ')}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 whitespace-nowrap text-right">
                      <button className="text-primary hover:text-blue-700 font-bold text-sm">
                        {c.status === 'doctor_review' ? 'Review' : 'Open'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
