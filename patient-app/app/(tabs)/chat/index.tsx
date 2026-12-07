import { View, Text, ScrollView, TextInput, TouchableOpacity, KeyboardAvoidingView, Platform, Alert, ActivityIndicator } from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { consultationApi, PatientConsultationView } from '../../../services/api/consultationApi';
import { useRouter } from 'expo-router';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

const QUICK_PROMPTS = [
  'Please explain my latest lab results and whether anything is abnormal.',
  'Can you review my current active medications and side-effect precautions?',
  'I would like to check on scheduling a follow-up visit.',
];

export default function ChatScreen() {
  const [query, setQuery] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [consultations, setConsultations] = useState<PatientConsultationView[]>([]);
  const user = useAuthStore(s => s.user);
  const router = useRouter();

  const loadHistory = useCallback(async () => {
    if (!user) return;
    try {
      const rows = await consultationApi.listPatientConsultations(user.id, 10);
      setConsultations(rows);
    } catch {
      // History list is supplementary; composer stays usable
    }
  }, [user]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const handleSend = async () => {
    if (!query.trim() || !user || isSubmitting) return;
    setIsSubmitting(true);

    try {
      const res = await consultationApi.submitConsultation(user.id, query.trim());
      if (!res?.consultation_id) throw new Error('Consultation was not saved');
      if (res.is_red_flag_override && res.emergency_guidance) {
        Alert.alert('Emergency guidance', res.emergency_guidance);
      }
      setQuery('');
      void loadHistory();
      router.push(`/(tabs)/chat/${res.consultation_id}` as any);
    } catch (err) {
      Alert.alert('Request not saved', err instanceof Error ? err.message : 'The consultation service is unavailable.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <KeyboardAvoidingView
      className="flex-1 bg-background"
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      keyboardVerticalOffset={90}
    >
      <ScrollView className="flex-1 p-4">
        <View className="bg-card p-4 rounded-xl border border-border mb-4">
          <Text className="text-textPrimary font-semibold mb-2">CarePilot AI Assistant</Text>
          <Text className="text-textSecondary text-sm">
            Describe your symptoms or ask a question about your health. Your message undergoes clinical triage, EHR/medical-knowledge grounding, and clinician review before any response is released.
          </Text>
          <View className="flex-row flex-wrap mt-3 gap-2">
            {QUICK_PROMPTS.map((prompt) => (
              <TouchableOpacity
                key={prompt}
                onPress={() => setQuery(prompt)}
                className="bg-background border border-border px-3 py-1.5 rounded-full"
              >
                <Text className="text-xs text-primary">{prompt}</Text>
              </TouchableOpacity>
            ))}
          </View>
        </View>

        {isSubmitting && (
          <View className="bg-primary/10 border border-primary/30 p-3 rounded-xl mb-4 flex-row items-center">
            <ActivityIndicator color={COLORS.PRIMARY} size="small" />
            <Text className="text-primary text-xs font-medium ml-2">
              Analyzing EHR context, medical knowledge base, and safety triage…
            </Text>
          </View>
        )}

        {consultations.length > 0 && (
          <View className="mb-4">
            <Text className="text-sm font-bold text-textPrimary mb-2">Your Consultations</Text>
            {consultations.map(item => (
              <TouchableOpacity
                key={item.consultation_id}
                onPress={() => router.push(`/(tabs)/chat/${item.consultation_id}` as any)}
                className="bg-card p-4 rounded-xl border border-border mb-2"
              >
                <View className="flex-row items-center justify-between mb-1">
                  <Text className="text-xs font-semibold text-primary uppercase">
                    {item.thread_status.replace('_', ' ')}
                  </Text>
                  <Text className="text-[11px] text-textSecondary">
                    {new Date(item.created_at).toLocaleDateString()}
                  </Text>
                </View>
                <Text className="text-textPrimary text-sm" numberOfLines={2}>
                  {item.query_text}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
        )}
      </ScrollView>

      <View className="p-4 bg-card border-t border-border flex-row items-end">
        <TextInput
          className="flex-1 border border-border rounded-xl p-3 max-h-32 text-textPrimary bg-background mr-2"
          placeholder="Describe your issue..."
          value={query}
          onChangeText={setQuery}
          multiline
        />
        <TouchableOpacity
          className={`h-12 w-12 rounded-xl items-center justify-center ${!query.trim() || isSubmitting ? 'bg-primary/40' : 'bg-primary'}`}
          onPress={handleSend}
          disabled={!query.trim() || isSubmitting}
        >
          <Feather name="send" size={20} color="white" />
        </TouchableOpacity>
      </View>
    </KeyboardAvoidingView>
  );
}
