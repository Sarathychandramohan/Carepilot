import { apiClient } from './apiClient';

export interface QueueItemResponse {
  id: string;
  patient_id: string;
  patient_name?: string;
  query_text: string;
  intent: string;
  urgency_final: 'routine' | 'soon' | 'urgent';
  is_high_priority: boolean;
  is_red_flag_override: boolean;
  validation_status: 'passed' | 'passed_with_warning' | 'passed_with_outlier_caveat' | 'manual_required';
  thread_status?: 'awaiting_doctor' | 'approved' | 'delivered' | 'rejected';
  doctor_action?: string | null;
  has_draft: boolean;
  faithfulness_score?: number;
  ablation_arm?: string;
  patient_ehr_mismatch_flag?: boolean;
  missing_context_flag?: boolean;
  alert_reason?: string | null;
  turn_count?: number;
  created_at: string;
  updated_at?: string;
}

export interface HealthStatusResponse {
  status: string;
  database_connected: boolean;
  kb_retrieval_enabled: boolean;
  kb_index_ready: boolean;
  classifiers_ready: boolean;
  llm_reachable: boolean;
  llm_model?: string | null;
  version: string;
}

export interface QueueStatsResponse {
  total_pending: number;
  high_priority: number;
  red_flag_overrides: number;
  has_draft: number;
  by_validation_status: {
    passed: number;
    passed_with_warning: number;
    passed_with_outlier_caveat: number;
    manual_required: number;
  };
  by_ablation_arm: Record<string, number>;
}

export interface ClaimSupportJudgment {
  sentence_index: number;
  judgment: 'supported' | 'partially_supported' | 'unsupported';
  note?: string | null;
}

export interface DoctorReviewPayload {
  doctor_action: 'approved' | 'edited' | 'rejected';
  final_response?: string;
  reject_reason?: string;
  edit_categories?: Record<string, number>;
  doctor_review_seconds?: number;
  opened_sources?: string[];
  claim_support_judgments?: ClaimSupportJudgment[];
}

export interface DoctorReviewResponse {
  consultation_id: string;
  doctor_action: string;
  thread_status: string;
  final_response?: string;
  edit_categories: Record<string, number>;
  consultation_edit_weight: number;
  edit_distance_chars?: number;
  edit_distance_words?: number;
  edr_char?: number;
  edr_word?: number;
  doctor_reviewed_at: string;
  approval_version?: number;
  claim_support_score?: number | null;
  claim_support_json?: ClaimSupportJudgment[] | null;
}

export interface BackendConsultationDetail {
  id: string;
  patient_id: string;
  query_text: string;
  intent?: string;
  urgency_final?: 'routine' | 'soon' | 'urgent';
  validation_status?: 'passed' | 'passed_with_warning' | 'passed_with_outlier_caveat' | 'manual_required';
  thread_status: string;
  is_high_priority: boolean;
  is_red_flag_override: boolean;
  ai_draft?: {
    sentences?: Array<{ text: string; citations: string[] }>;
    overall_tone?: string;
    recommended_followup?: string;
    llm_model?: string;
    generation_latency_ms?: number;
  } | null;
  ehr_chunks?: Array<{ stable_eid: string; source_type: string; label: string; display_value: string; date_str: string; is_outlier: boolean }>;
  kb_chunks?: Array<{
    chunk_id: string;
    doc_id: string;
    source_name: string;
    source_url: string;
    title: string;
    text: string;
    license?: string;
    sha256?: string;
    topic?: string;
    retrieved_at?: string;
  }>;
  patient_ehr_mismatch_flag?: boolean;
  missing_context_flag?: boolean;
  skip_reason?: string;
  faithfulness_details?: {
    per_sentence?: Array<{
      text?: string;
      cited_ids?: string[];
      valid_citation?: boolean;
      all_outlier?: boolean;
      entailment_score?: number;
      contradiction_score?: number;
    }>;
  };
  faithfulness_score?: number;
  citation_entailment_score?: number;
  claim_support_json?: ClaimSupportJudgment[] | null;
  claim_support_score?: number | null;
  ablation_arm?: string;
  llm_model?: string;
  generation_latency_ms?: number;
  doctor_action?: string;
  reject_reason?: string;
  final_response?: string;
  consultation_edit_weight?: number;
  edit_categories?: Record<string, number>;
  doctor_review_seconds?: number;
  doctor_reviewed_at?: string;
  delivered_at?: string;
  approval_version?: number;
  created_at: string;
}

export const consultationApi = {
  getHealth: () =>
    apiClient.get<HealthStatusResponse>('/health'),

  getQueue: (ablationArm?: string, limit = 50, offset = 0, status = 'awaiting_doctor') =>
    apiClient.get<QueueItemResponse[]>('/api/queue', {
      params: { ablation_arm: ablationArm, limit, offset, status },
    }),

  getQueueStats: () =>
    apiClient.get<QueueStatsResponse>('/api/queue/stats'),

  getConsultation: (id: string) =>
    apiClient.get<BackendConsultationDetail>(`/api/consult/${id}`),

  getConversationThread: (id: string) =>
    apiClient.get<{
      id: string;
      patientId: string;
      threadStatus: string;
      turnCount?: number;
      messages: Array<{ id: string; role: 'patient' | 'doctor'; content: string; timestamp: string }>;
      emergencyGuidance?: string | null;
    }>(`/api/conversations/${id}`),

  submitReview: (id: string, payload: DoctorReviewPayload) =>
    apiClient.post<DoctorReviewResponse>(`/api/consult/${id}/review`, payload),

  reopenConsultation: (id: string) =>
    apiClient.post<{ consultation_id: string; thread_status: string; approval_version: number }>(
      `/api/consult/${id}/reopen`
    ),

  deliverConsultation: (id: string, expectedVersion?: number) =>
    apiClient.post<{ consultation_id: string; patient_id: string; thread_status: string; final_response: string; delivered_at: string; approval_version?: number }>(
      `/api/consult/${id}/deliver`,
      undefined,
      { params: expectedVersion !== undefined ? { expected_version: expectedVersion } : undefined }
    ),

  getDoctorAlerts: () =>
    apiClient.get<Array<{
      id: string;
      consultationId: string;
      patientId: string;
      patientName: string;
      urgency: string;
      isHighPriorityAlert: boolean;
      isRedFlagOverride: boolean;
      alertReason: string;
      createdAt: string;
    }>>('/api/notifications/doctor/alerts'),
};
