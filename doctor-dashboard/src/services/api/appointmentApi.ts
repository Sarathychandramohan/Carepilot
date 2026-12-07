import { apiClient } from './apiClient';

/**
 * Appointment recommendation workflow (authorized v1).
 * A row IS the proposed appointment; 'patient_confirmed' means confirmed in
 * the CarePilot portal only — it is NOT a booking with any external clinic,
 * calendar, or scheduling provider. The window text shown by patients is
 * clinician free text and must never be rendered as a date/time.
 */

export type AppointmentStatus =
  | 'recommended'
  | 'patient_confirmed'
  | 'patient_declined'
  | 'cancelled';

export interface AppointmentRow {
  appointment_id: string;
  consultation_id: string;
  patient_id: string;
  doctor_user_id: number;
  status: AppointmentStatus;
  proposed_start_at: string | null;
  ai_suggested_start_at?: string | null;
  patient_suggested_start_at?: string | null;
  patient_name?: string | null;
  follow_up_window: string | null;
  recommendation_note: string | null;
  patient_response_note: string | null;
  recommended_at: string;
  patient_responded_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AppointmentSuggestion {
  consultation_id: string;
  suggested_start_at: string;
  follow_up_window: string;
  urgency: string;
  rationale: string;
  generated_at: string;
}

export interface AppointmentRecommendationPayload {
  /** ISO-8601 instant. Naive values are interpreted as UTC by the backend. */
  proposed_start_at?: string;
  /** AI's initially recommended slot for audit comparison. */
  ai_suggested_start_at?: string;
  /** Clinician free text such as "within 2 weeks" (max 100 chars). */
  follow_up_window?: string;
  recommendation_note?: string;
}

export interface ClinicianRevisePayload {
  accept_patient_suggestion?: boolean;
  proposed_start_at?: string;
  follow_up_window?: string;
  recommendation_note?: string;
}

export const appointmentApi = {
  /** Clinicians receive only rows they themselves recommended (including AI/patient suggested times). */
  listMine: () => apiClient.get<AppointmentRow[]>('/api/appointments/portal'),

  /** Get AI's next available follow-up slot aligned with current time and clinician schedule. */
  getSuggestion: (consultationId: string) =>
    apiClient.get<AppointmentSuggestion>(`/api/consult/${consultationId}/appointment-suggestion`),

  /**
   * One recommendation per consultation (backend enforces UNIQUE;
   * a concurrent duplicate returns 409).
   */
  recommendForConsultation: (
    consultationId: string,
    payload: AppointmentRecommendationPayload,
  ) =>
    apiClient.post<AppointmentRow>(
      `/api/consult/${consultationId}/appointment-recommendation`,
      payload,
    ),

  /** Accept the patient's suggested alternative date or revise the proposed time. */
  revise: (appointmentId: string, payload: ClinicianRevisePayload) =>
    apiClient.post<AppointmentRow>(`/api/appointments/${appointmentId}/revise`, payload),

  /** Only the creating clinician may cancel (backend-enforced). */
  cancel: (appointmentId: string) =>
    apiClient.post<AppointmentRow>(`/api/appointments/${appointmentId}/cancel`),
};
