import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator, Alert, Modal, Platform } from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import * as DocumentPicker from 'expo-document-picker';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';
import { useAuthStore } from '../../../store/authStore';
import { documentApi, ExtractedTextResponse, PatientDocumentItem } from '../../../services/api/documentApi';

async function uriToBase64(uri: string): Promise<string> {
  const response = await fetch(uri);
  const blob = await response.blob();
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      const commaIdx = result.indexOf(',');
      resolve(commaIdx >= 0 ? result.slice(commaIdx + 1) : result);
    };
    reader.onerror = () => reject(new Error('Could not read selected file'));
    reader.readAsDataURL(blob);
  });
}

export default function DocumentsScreen() {
  const user = useAuthStore(s => s.user);
  const [docs, setDocs] = useState<PatientDocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [previewDoc, setPreviewDoc] = useState<ExtractedTextResponse | null>(null);
  const [previewLoadingId, setPreviewLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDocs = useCallback(async () => {
    if (!user) return;
    try {
      const rows = await documentApi.listDocuments(user.id);
      setDocs(rows);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Documents unavailable');
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const handleUpload = async () => {
    if (!user || uploading) return;
    try {
      const picked = await DocumentPicker.getDocumentAsync({
        type: ['application/pdf', 'image/*', 'text/plain', 'text/csv'],
        copyToCacheDirectory: true,
      });
      if (picked.canceled || !picked.assets?.length) return;
      const asset = picked.assets[0];
      setUploading(true);
      const base64 = await uriToBase64(asset.uri);
      await documentApi.uploadDocument(user.id, {
        filename: asset.name || 'document.pdf',
        content_type: asset.mimeType || 'application/octet-stream',
        category: 'other',
        content_base64: base64,
      });
      await loadDocs();
    } catch (err) {
      Alert.alert('Upload failed', err instanceof Error ? err.message : 'Could not upload document');
    } finally {
      setUploading(false);
    }
  };

  const handleDownload = async (doc: PatientDocumentItem) => {
    if (!user || downloadingId) return;
    setDownloadingId(doc.id);
    try {
      await documentApi.downloadDocument(user.id, doc.id, doc.filename);
    } catch (err) {
      Alert.alert('Download unavailable', err instanceof Error ? err.message : 'Could not download file');
    } finally {
      setDownloadingId(null);
    }
  };

  const handleViewText = async (doc: PatientDocumentItem) => {
    if (!user || previewLoadingId) return;
    setPreviewLoadingId(doc.id);
    try {
      const result = await documentApi.getExtractedText(user.id, doc.id);
      setPreviewDoc(result);
    } catch (err) {
      Alert.alert('Text preview unavailable', err instanceof Error ? err.message : 'Could not load extracted text');
    } finally {
      setPreviewLoadingId(null);
    }
  };

  const performDelete = async (doc: PatientDocumentItem) => {
    if (!user || deletingId) return;
    setDeletingId(doc.id);
    try {
      await documentApi.deleteDocument(user.id, doc.id);
      setDocs(prev => prev.filter(item => item.id !== doc.id));
    } catch (err) {
      Alert.alert('Delete failed', err instanceof Error ? err.message : 'Could not delete document');
    } finally {
      setDeletingId(null);
    }
  };

  const confirmDelete = (doc: PatientDocumentItem) => {
    if (Platform.OS === 'web' && typeof window !== 'undefined') {
      if (window.confirm(`Delete "${doc.filename}"?`)) {
        void performDelete(doc);
      }
      return;
    }
    Alert.alert('Delete Document', `Remove "${doc.filename}" from your portal?`, [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Delete', style: 'destructive', onPress: () => void performDelete(doc) },
    ]);
  };

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <View className="flex-row items-center justify-between mb-4">
        <Text className="text-xl font-bold text-textPrimary">Medical Documents</Text>
        <TouchableOpacity
          onPress={() => void handleUpload()}
          disabled={uploading}
          className={`px-4 py-2 rounded-xl flex-row items-center ${uploading ? 'bg-primary/50' : 'bg-primary'}`}
        >
          <Feather name="upload" size={16} color="white" />
          <Text className="text-white font-semibold text-xs ml-2">{uploading ? 'Uploading…' : 'Upload'}</Text>
        </TouchableOpacity>
      </View>

      {loading && <ActivityIndicator color={COLORS.PRIMARY} />}
      {error && (
        <View className="bg-urgent/10 border border-urgent/30 p-4 rounded-xl mb-4">
          <Text className="text-urgent font-semibold">Documents unavailable</Text>
          <Text className="text-textSecondary text-xs mt-1">{error}</Text>
        </View>
      )}

      {!loading && !error && docs.length === 0 && (
        <View className="bg-card p-6 rounded-xl border border-border items-center justify-center py-10 shadow-sm">
          <Feather name="folder" size={40} color={COLORS.TEXT_SECONDARY} className="mb-3" />
          <Text className="text-textPrimary font-semibold text-base mb-1">No uploaded documents</Text>
          <Text className="text-textSecondary text-xs text-center">
            Upload a PDF, image, or lab report (max 10 MB) to store it in your portal record.
          </Text>
        </View>
      )}

      {docs.map(doc => (
        <View key={doc.id} className="bg-card p-4 rounded-xl border border-border mb-3 flex-row items-center justify-between">
          <View className="flex-1 mr-3">
            <Text className="text-textPrimary font-semibold">{doc.filename}</Text>
            <Text className="text-textSecondary text-xs mt-1">
              {doc.category} · {(doc.sizeBytes / 1024).toFixed(1)} KB · {new Date(doc.createdAt).toLocaleDateString()}
            </Text>
          </View>
          <View className="flex-row items-center gap-2">
            <TouchableOpacity
              onPress={() => void handleViewText(doc)}
              disabled={previewLoadingId === doc.id}
              className="p-2 rounded-lg bg-slate-100"
              accessibilityLabel={`View extracted text for ${doc.filename}`}
            >
              {previewLoadingId === doc.id ? (
                <ActivityIndicator size="small" color={COLORS.PRIMARY} />
              ) : (
                <Feather name="file-text" size={18} color={COLORS.TEXT_SECONDARY} />
              )}
            </TouchableOpacity>
            <TouchableOpacity
              onPress={() => void handleDownload(doc)}
              disabled={downloadingId === doc.id}
              className="p-2 rounded-lg bg-primary/10"
              accessibilityLabel={`Download ${doc.filename}`}
            >
              {downloadingId === doc.id ? (
                <ActivityIndicator size="small" color={COLORS.PRIMARY} />
              ) : (
                <Feather name="download" size={18} color={COLORS.PRIMARY} />
              )}
            </TouchableOpacity>
            <TouchableOpacity
              onPress={() => confirmDelete(doc)}
              disabled={deletingId === doc.id}
              className="p-2 rounded-lg bg-urgent/10"
              accessibilityLabel={`Delete ${doc.filename}`}
            >
              {deletingId === doc.id ? (
                <ActivityIndicator size="small" color={COLORS.URGENT} />
              ) : (
                <Feather name="trash-2" size={18} color={COLORS.URGENT} />
              )}
            </TouchableOpacity>
          </View>
        </View>
      ))}

      <Modal visible={Boolean(previewDoc)} animationType="slide" transparent onRequestClose={() => setPreviewDoc(null)}>
        <View className="flex-1 bg-black/50 justify-center p-4">
          <View className="bg-card rounded-2xl p-4 max-h-[80%] border border-border">
            <View className="flex-row items-center justify-between mb-2">
              <Text className="text-base font-bold text-textPrimary flex-1 mr-2" numberOfLines={1}>
                {previewDoc?.filename}
              </Text>
              <TouchableOpacity onPress={() => setPreviewDoc(null)} className="px-3 py-1 rounded-lg bg-slate-100">
                <Text className="text-xs font-semibold text-textPrimary">Close</Text>
              </TouchableOpacity>
            </View>
            <Text className="text-xs text-textSecondary mb-3">
              Status: {previewDoc?.extractionStatus}
              {previewDoc?.extractionEngine ? ` · Engine: ${previewDoc.extractionEngine}` : ''}
            </Text>
            <ScrollView className="bg-background rounded-xl p-3 border border-border max-h-96">
              <Text className="text-xs text-textPrimary leading-5">
                {previewDoc?.extractedText?.trim()
                  ? previewDoc.extractedText
                  : 'No extracted text available yet for this document.'}
              </Text>
            </ScrollView>
          </View>
        </View>
      </Modal>
    </ScrollView>
  );
}
