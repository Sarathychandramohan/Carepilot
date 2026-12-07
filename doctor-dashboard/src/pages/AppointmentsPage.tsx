import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Calendar, Clock, XCircle, RefreshCw, CheckCircle2, XOctagon, Sparkles, Check, CalendarClock } from 'lucide-react';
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

function parseApiDate(raw: string): Date {
  const normalized = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : `${raw}Z`;
  return new Date(normalized);
}

function toLocalDatetimeInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function formatProposedTime(row: AppointmentRow): string {
  if (row.proposed_start_at) {
    try {
      return parseApiDate(row.proposed_start_at).toLocaleString([], {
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
  const queryClient = useQueryClient();
  const [editingRowId, setEditingRowId] = useState<string | null>(null);
  const [editDateValue, setEditDateValue] = useState<string>('');

  const { data: rows, error, isFetching, refetch } = useQuery({
    queryKey: ['appointments', 'mine'],
    queryFn: () => appointmentApi.listMine(),
  });

  const cancelMutation = useMutation({
    mutationFn: (appointmentId: string) => appointmentApi.cancel(appointmentId),
    onSuccess: (updated) => {
      queryClient.setQueryData<AppointmentRow[] | undefined>(['appointments', 'mine'], (current) =>
        current ? current.map((r) => (r.appointment_id === updated.appointment_id ? updated : r)) : current
      );
      toast.success('Recommendation cancelled');
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : 'Cancellation was not saved');
    },
  });

  const reviseMutation = useMutation({
    mutationFn: ({ appointmentId, accept, proposedIso }: { appointmentId: string; accept?: boolean; proposedIso?: string }) =>
      appointmentApi.revise(
        appointmentId,
        accept ? { accept_patient_suggestion: true } : { proposed_start_at: proposedIso },
      ),
    onSuccess: (updated, vars) => {
      queryClient.setQueryData<AppointmentRow[] | undefined>(['appointments', 'mine'], (current) =>
        current ? current.map((r) => (r.appointment_id === updated.appointment_id ? updated : r)) : current
      );
      setEditingRowId(null);
      setEditDateValue('');
      toast.success(
        vars.accept ? 'Patient suggested date accepted & confirmed' : 'Appointment time updated for patient confirmation',
      );
    },
    onError: (err) => {
      toast.error(err instanceof Error ? err.message : 'Revision could not be saved');
    },
  });

  const loadError = error instanceof Error ? error.message : error ? 'Appointment recommendations unavailable' : null;
  const cancellingId = cancelMutation.isPending ? cancelMutation.variables ?? null : null;
  const minNowLocal = toLocalDatetimeInputValue(new Date());

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-text-navy">Appointments &amp; Scheduling</h1>
          <p className="text-sm text-text-muted">
            Follow-up recommendations you proposed for consultations, with the patient's portal response.
          </p>
        </div>
        <button
          onClick={() => void refetch()}
          disabled={isFetching}
          className="px-3 py-2 bg-white border border-border-subtle rounded-md text-sm text-text-navy hover:bg-gray-50 flex items-center disabled:opacity-50"
        >
          <RefreshCw className={cn('w-4 h-4 mr-2', isFetching && 'animate-spin')} /> Refresh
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
            onClick={() => void refetch()}
            disabled={isFetching}
            className="mt-4 px-4 py-2 bg-primary text-white rounded-md text-sm font-bold disabled:opacity-50"
          >
            Try again
          </button>
        </div>
      )}

      {!loadError && rows === undefined && (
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
          {rows.map((row) => {
            const chip = STATUS_CHIP[row.status] ?? STATUS_CHIP.recommended;
            const cancellable = row.status === 'recommended' || row.status === 'patient_confirmed';
            return (
              <div key={row.appointment_id} className="bg-white border border-border-subtle rounded-xl p-5 space-y-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="space-y-1.5 min-w-0 flex-1">
                    <div className="flex items-center flex-wrap gap-2">
                      <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-bold uppercase', chip.className)}>
                        {chip.label}
                      </span>
                      {row.patient_name && (
                        <span className="text-xs font-semibold text-text-navy">
                          {row.patient_name}
                        </span>
                      )}
                      <span className="text-[11px] font-mono text-text-muted">
                        patient {row.patient_id.slice(0, 8)} · consultation {row.consultation_id.slice(0, 12)}…
                      </span>
                    </div>
                    <div className="text-sm text-text-navy flex items-center">
                      <Clock className="w-4 h-4 mr-2 text-text-muted shrink-0" />
                      <span className="font-medium">{formatProposedTime(row)}</span>
                    </div>
                    {row.ai_suggested_start_at && (
                      <p className="text-xs text-primary flex items-center gap-1">
                        <Sparkles className="w-3.5 h-3.5 shrink-0" />
                        AI initially suggested:{' '}
                        {parseApiDate(row.ai_suggested_start_at).toLocaleString([], {
                          dateStyle: 'medium',
                          timeStyle: 'short',
                        })}
                      </p>
                    )}
                    {row.patient_suggested_start_at && (
                      <div className="mt-2 p-3 rounded-lg bg-amber-50 border border-amber-200 space-y-2">
                        <p className="text-xs font-bold text-amber-900 flex items-center gap-1.5">
                          <CalendarClock className="w-4 h-4" />
                          Patient Suggested Alternative Date:{' '}
                          {parseApiDate(row.patient_suggested_start_at).toLocaleString([], {
                            dateStyle: 'medium',
                            timeStyle: 'short',
                          })}
                        </p>
                        {row.patient_response_note && (
                          <p className="text-xs text-amber-800 italic">Note: {row.patient_response_note}</p>
                        )}
                        {row.status === 'recommended' && (
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              disabled={reviseMutation.isPending}
                              onClick={() =>
                                reviseMutation.mutate({ appointmentId: row.appointment_id, accept: true })
                              }
                              className="px-3 py-1.5 bg-emerald-600 text-white rounded-md text-xs font-semibold hover:bg-emerald-700 flex items-center gap-1 disabled:opacity-50"
                            >
                              <Check className="w-3.5 h-3.5" /> Accept Patient Date
                            </button>
                            <button
                              type="button"
                              disabled={reviseMutation.isPending}
                              onClick={() => {
                                setEditingRowId(row.appointment_id);
                                const seed = row.patient_suggested_start_at || row.proposed_start_at;
                                setEditDateValue(
                                  seed ? toLocalDatetimeInputValue(parseApiDate(seed)) : minNowLocal,
                                );
                              }}
                              className="px-3 py-1.5 bg-white border border-amber-300 text-amber-900 rounded-md text-xs font-semibold hover:bg-amber-100"
                            >
                              Edit / Counter-Propose Time
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                    {editingRowId === row.appointment_id && (
                      <div className="mt-2 p-3 rounded-lg bg-slate-50 border border-border-subtle flex flex-wrap items-center gap-2">
                        <input
                          type="datetime-local"
                          min={minNowLocal}
                          value={editDateValue}
                          onChange={(e) => setEditDateValue(e.target.value)}
                          className="border border-border-subtle rounded-md px-2.5 py-1.5 text-xs text-text-navy bg-white"
                        />
                        <button
                          type="button"
                          disabled={!editDateValue || reviseMutation.isPending}
                          onClick={() =>
                            reviseMutation.mutate({
                              appointmentId: row.appointment_id,
                              proposedIso: new Date(editDateValue).toISOString(),
                            })
                          }
                          className="px-3 py-1.5 bg-primary text-white rounded-md text-xs font-semibold hover:bg-blue-700 disabled:opacity-50"
                        >
                          Save New Time
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingRowId(null)}
                          className="px-2.5 py-1.5 text-xs text-text-muted hover:text-text-navy"
                        >
                          Cancel
                        </button>
                      </div>
                    )}
                    {row.recommendation_note && (
                      <p className="text-sm text-text-muted">Reason: {row.recommendation_note}</p>
                    )}
                    {row.patient_response_note && !row.patient_suggested_start_at && (
                      <p className="text-xs text-text-muted italic">Patient note: {row.patient_response_note}</p>
                    )}
                  </div>

                  {cancellable ? (
                    <div className="flex flex-col gap-2 shrink-0">
                      {row.status === 'recommended' && editingRowId !== row.appointment_id && (
                        <button
                          type="button"
                          onClick={() => {
                            setEditingRowId(row.appointment_id);
                            setEditDateValue(
                              row.proposed_start_at
                                ? toLocalDatetimeInputValue(parseApiDate(row.proposed_start_at))
                                : minNowLocal,
                            );
                          }}
                          className="px-3 py-1.5 text-primary border border-primary/40 rounded-md hover:bg-blue-50 text-xs font-semibold flex items-center justify-center"
                        >
                          <CalendarClock className="w-3.5 h-3.5 mr-1.5" /> Edit time
                        </button>
                      )}
                      <button
                        onClick={() => cancelMutation.mutate(row.appointment_id)}
                        disabled={cancellingId !== null}
                        className="px-3 py-1.5 text-urgent border border-urgent rounded-md hover:bg-red-50 text-xs font-semibold flex items-center justify-center disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        <XCircle className="w-3.5 h-3.5 mr-1.5" /> Cancel proposal
                      </button>
                    </div>
                  ) : row.status === 'cancelled' ? (
                    <span title="This proposal was cancelled">
                      <CheckCircle2 className="w-5 h-5 text-text-muted shrink-0" />
                    </span>
                  ) : null}
                </div>
                <p className="text-[11px] text-text-muted">
                  Recommended {parseApiDate(row.recommended_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}
                  {row.patient_responded_at
                    ? ` · patient responded ${parseApiDate(row.patient_responded_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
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
