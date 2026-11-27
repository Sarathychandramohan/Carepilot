import { Platform } from 'react-native';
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

  downloadDocument: async (patientId: string, documentId: string, filename: string): Promise<void> => {
    const blob = await apiClient.fetchBlob(`/api/patient/${patientId}/documents/${documentId}/download`);
    if (Platform.OS === 'web' && typeof window !== 'undefined') {
      const url = window.URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.URL.revokeObjectURL(url);
      return;
    }
    throw new Error('Direct file saving is currently supported in the web portal');
  },
};
