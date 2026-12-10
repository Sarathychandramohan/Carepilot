import { API_BASE_URL, apiClient, getAccessToken } from './apiClient';

export interface PatientListItem {
  id: string;
  firstName: string;
  lastName: string;
  gender: string | null;
  age: number | null;
  dateOfBirth: string | null;
  city: string | null;
  state: string | null;
  conditionsCount: number;
  medicationsCount: number;
}

export interface PatientEhrData {
  id: string;
  firstName: string;
  lastName: string;
  dateOfBirth: string | null;
  gender: string | null;
  age: number | null;
  address: string | null;
  city: string | null;
  state: string | null;
  conditionCounts?: {
    active: number;
    past: number;
    total: number;
    byCategory: Record<string, number>;
  };
  conditions: Array<{
    id: string;
    description: string;
    category?: 'disorder' | 'finding' | 'situation' | 'other';
    startDate: string | null;
    stopDate?: string | null;
    active: boolean;
  }>;
  medications: Array<{
    id: string;
    patientId: string;
    name: string;
    dosage: string | null;
    frequency: string | null;
    startDate: string;
    stopDate?: string | null;
    active: boolean;
    reasonDescription?: string;
  }>;
  labResults: Array<{
    id: string;
    patientId: string;
    testName: string;
    value: number | string | null;
    unit: string | null;
    date: string | null;
    isOutOfRange: boolean | null;
    referenceMin?: number;
    referenceMax?: number;
  }>;
  encounters: Array<{
    id: string;
    patientId: string;
    date: string;
    type: string;
    encounterClass: string;
    description: string;
    reasonDescription?: string;
  }>;
  allergies: Array<{
    id: string;
    description: string;
    severity?: string;
    type?: string;
  }>;
  allergyInformationStatus: 'available' | 'no_records_available';
  procedures: Array<{ id: string; description?: string | null; date?: string | null; reasonDescription?: string | null }>;
  carePlans: Array<{ id: string; description?: string | null; startDate?: string | null; stopDate?: string | null; active: boolean }>;
  immunizations: Array<{ id: string; description?: string | null; date?: string | null }>;
}

export interface PatientDocumentItem {
  id: string;
  patientId: string;
  filename: string;
  contentType: string;
  category: string;
  sizeBytes: number;
  createdAt: string;
}

export interface ExtractedDocumentTextResponse {
  id: string;
  patientId: string;
  filename: string;
  extractionStatus: string;
  extractionEngine: string | null;
  extractedAt: string | null;
  extractedText: string;
}

export const patientApi = {
  getPatients: (search?: string, limit = 50, offset = 0) =>
    apiClient.get<PatientListItem[]>('/api/patients', {
      params: { search, limit, offset },
    }),

  getPatientEhr: (patientId: string) =>
    apiClient.get<PatientEhrData>(`/api/patient/${patientId}/ehr`),

  listDocuments: (patientId: string) =>
    apiClient.get<PatientDocumentItem[]>(`/api/patient/${patientId}/documents`),

  getExtractedDocumentText: (patientId: string, documentId: string) =>
    apiClient.get<ExtractedDocumentTextResponse>(
      `/api/patient/${patientId}/documents/${documentId}/extracted-text`
    ),

  downloadDocument: async (patientId: string, documentId: string, filename: string): Promise<void> => {
    const token = await getAccessToken();
    const resp = await fetch(`${API_BASE_URL}/api/patient/${patientId}/documents/${documentId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new Error(`Could not download document (HTTP ${resp.status})`);
    }
    const blob = await resp.blob();
    const url = window.URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.URL.revokeObjectURL(url);
  },
};
