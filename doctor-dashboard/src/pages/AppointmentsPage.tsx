import { useCallback, useEffect, useState } from 'react';
import { Calendar, Clock, XCircle, RefreshCw, CheckCircle2, XOctagon } from 'lucide-react';
import toast from 'react-hot-toast';
import { appointmentApi, AppointmentRow, AppointmentStatus } from '../services/api/appointmentApi';
import { cn } from '../utils/cn';

/**
 * Clinician view of appointment recommendations.
 * A 'patient_confirmed' row means the patient confirmed inside the CarePilot
 * portal; it is NOT a booking with any external clinic or calendar. The
 * follow-up window is clinician free text and is never rendered as a date.
 */

const STATUS_CHIP: Record<AppointmentStatus, { label: string; className: string }> = {
  recommended: { label: 'Proposed — awaiting patient reply', className: 'bg-blue-100 text-primary' },
  patient_confirmed: { label: 'Confirmed in CarePilot portal', className: 'bg-green-100 text-success' },
  patient_declined: { label: 'Declined by patient', className: 'bg-red-100 text-urgent' },
  cancelled: { label: 'Cancelled by clinician', className: 'bg-gray-200 text-text-navy' },
};

function formatProposedTime(row: AppointmentRow): string {
  if (row.proposed_start_at) {
    try {
      // The stored instant is timezone-aware; the portal renders it in the
      // viewer's local wall-clock time.
      return new Date(row.proposed_start_at).toLocaleString([], {
        dateStyle: 'medium',
        timeStyle: 'short',
      });
    } catch {
      return 'Proposed time could not be parsed';
    }
  }
  if (row.follow_up_window) {
    return `Window suggested by clinician: ${row.follow_up_window}`;
  }
  return 'No proposed time or window was recorded';
}

export function AppointmentsPage() {
  const [rows, setRows] = useState<AppointmentRow[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [cancellingId, setCancellingId] = useState<string | null>(null);

  const loadRows = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await appointmentApi.listMine();
      setRows(data);
    } catch (err) {
      setRows(null);
      setLoadError(err instanceof Error ? err.message : 'Appointment recommendations unavailable');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRows();
  }, [loadRows]);

  const handleCancel = async (appointmentId: string) => {
    if (cancellingId) return;
    setCancellingId(appointmentId);
    try {
      const updated = await appointmentApi.cancel(appointmentId);
      setRows(current =>
        current ? current.map(r => (r.appointment_id === updated.appointment_id ? updated : r)) : current,
      );
      toast.success('Recommendation cancelled');
    } catch (err) {
      // 409/403 carry the honest backend reason in the error message.
      toast.error(err instanceof Error ? err.message : 'Cancellation was not saved');
    } finally {
      setCancellingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-text-navy">Appointments & Scheduling</h1>
          <p className="text-sm text-text-muted">
            Follow-up recommendations you proposed for consultations, with the patient's portal response.
          </p>
        </div>
        <button
          onClick={() => void loadRows()}
          disabled={isLoading}
          className="px-3 py-2 bg-white border border-border-subtle rounded-md text-sm text-text-navy hover:bg-gray-50 flex items-center disabled:opacity-50"
        >
          <RefreshCw className={cn('w-4 h-4 mr-2', isLoading && 'animate-spin')} /> Refresh
        </button>
      </div>

      <div className="bg-white border border-border-subtle rounded-xl px-4 py-3 text-xs text-text-muted">
        A patient reply that says "Confirmed" records an intention inside CarePilot's portal.
        CarePilot does not book times with a clinic calendar or any external scheduling system.
      </div>

      {loadError && (
        <div className="bg-white border border-urgent/30 p-8 rounded-xl text-center">
          <XOctagon className="w-10 h-10 text-urgent mx-auto" />
          <h2 className="font-bold text-text-navy mt-4">Appointment recommendations unavailable</h2>
          <p className="text-sm text-text-muted mt-2 max-w-xl mx-auto">{loadError}</p>
          <button
            onClick={() => void loadRows()}
            disabled={isLoading}
            className="mt-4 px-4 py-2 bg-primary text-white rounded-md text-sm font-bold disabled:opacity-50"
          >
            Try again
          </button>
        </div>
      )}

      {!loadError && rows === null && (
        <div className="bg-white p-10 rounded-xl border border-border-subtle text-center">
          <Calendar className="w-10 h-10 text-text-muted mx-auto animate-pulse" />
          <p className="text-sm text-text-muted mt-3">Loading your appointment recommendations…</p>
        </div>
      )}

      {!loadError && rows && rows.length === 0 && (
        <div className="bg-white p-10 rounded-xl border border-border-subtle text-center">
          <Calendar className="w-10 h-10 text-text-muted mx-auto" />
          <h2 className="font-bold text-text-navy mt-4">No appointment recommendations yet</h2>
          <p className="text-sm text-text-muted mt-2 max-w-xl mx-auto">
            No recommendation rows are stored for you. Propose a follow-up from an approved
            consultation's review page; the proposal then appears here for the patient to confirm
            or decline in their portal.
          </p>
        </div>
      )}

      {rows && rows.length > 0 && (
        <div className="space-y-4">
          {rows.map(row => {
            const chip = STATUS_CHIP[row.status] ?? STATUS_CHIP.recommended;
            const cancellable = row.status === 'recommended' || row.status === 'patient_confirmed';
            return (
              <div key={row.appointment_id} className="bg-white border border-border-subtle rounded-xl p-5 space-y-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center flex-wrap gap-2">
                      <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-bold uppercase', chip.className)}>
                        {chip.label}
                      </span>
                      <span className="text-[11px] font-mono text-text-muted">consultation {row.consultation_id.slice(0, 12)}…</span>
                    </div>
                    <div className="text-sm text-text-navy flex items-center">
                      <Clock className="w-4 h-4 mr-2 text-text-muted shrink-0" />
                      <span>{formatProposedTime(row)}</span>
                    </div>
                    {row.recommendation_note && (
                      <p className="text-sm text-text-muted">Reason: {row.recommendation_note}</p>
                    )}
                    {row.patient_response_note && (
                      <p className="text-xs text-text-muted italic">Patient note: {row.patient_response_note}</p>
                    )}
                  </div>

                  {cancellable ? (
                    <button
                      onClick={() => void handleCancel(row.appointment_id)}
                      disabled={cancellingId !== null}
                      className="shrink-0 px-3 py-2 text-urgent border border-urgent rounded-md hover:bg-red-50 text-sm font-semibold flex items-center disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <XCircle className="w-4 h-4 mr-2" /> Cancel proposal
                    </button>
                  ) : row.status === 'cancelled' ? (
                    <span title="This proposal was cancelled">
                      <CheckCircle2 className="w-5 h-5 text-text-muted shrink-0" />
                    </span>
                  ) : null}
                </div>
                <p className="text-[11px] text-text-muted">
                  Recommended {new Date(row.recommended_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}
                  {row.patient_responded_at
                    ? ` · patient responded ${new Date(row.patient_responded_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
                    : ''}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
