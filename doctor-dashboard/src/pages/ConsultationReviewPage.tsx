import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { consultationApi, BackendConsultationDetail } from '../services/api/consultationApi';
import { patientApi, PatientEhrData, PatientDocumentItem } from '../services/api/patientApi';
import { appointmentApi, AppointmentRow, AppointmentStatus, AppointmentRecommendationPayload, AppointmentSuggestion } from '../services/api/appointmentApi';
import { useAuthStore } from '../services/authStore';
import { Dialog } from '@headlessui/react';
import { ExternalLink, AlertCircle, FileText, CheckCircle2, ChevronLeft, Pencil, Sparkles, RotateCcw, ShieldAlert, Cpu, Clock, Download, CalendarClock, Check } from 'lucide-react';
import toast from 'react-hot-toast';
import { cn } from '../utils/cn';
import { ConditionsPanel } from '../components/ConditionsPanel';

const EDIT_CATEGORY_OPTIONS = [
  { id: 'factual_correction', label: 'Factual Correction (EHR/Lab)', weight: 2 },
  { id: 'missing_ehr_fact', label: 'Missing EHR Fact Added', weight: 2 },
  { id: 'wrong_ehr_fact', label: 'Wrong EHR Fact Removed', weight: 3 },
  { id: 'unsupported_medical_claim', label: 'Unsupported Medical Claim Fix', weight: 3 },
  { id: 'citation_error', label: 'Citation / Attribution Fix', weight: 2 },
  { id: 'urgency_correction', label: 'Urgency Tier Adjustment', weight: 3 },
  { id: 'missing_caution', label: 'Missing Caution / Red Flag Added', weight: 2 },
  { id: 'tone_change', label: 'Tone / Empathy Adjustment', weight: 1 },
  { id: 'unnecessary_content', label: 'Removed Unnecessary Content', weight: 1 },
  { id: 'retrieval_error', label: 'Retrieval Error Corrected', weight: 2 },
  { id: 'no_change', label: 'No Change (Accepted AI Text)', weight: 0 },
  { id: 'other', label: 'Other Modification', weight: 1 },
];

/** Approved-v1 wording; 'patient_confirmed' is portal-only truth. */
const APPOINTMENT_STATUS_CHIP: Record<AppointmentStatus, { label: string; className: string }> = {
  recommended: { label: 'Proposed — awaiting patient reply', className: 'bg-blue-100 text-primary' },
  patient_confirmed: { label: 'Confirmed in CarePilot portal', className: 'bg-green-100 text-success' },
  patient_declined: { label: 'Declined by patient', className: 'bg-red-100 text-urgent' },
  cancelled: { label: 'Cancelled by clinician', className: 'bg-gray-200 text-text-navy' },
};

function formatAppointmentTime(row: AppointmentRow): string {
  if (row.proposed_start_at) {
    try {
      return new Date(row.proposed_start_at).toLocaleString([], {
        dateStyle: 'medium',
        timeStyle: 'short',
      });
    } catch {
      return 'Proposed time could not be parsed';
    }
  }
  if (row.follow_up_window) return `Clinician-suggested window: ${row.follow_up_window}`;
  return 'No proposed time or window was recorded';
}

