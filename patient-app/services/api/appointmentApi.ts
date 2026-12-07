import { apiClient } from './apiClient';

/**
 * Appointment recommendation workflow (authorized v1) — patient side.
 * A 'patient_confirmed' row means the patient confirmed inside the CarePilot
 * portal only; it is NOT a booking with any external clinic, calendar, or
 * scheduling provider. A clinician window string is free text and is rendered
 * as text, never as a date/time.
 */

export type AppointmentStatus =
  | 'recommended'
  | 'patient_confirmed'
  | 'patient_declined'
  | 'cancelled';

export interface PatientAppointmentRow {
  appointment_id: string;
  consultation_id: string;
  patient_id: string;
  doctor_user_id: number;
  status: AppointmentStatus;
  proposed_start_at: string | null;
  ai_suggested_start_at?: string | null;
  patient_suggested_start_at?: string | null;
  follow_up_window: string | null;
  recommendation_note: string | null;
  patient_response_note: string | null;
  recommended_at: string;
  patient_responded_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PatientAppointmentResponsePayload {
  response: 'confirm' | 'decline';
  response_note?: string;
}

export interface PatientSuggestDatePayload {
  suggested_start_at: string;
  response_note?: string;
}

export const appointmentApi = {
  /** Patients receive only rows linked to their own portal account (including AI/suggested dates). */
  listMine: () => apiClient.get<PatientAppointmentRow[]>('/api/appointments/portal'),

  /**
   * Respond to a recommendation ('confirm' | 'decline'). An identical repeat
   * is idempotent; a conflicting response returns 409 with the backend reason.
   */
  respond: (appointmentId: string, payload: PatientAppointmentResponsePayload) =>
    apiClient.post<PatientAppointmentRow>(
      `/api/appointments/${appointmentId}/response`,
      payload,
    ),

  /** Suggest an alternative future date/time while keeping status 'recommended'. */
  suggestDate: (appointmentId: string, payload: PatientSuggestDatePayload) =>
    apiClient.post<PatientAppointmentRow>(
      `/api/appointments/${appointmentId}/suggest-date`,
      payload,
    ),
};
