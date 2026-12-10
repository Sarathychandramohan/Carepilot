import { View, Text, ScrollView, ActivityIndicator, TouchableOpacity, TextInput, Alert } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import {
  consultationApi,
  ConversationThreadResponse,
  PatientConsultationView,
} from '../../../services/api/consultationApi';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

export default function ConsultationDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const user = useAuthStore(s => s.user);
  const router = useRouter();
  const [consultation, setConsultation] = useState<PatientConsultationView | null>(null);
  const [thread, setThread] = useState<ConversationThreadResponse | null>(null);
  const [replyText, setReplyText] = useState('');
  const [sendingReply, setSendingReply] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id || !user) return;
    try {
      const [value, conv] = await Promise.all([
        consultationApi.getPatientConsultation(user.id, id),
        consultationApi.getConversationThread(id).catch(() => null),
      ]);
      setConsultation(value);
      setThread(conv);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Consultation unavailable');
    } finally {
      setLoading(false);
    }
  }, [id, user]);

  useEffect(() => {
    void load();
    const intervalMs = consultation?.thread_status === 'processing' ? 2500 : 5000;
    const interval = setInterval(() => {
      void load();
    }, intervalMs);
    return () => clearInterval(interval);
  }, [load, consultation?.thread_status]);

  const handleSendReply = async () => {
    const trimmed = replyText.trim();
    if (trimmed.length < 2 || !id || sendingReply) return;
    setSendingReply(true);
    try {
      const res = await consultationApi.sendFollowUpReply(id, trimmed);
      if (res?.isRedFlagOverride && res?.emergencyGuidance) {
        Alert.alert('Emergency guidance', res.emergencyGuidance);
      }
      setReplyText('');
      await load();
    } catch (err) {
      Alert.alert('Reply not saved', err instanceof Error ? err.message : 'Could not send follow-up');
    } finally {
      setSendingReply(false);
    }
  };

  if (loading) return (
    <View className="flex-1 items-center justify-center bg-background">
      <ActivityIndicator color={COLORS.PRIMARY} />
      <Text className="text-textSecondary mt-3">Loading consultation…</Text>
    </View>
  );

  if (error || !consultation) return (
    <View className="flex-1 items-center justify-center bg-background p-6">
      <Feather name="alert-circle" size={42} color={COLORS.TEXT_SECONDARY} />
      <Text className="text-textPrimary font-bold text-lg mt-4">Consultation unavailable</Text>
      <Text className="text-textSecondary text-center mt-2">{error || 'No consultation record was returned.'}</Text>
      <TouchableOpacity className="mt-6 bg-primary px-6 py-3 rounded-xl" onPress={() => router.push('/(tabs)/chat')}>
        <Text className="text-white font-medium">Back</Text>
      </TouchableOpacity>
    </View>
  );

  const delivered = consultation.thread_status === 'delivered';
  const rejected = consultation.thread_status === 'rejected';
  const emergencyText = thread?.emergencyGuidance || null;
  const extraReplies = (thread?.messages || []).filter(
    m => !m.id.startsWith('m-query-') && !m.id.startsWith('m-doc-')
  );

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <View className="bg-card p-4 rounded-2xl border border-border mb-4">
        <Text className="text-xs text-textSecondary">Consultation {consultation.consultation_id}</Text>
        <Text className="text-textPrimary font-semibold mt-2">{consultation.query_text}</Text>
        <Text className="text-xs text-textSecondary mt-2">
          Submitted {new Date(/([zZ]|[+-]\d{2}:?\d{2})$/.test(consultation.created_at) ? consultation.created_at : `${consultation.created_at}Z`).toLocaleString()}
        </Text>
      </View>

      {emergencyText && (
        <View className="bg-urgent/10 p-4 rounded-2xl border border-urgent/40 mb-4">
          <Text className="text-urgent font-bold">Emergency guidance</Text>
          <Text className="text-textPrimary mt-2 leading-6">{emergencyText}</Text>
        </View>
      )}

      {delivered ? (
        <View className="bg-success/10 p-4 rounded-2xl border border-success/30">
          <Text className="text-success font-bold">Clinician-approved response</Text>
          <Text className="text-textPrimary mt-3 leading-6">{consultation.final_response}</Text>
          {consultation.delivered_at && <Text className="text-textSecondary text-xs mt-3">Released {new Date(consultation.delivered_at).toLocaleString()}</Text>}
        </View>
      ) : rejected ? (
        <View className="bg-card p-4 rounded-2xl border border-border">
          <Text className="text-textPrimary font-bold">Consultation closed</Text>
          <Text className="text-textSecondary text-sm mt-2">{consultation.message || 'This consultation was closed by a clinician without a portal response.'}</Text>
        </View>
      ) : (
        <View className="bg-warning/10 p-4 rounded-2xl border border-warning/30">
          <Text className="text-warning font-bold">Pending clinician review</Text>
          <Text className="text-textSecondary text-sm mt-2">{consultation.message || 'No response has been released to the patient.'}</Text>
        </View>
      )}

      {extraReplies.length > 0 && (
        <View className="mt-4 space-y-3">
          {extraReplies.map(msg => (
            <View
              key={msg.id}
              className={`p-4 rounded-2xl border ${msg.role === 'doctor' ? 'bg-success/10 border-success/30' : 'bg-card border-border'}`}
            >
              <Text className="text-xs font-bold text-textSecondary uppercase">{msg.role === 'doctor' ? 'Clinician' : 'Your Follow-up'}</Text>
              <Text className="text-textPrimary mt-1 leading-6">{msg.content}</Text>
              <Text className="text-textSecondary text-[10px] mt-2">{new Date(msg.timestamp).toLocaleString()}</Text>
            </View>
          ))}
        </View>
      )}

      {delivered && (
        <View className="mt-5 bg-card p-4 rounded-2xl border border-border">
          <Text className="text-textPrimary font-semibold text-sm mb-2">Send Follow-up Question</Text>
          <TextInput
            value={replyText}
            onChangeText={setReplyText}
            placeholder="Ask a follow-up question for your clinician…"
            multiline
            className="border border-border rounded-xl p-3 text-textPrimary min-h-[72px]"
          />
          <TouchableOpacity
            onPress={() => void handleSendReply()}
            disabled={sendingReply || replyText.trim().length < 2}
            className={`mt-3 py-3 rounded-xl items-center ${sendingReply || replyText.trim().length < 2 ? 'bg-primary/40' : 'bg-primary'}`}
          >
            <Text className="text-white font-semibold">{sendingReply ? 'Sending…' : 'Send Follow-up'}</Text>
          </TouchableOpacity>
        </View>
      )}

      <View className="p-3 bg-card rounded-xl border border-border mt-5 flex-row items-start mb-8">
        <Feather name="info" size={14} color={COLORS.TEXT_SECONDARY} className="mr-2 mt-0.5" />
        <Text className="text-textSecondary text-xs flex-1">AI output is not shown here. Only a response explicitly reviewed and released by a clinician becomes available.</Text>
      </View>
    </ScrollView>
  );
}
