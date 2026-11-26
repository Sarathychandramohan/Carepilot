import { useQuery } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { consultationApi } from '../services/api/consultationApi';

export function NotificationsPage() {
  const navigate = useNavigate();
  const { data: alerts = [], error, isLoading } = useQuery({
    queryKey: ['doctor', 'alerts'],
    queryFn: () => consultationApi.getDoctorAlerts(),
    refetchInterval: 10_000,
  });

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold text-text-navy">Priority Alerts</h1>
      {error && (
        <div className="bg-red-50 border border-red-300 text-urgent rounded-lg p-3">
          {error instanceof Error ? error.message : 'Alerts unavailable'}
        </div>
      )}
      {!error && !isLoading && alerts.length === 0 && (
        <div className="p-12 text-center bg-white rounded-lg border border-border-subtle text-text-muted">
          No current priority alerts.
        </div>
      )}
      {alerts.map((alert) => (
        <button
          key={alert.id}
          onClick={() => navigate(`/reviews/${alert.consultationId}`)}
          className="w-full p-4 flex items-start text-left bg-white rounded-lg border border-border-subtle hover:bg-gray-50"
        >
          <AlertTriangle className="w-5 h-5 text-urgent mr-3" />
          <div>
            <div className="font-bold text-text-navy">{alert.patientName || `Patient ${alert.patientId}`}</div>
            <p className="text-sm text-text-muted mt-1">{alert.alertReason}</p>
            <p className="text-xs text-text-muted mt-2">{new Date(alert.createdAt).toLocaleString()}</p>
          </div>
        </button>
      ))}
    </div>
  );
}
