import { Linking, Platform, Share } from 'react-native';
import { getAccessToken } from '../auth/tokenStorage';
import { API_BASE_URL, apiClient } from './apiClient';

export interface PatientDocumentItem {
  id: string;
  patientId: string;
  filename: string;
  contentType: string;
  category: string;
  sizeBytes: number;
  createdAt: string;
}

export interface ExtractedTextResponse {
  id: string;
  patientId: string;
  filename: string;
  extractionStatus: string;
  extractionEngine: string | null;
  extractedAt: string | null;
  extractedText: string;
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

  deleteDocument: (patientId: string, documentId: string) =>
    apiClient.delete<{ deleted: boolean; id: string }>(`/api/patient/${patientId}/documents/${documentId}`),

  getExtractedText: (patientId: string, documentId: string) =>
    apiClient.get<ExtractedTextResponse>(`/api/patient/${patientId}/documents/${documentId}/extracted-text`),

  downloadDocument: async (patientId: string, documentId: string, filename: string): Promise<void> => {
    const endpoint = `/api/patient/${patientId}/documents/${documentId}/download`;
    if (Platform.OS === 'web' && typeof window !== 'undefined') {
      const blob = await apiClient.fetchBlob(endpoint);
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

    const token = await getAccessToken();
    const { File, Paths } = await import('expo-file-system');
    const safeName = filename.replace(/[/\\]/g, '_') || 'document';
    const destination = new File(Paths.cache, safeName);
    const downloaded = await File.downloadFileAsync(`${API_BASE_URL}${endpoint}`, destination, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      idempotent: true,
    });

    try {
      await Share.share({ url: downloaded.uri, title: safeName, message: safeName });
    } catch {
      await Linking.openURL(downloaded.uri);
    }
  },
};
