import { apiClient } from './apiClient';

export interface PatientDocumentItem {
  id: string;
  patientId: string;
  filename: string;
  contentType: string;
  category: string;
  sizeBytes: number;
  createdAt: string;
}

export const documentApi = {
  listDocuments: (patientId: string) =>
    apiClient.get<PatientDocumentItem[]>(`/api/patient/${patientId}/documents`),

  uploadDocument: (
    patientId: string,
    payload: {
      filename: string;
      content_type: string;
      category: string;
      content_base64: string;
    }
  ) => apiClient.post<PatientDocumentItem>(`/api/patient/${patientId}/documents`, payload),
};