export function ConsultationReviewPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const clinician = useAuthStore(state => state.user);

  const [draftContent, setDraftContent] = useState('');
  const [isEditing, setIsEditing] = useState(false);
  const [isApproveOpen, setIsApproveOpen] = useState(false);
  const [isRejectOpen, setIsRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState('factual_correction');
  const [backendConsultation, setBackendConsultation] = useState<BackendConsultationDetail | null>(null);
  const [threadMessages, setThreadMessages] = useState<Array<{ id: string; role: 'patient' | 'doctor'; content: string; timestamp: string }>>([]);
  const [reviewStartTime] = useState(Date.now());
  const [selectedCategories, setSelectedCategories] = useState<Record<string, boolean>>({ no_change: true });
  const [patientEhr, setPatientEhr] = useState<PatientEhrData | null>(null);
  const [patientDocs, setPatientDocs] = useState<PatientDocumentItem[]>([]);
  const [claimJudgments, setClaimJudgments] = useState<Record<number, 'supported' | 'partially_supported' | 'unsupported'>>({});
  const [openedSources, setOpenedSources] = useState<string[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Appointment recommendation workflow (authorized v1): one recommendation
  // per consultation; the patient confirms/declines in their portal. A
  // 'patient_confirmed' row means confirmed INSIDE CarePilot's portal — it is
  // never a booking with an external clinic, calendar, or scheduling system.
  const [appointment, setAppointment] = useState<AppointmentRow | null>(null);
  const [appointmentState, setAppointmentState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [appointmentError, setAppointmentError] = useState<string | null>(null);
  const [isApptDialogOpen, setIsApptDialogOpen] = useState(false);
  const [apptProposedAt, setApptProposedAt] = useState('');
  const [aiSuggestedAt, setAiSuggestedAt] = useState<string | null>(null);
  const [aiSuggestionMeta, setAiSuggestionMeta] = useState<AppointmentSuggestion | null>(null);
  const [isLoadingSuggestion, setIsLoadingSuggestion] = useState(false);
  const [apptWindow, setApptWindow] = useState('');
  const [apptNote, setApptNote] = useState('');
  const [isApptSubmitting, setIsApptSubmitting] = useState(false);
  const [isEditingApptTime, setIsEditingApptTime] = useState(false);
  const [revisedApptAt, setRevisedApptAt] = useState('');
  const [showAllLabs, setShowAllLabs] = useState(false);

  useEffect(() => {
    const pid = backendConsultation?.patient_id;
    if (pid) {
      patientApi.getPatientEhr(pid)
        .then(data => setPatientEhr(data))
        .catch(err => setLoadError(err instanceof Error ? err.message : 'Patient EHR unavailable'));
      patientApi.listDocuments(pid)
        .then(setPatientDocs)
        .catch(() => setPatientDocs([]));
    }
  }, [backendConsultation?.patient_id]);
  
  const loadConsultationData = useCallback(async () => {
    if (!id) return;
    try {
      const [data, thread] = await Promise.all([
        consultationApi.getConsultation(id),
        consultationApi.getConversationThread(id).catch(() => null),
      ]);
      setBackendConsultation(data);
      if (thread?.messages?.length) {
        setThreadMessages(thread.messages);
      }
      const isFollowUpTurn =
        (thread?.messages?.length ?? 0) > 1 &&
        thread?.messages?.[thread.messages.length - 1]?.role === 'patient';
      if (data.thread_status === 'processing') {
        setDraftContent('');
      } else if (isFollowUpTurn && !data.final_response) {
        setDraftContent('');
        setIsEditing(true);
      } else if (data.ai_draft?.sentences && data.ai_draft.sentences.length > 0) {
        setDraftContent(data.ai_draft.sentences.map(s => s.text).join(' '));
      } else if (data.final_response) {
        setDraftContent(data.final_response);
      } else if (data.validation_status === 'manual_required') {
        setDraftContent('');
        setIsEditing(true);
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Consultation unavailable');
    }
  }, [id]);

  useEffect(() => {
    void loadConsultationData();
  }, [loadConsultationData]);

  useEffect(() => {
    if (backendConsultation?.thread_status !== 'processing') return;
    const timer = setInterval(() => {
      void loadConsultationData();
    }, 2500);
    return () => clearInterval(timer);
  }, [backendConsultation?.thread_status, loadConsultationData]);

  // Principal-scoped load of this consultation's recommendation: the backend
  // returns only rows the signed-in clinician recommended themselves.
  const loadAppointment = useCallback(async () => {
    if (!backendConsultation) return;
    setAppointmentState('loading');
    try {
      const rows = await appointmentApi.listMine();
      setAppointment(rows.find(r => r.consultation_id === backendConsultation.id) ?? null);
      setAppointmentError(null);
      setAppointmentState('ready');
    } catch (err) {
      setAppointmentError(err instanceof Error ? err.message : 'Appointment recommendation status unavailable');
      setAppointmentState('error');
    }
  }, [backendConsultation?.id]);

  useEffect(() => {
    void loadAppointment();
  }, [loadAppointment]);

  if (loadError) {
    return <div className="p-8 text-center"><h2 className="text-xl font-bold text-urgent">Clinical record unavailable</h2><p className="text-sm text-text-muted mt-2">{loadError}</p></div>;
  }

  if (!backendConsultation || !patientEhr) {
    return (
      <div className="p-8 text-center">
        <h2 className="text-xl font-bold text-text-navy mb-2">Loading authorized clinical record…</h2>
        <button onClick={() => navigate('/reviews')} className="px-4 py-2 bg-primary text-white rounded-md text-sm font-bold">
          Back to Review Queue
        </button>
      </div>
    );
  }

  const effectiveConsultation = {
    id: backendConsultation!.id,
    patientId: backendConsultation!.patient_id,
    patientName: `${patientEhr.firstName} ${patientEhr.lastName}`,
    query: backendConsultation!.query_text,
    status: (backendConsultation.thread_status === 'rejected' ? 'rejected' :
      ['approved', 'delivered'].includes(backendConsultation.thread_status) ? 'approved' : 'doctor_review') as 'doctor_review' | 'approved' | 'rejected',
    threadStatus: backendConsultation!.thread_status as any,
    urgency: backendConsultation!.urgency_final,
    intent: backendConsultation!.intent as any,
    messages: threadMessages.length > 0
      ? threadMessages.map(m => ({ ...m, consultationId: backendConsultation!.id }))
      : [{ id: 'm1', consultationId: backendConsultation!.id, role: 'patient' as const, content: backendConsultation!.query_text, timestamp: backendConsultation!.created_at }],
    createdAt: backendConsultation!.created_at,
    updatedAt: backendConsultation!.created_at,
    aiDraft: backendConsultation!.ai_draft?.sentences ? {
      content: backendConsultation!.ai_draft.sentences.map(s => s.text).join(' '),
      generatedAt: backendConsultation!.created_at,
      citations: (backendConsultation!.kb_chunks || []).map(c => ({
        id: c.chunk_id,
        title: c.title || c.doc_id,
        source: c.source_name,
        sourceType: 'medical_knowledge',
        url: c.source_url,
        excerpt: c.text,
      }))
    } : undefined
  };

  const effectivePatient = {
    id: patientEhr.id,
    firstName: patientEhr.firstName,
    lastName: patientEhr.lastName,
    age: patientEhr.age,
    gender: patientEhr.gender,
    dateOfBirth: patientEhr.dateOfBirth,
    conditions: patientEhr.conditions,
    medications: patientEhr.medications,
    labResults: patientEhr.labResults,
    allergies: patientEhr.allergies,
    pendingConsultationCount: 1
  };

  const isManualRequired = backendConsultation.validation_status === 'manual_required';
  const isPendingReview = backendConsultation.thread_status === 'awaiting_doctor' && !backendConsultation.doctor_action;
  const originalDraftText = backendConsultation.ai_draft?.sentences?.map(s => s.text).join(' ') || '';
  const isEdited = draftContent.trim() !== originalDraftText.trim();

  // D7 eligibility gate (approved design): recommendations require a
  // clinician-approved thread (doctor_action 'approved'/'edited') and must
  // never enter routine scheduling for red-flag overrides or urgent cases.
  const isAppointmentEligible =
    ['approved', 'delivered'].includes(backendConsultation.thread_status) &&
    ['approved', 'edited'].includes(backendConsultation.doctor_action ?? '') &&
    !backendConsultation.is_red_flag_override &&
    backendConsultation.urgency_final !== 'urgent';

  const parseApiDate = (raw: string): Date => {
    const normalized = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : `${raw}Z`;
    return new Date(normalized);
  };

  const toLocalDatetimeInput = (date: Date): string => {
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  };

  const apptHasAnyTimeInput = Boolean(apptProposedAt) || apptWindow.trim().length > 0;
  const minNowLocal = toLocalDatetimeInput(new Date());

  const openAppointmentDialog = async () => {
    setApptProposedAt('');
    setAiSuggestedAt(null);
    setAiSuggestionMeta(null);
    setApptWindow('');
    setApptNote('');
    setIsApptDialogOpen(true);
    if (!backendConsultation) return;
    setIsLoadingSuggestion(true);
    try {
      const suggestion = await appointmentApi.getSuggestion(backendConsultation.id);
      setAiSuggestionMeta(suggestion);
      setAiSuggestedAt(suggestion.suggested_start_at);
      setApptProposedAt(toLocalDatetimeInput(parseApiDate(suggestion.suggested_start_at)));
      setApptWindow(suggestion.follow_up_window);
    } catch {
      // Clinician can still enter date/window manually if suggestion is unavailable
    } finally {
      setIsLoadingSuggestion(false);
    }
  };

  const handleCreateAppointment = async () => {
    if (isApptSubmitting) return;
    const window = apptWindow.trim();
    if (!apptProposedAt && !window) return;
    if (apptProposedAt && new Date(apptProposedAt).getTime() < Date.now() - 5 * 60 * 1000) {
      toast.error('Please select a current or future appointment date/time.');
      return;
    }
    setIsApptSubmitting(true);
    try {
      // datetime-local gives the viewer's wall-clock time; toISOString sends
      // the absolute instant (backend TIMESTAMPTZ) — no timezone is invented.
      const payload: AppointmentRecommendationPayload = {};
      if (apptProposedAt) payload.proposed_start_at = new Date(apptProposedAt).toISOString();
      if (aiSuggestedAt) payload.ai_suggested_start_at = aiSuggestedAt;
      if (window) payload.follow_up_window = window;
      if (apptNote.trim()) payload.recommendation_note = apptNote.trim();
      const created = await appointmentApi.recommendForConsultation(backendConsultation!.id, payload);
      setAppointment(created);
      setAppointmentState('ready');
      setAppointmentError(null);
      setIsApptDialogOpen(false);
      toast.success('Follow-up recommendation saved. The patient will see it in their portal.');
    } catch (err) {
      // 409 (duplicate) / 409 (guard) / 403 keep the honest backend message.
      toast.error(err instanceof Error ? err.message : 'The recommendation was not saved');
    } finally {
      setIsApptSubmitting(false);
    }
  };

  const handleAcceptPatientSuggestedDate = async () => {
    if (!appointment || isApptSubmitting) return;
    setIsApptSubmitting(true);
    try {
      const updated = await appointmentApi.revise(appointment.appointment_id, {
        accept_patient_suggestion: true,
      });
      setAppointment(updated);
      setIsEditingApptTime(false);
      toast.success('Patient suggested date accepted & confirmed');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not accept patient date');
    } finally {
      setIsApptSubmitting(false);
    }
  };

  const handleReviseAppointmentTime = async () => {
    if (!appointment || !revisedApptAt || isApptSubmitting) return;
    if (new Date(revisedApptAt).getTime() < Date.now() - 5 * 60 * 1000) {
      toast.error('Please pick a current or future date/time.');
      return;
    }
    setIsApptSubmitting(true);
    try {
      const updated = await appointmentApi.revise(appointment.appointment_id, {
        proposed_start_at: new Date(revisedApptAt).toISOString(),
      });
      setAppointment(updated);
      setIsEditingApptTime(false);
      setRevisedApptAt('');
      toast.success('Appointment time updated for patient confirmation');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Time revision was not saved');
    } finally {
      setIsApptSubmitting(false);
    }
  };

  const handleCancelAppointment = async () => {
    if (!appointment || isApptSubmitting) return;
    setIsApptSubmitting(true);
    try {
      const updated = await appointmentApi.cancel(appointment.appointment_id);
      setAppointment(updated);
      toast.success('Recommendation cancelled');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Cancellation was not saved');
    } finally {
      setIsApptSubmitting(false);
    }
  };

  const handleApprove = async (isNext: boolean) => {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      const durationSeconds = Math.max(1, Math.round((Date.now() - reviewStartTime) / 1000));
      const catsPayload: Record<string, number> = {};
      EDIT_CATEGORY_OPTIONS.forEach(c => {
        catsPayload[c.id] = selectedCategories[c.id] ? 1 : 0;
      });

      if (!Object.values(catsPayload).some(v => v === 1)) {
        catsPayload[isEdited ? 'factual_correction' : 'no_change'] = 1;
      }

      let savedReview;
      try {
        const claimSupportPayload = Object.entries(claimJudgments).map(([idx, judgment]) => ({
          sentence_index: Number(idx),
          judgment,
        }));
        savedReview = await consultationApi.submitReview(id!, {
          doctor_action: isEdited ? 'edited' : 'approved',
          final_response: draftContent,
          edit_categories: catsPayload,
          doctor_review_seconds: durationSeconds,
          opened_sources: openedSources,
          claim_support_judgments: claimSupportPayload.length > 0 ? claimSupportPayload : undefined,
        });
      } catch (apiErr) {
        toast.error(apiErr instanceof Error ? apiErr.message : 'Review was not saved');
        return;
      }

      setBackendConsultation(current => current ? {
        ...current,
        thread_status: savedReview.thread_status,
        doctor_action: savedReview.doctor_action,
        final_response: savedReview.final_response,
        approval_version: savedReview.approval_version ?? current.approval_version,
      } : current);
      try {
        const released = await consultationApi.deliverConsultation(id!, savedReview.approval_version);
        setBackendConsultation(current => current ? {
          ...current,
          thread_status: released.thread_status,
          delivered_at: released.delivered_at,
          approval_version: released.approval_version ?? current.approval_version,
        } : current);
        void queryClient.invalidateQueries({ queryKey: ['queue'] });
      } catch (apiErr) {
        toast.error(`Review was saved, but the response was not released: ${apiErr instanceof Error ? apiErr.message : 'delivery unavailable'}`);
        return;
      }

      toast.success('Response approved and released in the patient portal');

      if (isNext) {
        navigate('/reviews');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReleaseApproved = async () => {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      const released = await consultationApi.deliverConsultation(id!, backendConsultation?.approval_version);
      setBackendConsultation(current => current ? {
        ...current,
        thread_status: released.thread_status,
        delivered_at: released.delivered_at,
        approval_version: released.approval_version ?? current.approval_version,
      } : current);
      void queryClient.invalidateQueries({ queryKey: ['queue'] });
      toast.success('Approved response released in the patient portal');
      navigate('/reviews');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Response was not released');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReopenForRevision = async () => {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      const reopened = await consultationApi.reopenConsultation(id!);
      setBackendConsultation(current => current ? {
        ...current,
        thread_status: reopened.thread_status,
        doctor_action: undefined,
        approval_version: reopened.approval_version,
      } : current);
      setIsEditing(true);
      void queryClient.invalidateQueries({ queryKey: ['queue'] });
      toast.success('Prior approval invalidated — edit and re-approve before release');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not reopen consultation');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleReject = async () => {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      await consultationApi.submitReview(id!, {
        doctor_action: 'rejected',
        reject_reason: rejectReason,
      });
    } catch (apiErr) {
      toast.error(apiErr instanceof Error ? apiErr.message : 'Rejection was not saved');
      return;
    } finally {
      setIsSubmitting(false);
    }

    toast.success('Consultation rejection saved');
    navigate('/reviews');
  };

  return (
    <div className="h-[calc(100vh-4rem)] flex flex-col overflow-hidden -m-6 bg-bg-app">
      {/* Sticky Header */}
      <div className="bg-white border-b border-border-subtle p-4 flex items-center justify-between shrink-0">
        <div className="flex items-center space-x-4">
          <button onClick={() => navigate('/reviews')} className="text-text-muted hover:text-text-navy flex items-center">
            <ChevronLeft className="w-5 h-5 mr-1" /> Back to Queue
          </button>
          <div className="h-6 w-px bg-border-subtle" />
          <h1 className="text-lg font-bold text-text-navy flex items-center">
            Reviewing Consultation: {effectiveConsultation.id}
            <span className={cn(
              "ml-3 px-2.5 py-0.5 rounded-full text-xs font-medium uppercase",
              effectiveConsultation.urgency === 'urgent' ? "bg-red-100 text-urgent" :
              effectiveConsultation.urgency === 'soon' ? "bg-yellow-100 text-warning" : "bg-blue-100 text-primary"
            )}>
              {effectiveConsultation.urgency}
            </span>
          </h1>
        </div>
        <div className="text-sm text-text-muted flex items-center">
          <FileText className="w-4 h-4 mr-2" />
          Intent: {effectiveConsultation.intent?.replace('_', ' ') || 'General Query'}
        </div>
      </div>

      {/* 3-Column Layout */}
      <div className="flex-1 grid grid-cols-[330px_1fr_360px] overflow-hidden">
        
        {/* Column 1: Patient Context */}
        <div className="bg-white border-r border-border-subtle overflow-y-auto p-5">
          <div className="flex justify-between items-start mb-6">
            <div>
              <h2 className="text-xl font-bold text-text-navy">{effectivePatient.firstName} {effectivePatient.lastName}</h2>
              <p className="text-sm text-text-muted">{effectivePatient.age ?? 'Age unavailable'} • {effectivePatient.gender || 'Gender unavailable'} • ID: {effectivePatient.id}</p>
            </div>
            <Link to={`/patients/${effectivePatient.id}`} className="text-primary hover:text-blue-700">
              <ExternalLink className="w-5 h-5" />
            </Link>
          </div>

          <div className="mb-6">
            <ConditionsPanel conditions={effectivePatient.conditions} compact />
          </div>

          <div className="mb-6">
            <h3 className="text-sm font-semibold text-text-muted uppercase mb-2">Medications</h3>
            <ul className="space-y-1">
              {(() => {
                const seen = new Set<string>();
                const sortedMeds = [...effectivePatient.medications].sort(
                  (a, b) => Number(Boolean(b.active)) - Number(Boolean(a.active))
                );
                const uniqueMeds = sortedMeds.filter(m => {
                  const key = (m.name || '').trim().toLowerCase();
                  if (!key || seen.has(key)) return false;
                  seen.add(key);
                  return true;
                });
                if (uniqueMeds.length === 0) {
                  return <li className="text-xs text-text-muted">No medication records returned; medication status is unavailable.</li>;
                }
                return uniqueMeds.map(m => (
                  <li key={m.id} className="text-sm text-text-navy bg-gray-50 px-2.5 py-1.5 rounded flex items-start justify-between gap-2">
                    <span>{m.name || 'Name unavailable'}</span>
                    <span className={`text-[10px] px-1.5 py-0.5 rounded font-semibold shrink-0 ${m.active ? 'bg-green-100 text-success' : 'bg-gray-200 text-text-muted'}`}>
                      {m.active ? 'Active' : 'Past'}
                    </span>
                  </li>
                ));
              })()}
            </ul>
          </div>

          <div>
            {(() => {
              const nonClinicalRe = /PRAPARE|DALY|QOLS|QALY|Housing status|Employment status|Preferred language|Primary insurance|Education|Transportation|Stress level|Hispanic or Latino|Race|Address|total income/i;
              const seenLabs = new Set<string>();
              const uniqueLabs = effectivePatient.labResults.filter(lab => {
                const key = (lab.testName || '').trim().toLowerCase();
                if (!key || seenLabs.has(key)) return false;
                seenLabs.add(key);
                return true;
              });
              const clinicalLabs = uniqueLabs.filter(lab => !nonClinicalRe.test(lab.testName || ''));
              const displaySource = clinicalLabs.length > 0 ? clinicalLabs : uniqueLabs;
              const visibleLabs = showAllLabs ? displaySource : displaySource.slice(0, 8);
              return (
                <>
                  <div className="flex items-center justify-between mb-2">
                    <h3 className="text-sm font-semibold text-text-muted uppercase">
                      Recent Labs &amp; Vitals ({displaySource.length})
                    </h3>
                    {displaySource.length > 8 && (
                      <button
                        type="button"
                        onClick={() => setShowAllLabs(prev => !prev)}
                        className="text-xs font-semibold text-primary hover:underline"
                      >
                        {showAllLabs ? 'Show top 8' : `Show all (${displaySource.length})`}
                      </button>
                    )}
                  </div>
                  {visibleLabs.length > 0 ? (
                    <div className="space-y-2.5">
                      {visibleLabs.map(lab => (
                        <div key={lab.id} className="p-3 border border-border-subtle rounded-md bg-white">
                          <div className="flex justify-between items-center mb-1 gap-2">
                            <span className="text-sm font-medium text-text-navy truncate">{lab.testName}</span>
                            <span className="text-xs text-text-muted shrink-0">{lab.date || 'Date unavailable'}</span>
                          </div>
                          <div className="flex items-baseline justify-between">
                            <div className="flex items-baseline space-x-2">
                              <span className={cn("text-base font-bold", lab.isOutOfRange ? "text-urgent" : "text-text-navy")}>
                                {lab.value} {lab.unit}
                              </span>
                              {lab.referenceMin != null && lab.referenceMax != null && (
                                <span className="text-[11px] text-text-muted font-mono">
                                  [{lab.referenceMin}-{lab.referenceMax}]
                                </span>
                              )}
                            </div>
                            {lab.isOutOfRange === true && (
                              <span className="text-[10px] bg-red-100 text-urgent px-1.5 py-0.5 rounded font-bold uppercase">
                                Abnormal
                              </span>
                            )}
                            {lab.isOutOfRange == null && <span className="text-[10px] text-text-muted">Flag unavailable</span>}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-text-muted">No recent laboratory records were returned. This is not a negative clinical finding.</p>
                  )}
                </>
              );
            })()}
          </div>

          <div className="mt-6">
            <h3 className="text-sm font-semibold text-text-muted uppercase mb-2">Allergy information</h3>
            {patientEhr.allergies.length ? patientEhr.allergies.slice(0, 5).map(a => <div key={a.id} className="text-sm text-text-navy bg-gray-50 px-2 py-1 rounded mb-1">{a.description || 'Description unavailable'} · severity {a.severity || 'unavailable'}</div>) : <p className="text-xs text-text-muted">No allergy records returned; this does not establish NKDA.</p>}
          </div>

            <div className="mt-6">
              <h3 className="text-sm font-semibold text-text-muted uppercase mb-2">Recent clinical events</h3>
              {patientEhr.encounters.slice(0, 3).map(e => <div key={e.id} className="text-xs text-text-navy bg-gray-50 px-2 py-2 rounded mb-1"><b>{e.date || 'Date unavailable'}</b> · {e.description || e.encounterClass || 'Encounter description unavailable'}</div>)}
              {patientEhr.procedures.slice(0, 2).map(p => <div key={p.id} className="text-xs text-text-navy bg-gray-50 px-2 py-2 rounded mb-1"><b>{p.date || 'Date unavailable'}</b> · {p.description || 'Procedure description unavailable'}</div>)}
              {patientEhr.carePlans.slice(0, 2).map(p => <div key={p.id} className="text-xs text-text-navy bg-gray-50 px-2 py-2 rounded mb-1">Care plan: {p.description || 'description unavailable'} · {p.startDate || 'date unavailable'}</div>)}
              {patientEhr.immunizations.slice(0, 2).map(i => <div key={i.id} className="text-xs text-text-navy bg-gray-50 px-2 py-2 rounded mb-1">Immunization: {i.description || 'description unavailable'} · {i.date || 'date unavailable'}</div>)}
              {patientEhr.encounters.length + patientEhr.procedures.length + patientEhr.carePlans.length + patientEhr.immunizations.length === 0 && <p className="text-xs text-text-muted">No recent event records returned.</p>}
            </div>

            <div className="mt-6">
              <h3 className="text-sm font-semibold text-text-muted uppercase mb-2">Patient Documents ({patientDocs.length})</h3>
              {patientDocs.length > 0 ? patientDocs.map(doc => (
                <div key={doc.id} className="flex items-center justify-between text-xs bg-gray-50 px-2.5 py-2 rounded mb-1.5 border border-border-subtle">
                  <div className="min-w-0 pr-2">
                    <div className="font-medium text-text-navy truncate">{doc.filename}</div>
                    <div className="text-[10px] text-text-muted">{doc.category} · {(doc.sizeBytes / 1024).toFixed(1)} KB</div>
                  </div>
                  <button
                    onClick={() => void patientApi.downloadDocument(effectivePatient.id, doc.id, doc.filename).catch(err => toast.error(err instanceof Error ? err.message : 'Download failed'))}
                    className="p-1.5 text-primary hover:bg-blue-50 rounded shrink-0"
                    title="Download patient document"
                  >
                    <Download className="w-3.5 h-3.5" />
                  </button>
                </div>
              )) : <p className="text-xs text-text-muted">No patient-uploaded documents.</p>}
            </div>
          </div>

        {/* Column 2: Full Multi-Turn Conversation Thread (Module 1) */}
        <div className="bg-bg-app overflow-y-auto p-6 flex flex-col">
          <div className="flex-1 space-y-6">
            
            {/* Thread Header Banner */}
            <div className="flex items-center justify-between bg-white p-3 rounded-lg border border-border-subtle">
              <span className="text-xs font-bold text-text-navy uppercase tracking-wider">
                Multi-Turn Thread ({effectiveConsultation.messages?.length || 1} Turns)
              </span>
              <span className={`text-xs px-2.5 py-0.5 rounded-full font-bold uppercase ${
                effectiveConsultation.threadStatus === 'patient_replied' ? 'bg-purple-100 text-purple-700' :
                effectiveConsultation.threadStatus === 'approved' || effectiveConsultation.threadStatus === 'delivered' ? 'bg-green-100 text-success' :
                effectiveConsultation.threadStatus === 'rejected' ? 'bg-red-100 text-urgent' : 'bg-yellow-100 text-warning'
              }`}>
                 {String(effectiveConsultation.threadStatus).replace('_', ' ')}
              </span>
            </div>

            <div className="bg-white p-4 rounded-lg border border-border-subtle">
              <h3 className="text-xs font-bold text-text-muted uppercase mb-2">Relevant retrieved EHR evidence</h3>
              {backendConsultation.ehr_chunks?.length ? backendConsultation.ehr_chunks.map(chunk => <div key={chunk.stable_eid} className="text-xs text-text-navy py-2 border-b border-border-subtle"><b>{chunk.label}</b>: {chunk.display_value || 'Value unavailable'} · {chunk.date_str || 'date unavailable'}</div>) : <p className="text-xs text-text-muted">No query-relevant EHR chunks were stored for this consultation.</p>}
              {(backendConsultation.missing_context_flag || backendConsultation.patient_ehr_mismatch_flag || backendConsultation.skip_reason) && <div className="mt-3 bg-amber-50 border border-amber-200 rounded p-2 text-xs text-warning">Safety/context flags: {[backendConsultation.skip_reason, backendConsultation.missing_context_flag ? 'missing context' : null, backendConsultation.patient_ehr_mismatch_flag ? 'patient/EHR mismatch' : null].filter(Boolean).join(', ')}</div>}
            </div>

            {/* Messages Feed */}
            {(effectiveConsultation.messages || [
              { id: 'm-default', consultationId: effectiveConsultation.id, role: 'patient' as const, content: effectiveConsultation.query, timestamp: effectiveConsultation.createdAt }
            ]).map((msg, index) => (
              <div key={msg.id || index} className={`flex flex-col ${msg.role === 'patient' ? 'items-start max-w-lg' : 'items-end max-w-lg ml-auto'}`}>
                <span className="text-xs text-text-muted mb-1 px-1">
                   {msg.role === 'patient' ? `${effectivePatient.firstName} (Patient)` : `${clinician?.name || 'Clinician'} (Clinician)`} • {new Date(msg.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </span>
                <div className={`p-4 rounded-2xl shadow-sm border text-sm leading-relaxed ${
                  msg.role === 'patient' 
                    ? 'bg-white rounded-tl-sm border-border-subtle text-text-navy' 
                    : 'bg-blue-50 border-blue-200 text-text-navy rounded-tr-sm'
                }`}>
                  {msg.content}
                </div>
              </div>
            ))}

            {/* System Status Indicators */}
            <div className="flex flex-col items-center justify-center py-4 space-y-2">
              <div className="flex items-center text-xs text-text-muted bg-white px-3 py-1 rounded-full border border-border-subtle">
                <CheckCircle2 className="w-3 h-3 text-success mr-1" /> Authorized patient context loaded
              </div>
              <div className="flex items-center text-xs text-text-muted bg-white px-3 py-1 rounded-full border border-border-subtle">
                {backendConsultation.kb_chunks?.length ? <><CheckCircle2 className="w-3 h-3 text-success mr-1" /> Retrieved evidence available</> : <><AlertCircle className="w-3 h-3 text-warning mr-1" /> Retrieved evidence unavailable</>}
              </div>
            </div>
          </div>
        </div>

        {/* Column 3: AI Draft & Editor */}
        <div className="bg-white border-l border-border-subtle overflow-y-auto flex flex-col">
          <div className="p-5 flex-1 flex flex-col">
            <div className="flex justify-between items-center mb-4">
              <div className="flex items-center space-x-2">
                <Sparkles className="w-5 h-5 text-primary" />
                <h3 className="font-bold text-text-navy text-base">
                  AI Suggested Response
                </h3>
              </div>
              {isEdited ? (
                <span className="text-[10px] uppercase bg-yellow-100 text-warning px-2 py-0.5 rounded font-bold border border-warning/30">
                  Edited by Clinician
                </span>
              ) : (
                <span className="text-[10px] uppercase bg-blue-50 text-primary px-2 py-0.5 rounded font-bold border border-primary/20">
                  AI Draft
                </span>
              )}
            </div>

            {/* Background Worker Processing Banner */}
            {backendConsultation.thread_status === 'processing' && (
              <div className="bg-blue-50 border border-blue-200 rounded-xl p-3.5 mb-4">
                <div className="flex items-center text-primary font-bold text-xs mb-1">
                  <Clock className="w-4 h-4 mr-1.5 animate-spin shrink-0" />
                  Background AI Pipeline Running (B2 → B5)
                </div>
                <p className="text-xs text-text-navy leading-relaxed">
                  EHR retrieval, hybrid medical KB search, LLM drafting, and DeBERTa NLI verification are executing in the worker queue. This view refreshes automatically.
                </p>
              </div>
            )}

            {/* Clinical Safety Gate Alert if Draft Suppressed */}
            {isManualRequired && (
              <div className="bg-red-50 border-2 border-red-400 rounded-xl p-3.5 mb-4 shadow-sm">
                <div className="flex items-center text-urgent font-bold text-xs mb-1">
                  <ShieldAlert className="w-4 h-4 mr-1.5 shrink-0" />
                  AI Draft Suppressed (Clinical Safety Gate)
                </div>
                <p className="text-xs text-text-navy leading-relaxed">
                   Automated drafting is blocked. Reason: {backendConsultation.skip_reason?.replace(/_/g, ' ') || 'validation gate did not pass'}. Direct clinician drafting is required.
                </p>
              </div>
            )}

            {/* Model & Retrieval Pipeline Trace */}
            {backendConsultation && (
              <div className="bg-gray-50 border border-border-subtle rounded-lg p-2.5 mb-3 text-xs space-y-1">
                <div className="flex justify-between items-center text-text-muted">
                  <span className="flex items-center"><Cpu className="w-3.5 h-3.5 mr-1 text-primary" /> Architecture</span>
                   <span className="font-mono text-text-navy font-semibold">{backendConsultation.llm_model || 'Model unavailable'} • {backendConsultation.ablation_arm || 'configuration unavailable'}</span>
                </div>
                {backendConsultation.faithfulness_score !== undefined && backendConsultation.faithfulness_score !== null && (
                  <div className="flex justify-between items-center text-text-muted">
                    <span>Citation Coverage (B5a)</span>
                    <span className="font-mono text-text-navy font-semibold">{(backendConsultation.faithfulness_score * 100).toFixed(0)}%</span>
                  </div>
                )}
                {backendConsultation.citation_entailment_score !== undefined && backendConsultation.citation_entailment_score !== null && (
                  <div className="flex justify-between items-center text-text-muted">
                    <span>NLI Entailment (B5b)</span>
                    <span className="font-mono text-text-navy font-semibold">{backendConsultation.citation_entailment_score.toFixed(3)}</span>
                  </div>
                )}
                {(Object.keys(claimJudgments).length > 0 || backendConsultation.claim_support_score != null) && (
                  <div className="flex justify-between items-center text-text-muted">
                    <span>Reviewer Claim Support (RQ2)</span>
                    <span className="font-mono text-success font-semibold">
                      {Object.keys(claimJudgments).length > 0
                        ? `${Math.round((Object.values(claimJudgments).filter(j => j === 'supported').length / Object.keys(claimJudgments).length) * 100)}%`
                        : `${Math.round((backendConsultation.claim_support_score ?? 0) * 100)}%`}
                    </span>
                  </div>
                )}
              </div>
            )}

            {backendConsultation.faithfulness_details?.per_sentence && backendConsultation.faithfulness_details.per_sentence.length > 0 && (
              <div className="mb-3 border border-border-subtle rounded-lg p-2.5 bg-white">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[11px] font-bold text-text-muted uppercase">Per-Sentence Evidence &amp; Claim Support</span>
                  <span className="text-[10px] text-text-muted">RQ2 Rubric</span>
                </div>
                <div className="space-y-2 max-h-48 overflow-y-auto">
                  {backendConsultation.faithfulness_details.per_sentence.map((sent, idx) => {
                    const existingSaved = backendConsultation.claim_support_json?.find(c => c.sentence_index === idx)?.judgment;
                    const activeJudgment = claimJudgments[idx] ?? existingSaved;
                    return (
                      <div key={idx} className="text-[11px] p-2 rounded bg-gray-50 border border-border-subtle space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className={`font-semibold ${sent.valid_citation ? 'text-success' : 'text-urgent'}`}>
                            S{idx + 1}: {sent.valid_citation ? 'Cited' : 'Missing/Outlier'}
                          </span>
                          <span className="font-mono text-[10px] text-text-muted">
                            entail={sent.entailment_score ?? '—'} · contra={sent.contradiction_score ?? '—'}
                          </span>
                        </div>
                        <p className="text-text-navy line-clamp-2">{sent.text}</p>
                        {sent.cited_ids && sent.cited_ids.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {sent.cited_ids.map(cid => (
                              <span key={cid} className="font-mono text-[9px] px-1.5 py-0.5 rounded bg-blue-50 text-primary border border-blue-200">
                                {cid}
                              </span>
                            ))}
                          </div>
                        )}
                        <div className="flex items-center gap-1 pt-0.5">
                          {(['supported', 'partially_supported', 'unsupported'] as const).map(opt => (
                            <button
                              key={opt}
                              type="button"
                              onClick={() => setClaimJudgments(prev => ({ ...prev, [idx]: opt }))}
                              className={`px-1.5 py-0.5 rounded text-[10px] font-semibold border transition-colors ${
                                activeJudgment === opt
                                  ? opt === 'supported'
                                    ? 'bg-success text-white border-success'
                                    : opt === 'partially_supported'
                                      ? 'bg-warning text-white border-warning'
                                      : 'bg-urgent text-white border-urgent'
                                  : 'bg-white text-text-muted border-border-subtle hover:border-primary'
                              }`}
                            >
                              {opt === 'supported' ? 'Supported' : opt === 'partially_supported' ? 'Partial' : 'Unsupported'}
                            </button>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {!isEditing ? (
              /* Read-only / Preview Card with "Edit Response" button */
              <div className="bg-blue-50/50 border-2 border-blue-200 rounded-xl p-4 flex-1 flex flex-col justify-between mb-4 shadow-sm">
                <div>
                  <div className="flex items-center justify-between pb-2 mb-3 border-b border-blue-200/60">
                    <span className="text-xs font-semibold text-text-muted flex items-center">
                       <FileText className="w-3.5 h-3.5 mr-1 text-primary" /> Response Draft
                    </span>
                    <span className="text-[11px] text-text-muted font-mono">{draftContent.length} chars</span>
                  </div>
                  <p className="text-sm text-text-navy leading-relaxed whitespace-pre-wrap font-sans">
                    {draftContent}
                  </p>
                </div>

                <div className="mt-4 pt-3 border-t border-blue-200/60 flex items-center justify-between">
                  <span className="text-xs text-text-muted italic">Click Edit Response to modify text</span>
                  <button
                    onClick={() => setIsEditing(true)}
                    className="px-3.5 py-1.5 bg-white border border-primary text-primary hover:bg-blue-50 rounded-lg text-xs font-bold flex items-center shadow-sm transition-colors"
                  >
                    <Pencil className="w-3.5 h-3.5 mr-1.5" /> Edit Response
                  </button>
                </div>
              </div>
            ) : (
              /* Editable Textarea Mode */
              <div className="flex-1 flex flex-col mb-4">
                <div className="flex justify-between items-center mb-2">
                  <label className="text-xs font-bold text-primary flex items-center">
                    <Pencil className="w-3.5 h-3.5 mr-1" /> Editable Textbox — Doctor Modification
                  </label>
                  <span className="text-xs font-mono text-text-muted">{draftContent.length} characters</span>
                </div>
                
                <textarea
                  value={draftContent}
                  onChange={e => setDraftContent(e.target.value)}
                  placeholder="Modify or write custom clinical response here..."
                  className="flex-1 w-full p-4 border-2 border-primary rounded-xl resize-none focus:outline-none focus:ring-2 focus:ring-primary/20 text-sm leading-relaxed text-text-navy bg-white shadow-inner min-h-[220px]"
                  autoFocus
                />

                <div className="flex items-center justify-between mt-3">
                  <button
                    onClick={() => {
                      if (effectiveConsultation.aiDraft?.content) {
                        setDraftContent(effectiveConsultation.aiDraft.content);
                      }
                      setIsEditing(false);
                    }}
                    className="px-3 py-1.5 text-xs font-semibold text-text-muted hover:text-text-navy flex items-center"
                  >
                    <RotateCcw className="w-3.5 h-3.5 mr-1" /> Reset Original
                  </button>
                  <button
                    onClick={() => setIsEditing(false)}
                    className="px-3.5 py-1.5 bg-primary text-white hover:bg-blue-700 rounded-lg text-xs font-bold flex items-center shadow-sm"
                  >
                    Done Editing
                  </button>
                </div>
              </div>
            )}

            <div className="mt-4 pt-4 border-t border-border-subtle">
              <h3 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-3">
                Sources &amp; Citations ({(backendConsultation.kb_chunks || []).length})
              </h3>
              <div className="space-y-2.5">
                {(backendConsultation.kb_chunks || []).length === 0 && (
                  <p className="text-xs text-text-muted">No knowledge-base citations attached to this consultation.</p>
                )}
                {(backendConsultation.kb_chunks || []).map(cit => (
                  <div key={cit.chunk_id} className="p-3 border border-border-subtle rounded-lg bg-gray-50/70 space-y-1.5">
                    <div className="flex justify-between items-start gap-2">
                      <div className="min-w-0">
                        <div className="text-xs font-bold text-text-navy truncate">{cit.title || cit.doc_id}</div>
                        <div className="text-[10px] font-mono text-primary truncate">{cit.chunk_id}</div>
                      </div>
                      {cit.source_url && (
                        <a
                          href={cit.source_url}
                          target="_blank"
                          rel="noreferrer"
                          onClick={() => setOpenedSources(prev => prev.includes(cit.chunk_id) ? prev : [...prev, cit.chunk_id])}
                          className="text-primary hover:underline text-[11px] font-semibold flex items-center shrink-0"
                        >
                          Open <ExternalLink className="w-3 h-3 ml-1" />
                        </a>
                      )}
                    </div>
                    <p className="text-[11px] text-text-navy leading-relaxed line-clamp-3 bg-white p-2 rounded border border-border-subtle">
                      {cit.text}
                    </p>
                    <div className="flex items-center justify-between text-[10px] text-text-muted">
                      <span>{cit.source_name}{cit.license ? ` · ${cit.license}` : ''}</span>
                      {cit.sha256 && <span className="font-mono">sha256:{cit.sha256.slice(0, 8)}</span>}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Follow-up appointment recommendation (authorized v1 workflow) */}
            {isAppointmentEligible && (
              <div className="mt-4 pt-4 border-t border-border-subtle">
                <h3 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-3">Follow-up Appointment</h3>
                {appointmentState === 'loading' && (
                  <p className="text-xs text-text-muted">Checking for an existing appointment recommendation…</p>
                )}
                {appointmentState === 'error' && (
                  <div className="text-xs text-urgent bg-red-50 border border-urgent/30 rounded-lg p-3 space-y-2">
                    <p className="font-bold">Appointment recommendation status unavailable</p>
                    <p>{appointmentError}</p>
                    <button
                      onClick={() => void loadAppointment()}
                      className="px-3 py-1.5 bg-white border border-urgent text-urgent rounded-md font-semibold hover:bg-red-50"
                    >
                      Try again
                    </button>
                  </div>
                )}
                {appointmentState === 'ready' && appointment === null && (
                  <div className="text-xs text-text-muted">
                    <p>No appointment recommendation has been created for this consultation.</p>
                    <button
                      onClick={openAppointmentDialog}
                      className="mt-3 px-3 py-2 bg-primary text-white rounded-md text-xs font-bold flex items-center hover:bg-blue-700"
                    >
                      <Clock className="w-4 h-4 mr-2" /> Propose follow-up appointment
                    </button>
                  </div>
                )}
                {appointmentState === 'ready' && appointment && (
                  <div className="space-y-2">
                    <div className="flex items-center flex-wrap gap-2">
                      <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-bold uppercase', APPOINTMENT_STATUS_CHIP[appointment.status].className)}>
                        {APPOINTMENT_STATUS_CHIP[appointment.status].label}
                      </span>
                    </div>
                    <p className="text-sm text-text-navy font-medium">{formatAppointmentTime(appointment)}</p>
                    {appointment.ai_suggested_start_at && (
                      <p className="text-[11px] text-primary flex items-center gap-1">
                        <Sparkles className="w-3 h-3" />
                        AI suggested slot:{' '}
                        {parseApiDate(appointment.ai_suggested_start_at).toLocaleString([], {
                          dateStyle: 'medium',
                          timeStyle: 'short',
                        })}
                      </p>
                    )}
                    {appointment.patient_suggested_start_at && (
                      <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 space-y-2">
                        <p className="text-xs font-bold text-amber-900 flex items-center gap-1">
                          <CalendarClock className="w-3.5 h-3.5" />
                          Patient suggested:{' '}
                          {parseApiDate(appointment.patient_suggested_start_at).toLocaleString([], {
                            dateStyle: 'medium',
                            timeStyle: 'short',
                          })}
                        </p>
                        {appointment.status === 'recommended' && (
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              disabled={isApptSubmitting}
                              onClick={() => void handleAcceptPatientSuggestedDate()}
                              className="px-2.5 py-1 bg-emerald-600 text-white rounded text-[11px] font-semibold hover:bg-emerald-700 flex items-center gap-1 disabled:opacity-50"
                            >
                              <Check className="w-3 h-3" /> Accept Patient Date
                            </button>
                            <button
                              type="button"
                              disabled={isApptSubmitting}
                              onClick={() => {
                                setIsEditingApptTime(true);
                                const seed = appointment.patient_suggested_start_at || appointment.proposed_start_at;
                                setRevisedApptAt(seed ? toLocalDatetimeInput(parseApiDate(seed)) : minNowLocal);
                              }}
                              className="px-2.5 py-1 bg-white border border-amber-300 text-amber-900 rounded text-[11px] font-semibold hover:bg-amber-100"
                            >
                              Edit Time
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                    {isEditingApptTime && (
                      <div className="p-2.5 rounded-lg bg-slate-50 border border-border-subtle space-y-2">
                        <label className="block text-[11px] font-semibold text-text-navy">Revise appointment time</label>
                        <input
                          type="datetime-local"
                          min={minNowLocal}
                          value={revisedApptAt}
                          onChange={(e) => setRevisedApptAt(e.target.value)}
                          className="w-full border border-border-subtle rounded px-2 py-1 text-xs text-black bg-white"
                        />
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={!revisedApptAt || isApptSubmitting}
                            onClick={() => void handleReviseAppointmentTime()}
                            className="px-2.5 py-1 bg-primary text-white rounded text-[11px] font-semibold hover:bg-blue-700 disabled:opacity-50"
                          >
                            Save Time
                          </button>
                          <button
                            type="button"
                            onClick={() => setIsEditingApptTime(false)}
                            className="px-2 py-1 text-[11px] text-text-muted hover:text-text-navy"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                    {appointment.recommendation_note && (
                      <p className="text-xs text-text-muted">Reason: {appointment.recommendation_note}</p>
                    )}
                    {appointment.patient_response_note && (
                      <p className="text-xs text-text-muted italic">Patient note: {appointment.patient_response_note}</p>
                    )}
                    <p className="text-[11px] text-text-muted">
                      Recommended {parseApiDate(appointment.recommended_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}
                      {appointment.patient_responded_at
                        ? ` · patient responded ${parseApiDate(appointment.patient_responded_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`
                        : ''}
                    </p>
                    {(appointment.status === 'recommended' || appointment.status === 'patient_confirmed') && (
                      <div className="flex flex-wrap gap-2">
                        {appointment.status === 'recommended' && !isEditingApptTime && (
                          <button
                            type="button"
                            onClick={() => {
                              setIsEditingApptTime(true);
                              setRevisedApptAt(
                                appointment.proposed_start_at
                                  ? toLocalDatetimeInput(parseApiDate(appointment.proposed_start_at))
                                  : minNowLocal,
                              );
                            }}
                            className="px-3 py-1.5 text-primary border border-primary/40 rounded-md text-xs font-semibold hover:bg-blue-50"
                          >
                            Edit time
                          </button>
                        )}
                        <button
                          onClick={() => void handleCancelAppointment()}
                          disabled={isApptSubmitting}
                          className="px-3 py-1.5 text-urgent border border-urgent rounded-md text-xs font-semibold hover:bg-red-50 disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          Cancel recommendation
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

      </div>

      {/* Sticky Action Bar */}
       {isPendingReview ? <div className="bg-white border-t border-border-subtle p-4 shrink-0 flex justify-between items-center">
        <button 
          onClick={() => setIsRejectOpen(true)}
          disabled={isSubmitting}
          className="px-4 py-2 text-urgent border border-urgent rounded-md hover:bg-red-50 font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          Reject...
        </button>
        <div className="flex items-center space-x-3">
          {backendConsultation.is_red_flag_override ? (
            <span className="text-xs font-semibold text-urgent bg-red-50 border border-red-200 px-3 py-2 rounded-md">
              Red-flag emergency override active — ordinary portal approval is blocked
            </span>
          ) : (
            <>
              {!isEditing ? (
                <button 
                  onClick={() => setIsEditing(true)}
                  className="px-4 py-2 text-text-navy bg-gray-100 rounded-md hover:bg-gray-200 font-medium transition-colors flex items-center"
                >
                  <Pencil className="w-4 h-4 mr-2 text-primary" /> Edit Response
                </button>
              ) : (
                <button 
                  onClick={() => setIsEditing(false)}
                  className="px-4 py-2 text-text-navy bg-gray-100 rounded-md hover:bg-gray-200 font-medium transition-colors flex items-center"
                >
                  Done Editing
                </button>
              )}
              <button 
                onClick={() => setIsApproveOpen(true)}
                disabled={isSubmitting}
                className="px-4 py-2 text-primary border border-primary rounded-md hover:bg-blue-50 font-semibold transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Approve
              </button>
              <button 
                onClick={() => handleApprove(true)}
                disabled={isSubmitting}
                className="px-4 py-2 text-white bg-primary rounded-md hover:bg-blue-700 font-bold transition-colors shadow-sm flex items-center disabled:opacity-50 disabled:cursor-not-allowed"
              >
                 <CheckCircle2 className="w-4 h-4 mr-2" /> Approve & Release
              </button>
            </>
          )}
         </div>
       </div> : backendConsultation.thread_status === 'approved' ? <div className="bg-white border-t border-border-subtle p-4 flex items-center justify-between"><span className="text-sm text-text-muted">Approved (v{backendConsultation.approval_version ?? 1}) — not yet released to patient portal.</span><div className="flex items-center space-x-2"><button onClick={handleReopenForRevision} disabled={isSubmitting} className="px-4 py-2 text-text-navy bg-gray-100 rounded-md hover:bg-gray-200 font-semibold text-sm disabled:opacity-50 disabled:cursor-not-allowed">Revise (Invalidates Approval)</button><button onClick={handleReleaseApproved} disabled={isSubmitting} className="px-4 py-2 text-white bg-primary rounded-md font-bold disabled:opacity-50 disabled:cursor-not-allowed">Release to Patient Portal</button></div></div> : <div className="bg-white border-t border-border-subtle p-4 text-sm text-text-muted">Review state: <b>{backendConsultation.thread_status}</b>{backendConsultation.doctor_action ? ` · clinician action: ${backendConsultation.doctor_action}` : ''}. No further review transition is available.</div>}

      {/* Approve Modal with 12 Clinical Edit Categories */}
      <Dialog open={isApproveOpen} onClose={() => setIsApproveOpen(false)} className="relative z-50">
        <div className="fixed inset-0 bg-black/30" aria-hidden="true" />
        <div className="fixed inset-0 flex w-screen items-center justify-center p-4">
          <Dialog.Panel className="mx-auto max-w-xl rounded-xl bg-white p-6 shadow-xl w-full">
            <Dialog.Title className="text-lg font-bold text-text-navy mb-2 flex items-center justify-between">
               <span>Confirm & Release Response</span>
              <span className="text-xs font-normal text-text-muted">ID: {effectiveConsultation.id.slice(0, 12)}</span>
            </Dialog.Title>
            
            <p className="text-xs text-text-muted mb-3">
               Review the final response and classify any clinical modifications. The approved response will be released in the patient portal.
            </p>

            <div className="text-xs text-text-navy bg-bg-app p-3 rounded-lg mb-4 whitespace-pre-wrap max-h-36 overflow-y-auto border border-border-subtle">
              {draftContent}
            </div>

            {/* 12 Clinical Edit Categories */}
            <div className="mb-4">
              <label className="block text-xs font-bold text-text-navy uppercase tracking-wider mb-2">
                Clinical Edit Classification (12 Categories)
              </label>
              <div className="grid grid-cols-2 gap-2 max-h-44 overflow-y-auto p-2 border border-border-subtle rounded-lg bg-gray-50 text-xs">
                {EDIT_CATEGORY_OPTIONS.map(opt => (
                  <label key={opt.id} className="flex items-start space-x-2 cursor-pointer p-1 rounded hover:bg-white transition-colors">
                    <input
                      type="checkbox"
                      checked={Boolean(selectedCategories[opt.id])}
                      onChange={e => {
                        const updated = { ...selectedCategories, [opt.id]: e.target.checked };
                        if (opt.id === 'no_change' && e.target.checked) {
                          EDIT_CATEGORY_OPTIONS.forEach(o => { if (o.id !== 'no_change') updated[o.id] = false; });
                        } else if (opt.id !== 'no_change' && e.target.checked) {
                          updated['no_change'] = false;
                        }
                        setSelectedCategories(updated);
                      }}
                      className="mt-0.5 rounded text-primary focus:ring-primary"
                    />
                    <span className="text-text-navy text-[11px] leading-tight">
                      {opt.label} <span className="text-text-muted font-mono">(w={opt.weight})</span>
                    </span>
                  </label>
                ))}
              </div>
            </div>

            <div className="flex justify-end space-x-3 pt-2 border-t border-border-subtle">
              <button onClick={() => setIsApproveOpen(false)} className="px-4 py-2 text-text-muted hover:bg-gray-100 rounded-md text-sm font-medium">Cancel</button>
              <button onClick={() => { setIsApproveOpen(false); handleApprove(false); }} disabled={isSubmitting} className="px-4 py-2 bg-primary text-white rounded-md hover:bg-blue-700 text-sm font-bold shadow-sm disabled:opacity-50 disabled:cursor-not-allowed">
                 Approve & Release to Portal
              </button>
            </div>
          </Dialog.Panel>
        </div>
      </Dialog>

      {/* Reject Modal */}
      <Dialog open={isRejectOpen} onClose={() => setIsRejectOpen(false)} className="relative z-50">
        <div className="fixed inset-0 bg-black/30" aria-hidden="true" />
        <div className="fixed inset-0 flex w-screen items-center justify-center p-4">
          <Dialog.Panel className="mx-auto max-w-md rounded bg-white p-6 shadow-xl w-full">
            <Dialog.Title className="text-lg font-bold text-urgent flex items-center mb-4">
              <AlertCircle className="w-5 h-5 mr-2" /> Reject Consultation
            </Dialog.Title>
            
            <div className="space-y-4 mb-6">
              <div>
                <label className="block text-sm font-medium text-text-navy mb-1">Reason</label>
                <select value={rejectReason} onChange={e => setRejectReason(e.target.value)} className="w-full border-border-subtle rounded-md shadow-sm focus:border-urgent focus:ring-urgent py-2 px-3 border text-black">
                  <option value="factual_correction">Factual Error</option>
                  <option value="insufficient_context">Insufficient Context</option>
                  <option value="unsafe_response">Unsafe Response</option>
                  <option value="poor_tone">Poor Tone</option>
                  <option value="other">Other</option>
                </select>
              </div>
            </div>

            <div className="flex justify-end space-x-3">
              <button onClick={() => setIsRejectOpen(false)} className="px-4 py-2 text-text-muted hover:bg-gray-100 rounded-md">Cancel</button>
              <button onClick={() => { setIsRejectOpen(false); handleReject(); }} disabled={isSubmitting} className="px-4 py-2 bg-urgent text-white rounded-md hover:bg-red-700 disabled:opacity-50 disabled:cursor-not-allowed">Reject</button>
            </div>
          </Dialog.Panel>
        </div>
      </Dialog>

      {/* Propose Follow-up Appointment Modal (authorized v1 workflow) */}
      <Dialog open={isApptDialogOpen} onClose={() => !isApptSubmitting && setIsApptDialogOpen(false)} className="relative z-50">
        <div className="fixed inset-0 bg-black/30" aria-hidden="true" />
        <div className="fixed inset-0 flex w-screen items-center justify-center p-4">
          <Dialog.Panel className="mx-auto max-w-md rounded-xl bg-white p-6 shadow-xl w-full">
            <Dialog.Title className="text-lg font-bold text-text-navy mb-2 flex items-center">
              <Clock className="w-5 h-5 mr-2 text-primary" /> Propose Follow-up Appointment
            </Dialog.Title>

            <p className="text-xs text-text-muted mb-4">
              One recommendation per consultation. The patient confirms or declines in their portal.
              A confirmation records an intention inside CarePilot — CarePilot does not book times with a clinic or calendar.
            </p>

            <div className="space-y-4 mb-4">
              {isLoadingSuggestion && (
                <div className="p-3 rounded-lg bg-blue-50 border border-blue-200 text-xs text-primary flex items-center gap-2">
                  <Sparkles className="w-4 h-4 animate-pulse shrink-0" />
                  Finding next available weekday slot synced with your schedule…
                </div>
              )}
              {aiSuggestionMeta && !isLoadingSuggestion && (
                <div className="p-3 rounded-lg bg-blue-50 border border-blue-200 text-xs text-text-navy space-y-1">
                  <div className="font-bold text-primary flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5" />
                    AI Next Available Date Pre-Filled
                  </div>
                  <p className="text-[11px] text-text-muted">{aiSuggestionMeta.rationale}</p>
                  <p className="text-[11px] text-text-muted">Edit the date/time below to match your availability.</p>
                </div>
              )}
              <div>
                <label className="block text-sm font-medium text-text-navy mb-1">Proposed date &amp; time (clinician editable)</label>
                <input
                  type="datetime-local"
                  min={minNowLocal}
                  value={apptProposedAt}
                  onChange={e => setApptProposedAt(e.target.value)}
                  className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-black focus:border-primary focus:ring-primary"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-text-navy mb-1">Suggested window (optional, max 100 characters)</label>
                <input
                  type="text"
                  value={apptWindow}
                  maxLength={100}
                  placeholder="e.g. within 2 weeks"
                  onChange={e => setApptWindow(e.target.value)}
                  className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-black focus:border-primary focus:ring-primary"
                />
                <p className="text-[11px] text-text-muted mt-1">
                  Free-text window; the patient sees it exactly as written, never as a calendar entry.
                </p>
              </div>
              <div>
                <label className="block text-sm font-medium text-text-navy mb-1">Reason shown to patient (optional)</label>
                <textarea
                  value={apptNote}
                  onChange={e => setApptNote(e.target.value)}
                  rows={2}
                  className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-black focus:border-primary focus:ring-primary"
                />
              </div>
              {!apptHasAnyTimeInput && (
                <p className="text-xs text-urgent">Provide a proposed date/time or a suggested window.</p>
              )}
            </div>

            <div className="flex justify-end space-x-3 pt-2 border-t border-border-subtle">
              <button
                onClick={() => setIsApptDialogOpen(false)}
                disabled={isApptSubmitting}
                className="px-4 py-2 text-text-muted hover:bg-gray-100 rounded-md text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Cancel
              </button>
              <button
                onClick={() => void handleCreateAppointment()}
                disabled={isApptSubmitting || !apptHasAnyTimeInput}
                className="px-4 py-2 bg-primary text-white rounded-md hover:bg-blue-700 text-sm font-bold shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isApptSubmitting ? 'Saving…' : 'Save recommendation'}
              </button>
            </div>
          </Dialog.Panel>
        </div>
      </Dialog>

    </div>
  );
}
