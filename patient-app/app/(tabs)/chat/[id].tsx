import { View, Text, ScrollView, ActivityIndicator, TouchableOpacity } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { consultationApi, PatientConsultationView } from '../../../services/api/consultationApi';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

export default function ConsultationDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const user = useAuthStore(s => s.user);
  const router = useRouter();
  const [consultation, setConsultation] = useState<PatientConsultationView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id || !user) return;
    let mounted = true;
    const load = async () => {
      try {
        const value = await consultationApi.getPatientConsultation(user.id, id);
        if (mounted) {
          setConsultation(value);
          setError(null);
          setLoading(false);
        }
      } catch (err) {
        if (mounted) {
          setError(err instanceof Error ? err.message : 'Consultation unavailable');
          setLoading(false);
        }
      }
    };
    load();
    const interval = setInterval(load, 5000);
    return () => { mounted = false; clearInterval(interval); };
  }, [id, user]);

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
  return (
    <ScrollView className="flex-1 bg-background p-4">
      <View className="bg-card p-4 rounded-2xl border border-border mb-4">
        <Text className="text-xs text-textSecondary">Consultation {consultation.consultation_id}</Text>
        <Text className="text-textPrimary font-semibold mt-2">{consultation.query_text}</Text>
        <Text className="text-xs text-textSecondary mt-2">Submitted {new Date(consultation.created_at).toLocaleString()}</Text>
      </View>

      {delivered ? (
        <>
          {consultation.message && (
            <View className="bg-urgent/10 p-4 rounded-2xl border border-urgent/30 mb-4">
              <Text className="text-urgent font-bold">Emergency guidance</Text>
              <Text className="text-textPrimary mt-2 leading-6">{consultation.message}</Text>
            </View>
          )}
          <View className="bg-success/10 p-4 rounded-2xl border border-success/30">
            <Text className="text-success font-bold">Clinician-approved response</Text>
            <Text className="text-textPrimary mt-3 leading-6">{consultation.final_response}</Text>
            {consultation.delivered_at && <Text className="text-textSecondary text-xs mt-3">Released {new Date(consultation.delivered_at).toLocaleString()}</Text>}
          </View>
        </>
      ) : (
        <View className="bg-warning/10 p-4 rounded-2xl border border-warning/30">
          <Text className="text-warning font-bold">Pending clinician review</Text>
          <Text className="text-textSecondary text-sm mt-2">{consultation.message || 'No response has been released to the patient.'}</Text>
        </View>
      )}

      <View className="p-3 bg-card rounded-xl border border-border mt-5 flex-row items-start">
        <Feather name="info" size={14} color={COLORS.TEXT_SECONDARY} className="mr-2 mt-0.5" />
        <Text className="text-textSecondary text-xs flex-1">AI output is not shown here. Only a response explicitly reviewed and released by a clinician becomes available.</Text>
      </View>
    </ScrollView>
  );
}
