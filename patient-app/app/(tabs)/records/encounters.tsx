import { View, Text, ScrollView, ActivityIndicator } from 'react-native';
import { useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../services/api/patientApi';
import { COLORS } from '../../../constants/colors';

export default function EncountersScreen() {
  const user = useAuthStore(s => s.user);
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (user) patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Encounter records unavailable')); }, [user]);
  if (!ehr && !error) return <View className="flex-1 items-center justify-center bg-background"><ActivityIndicator color={COLORS.PRIMARY} /></View>;
  return <ScrollView className="flex-1 bg-background p-4"><Text className="text-xl font-bold text-textPrimary mb-4">Clinical Encounters</Text>
    {error && <Text className="text-urgent">{error}</Text>}
    {!error && ehr?.encounters.length === 0 && <Text className="text-textSecondary">No encounter records were returned. This is not a negative clinical finding.</Text>}
    {ehr?.encounters.map(e => <View key={e.id} className="bg-card p-4 rounded-xl border border-border mb-3"><Text className="font-bold text-textPrimary">{e.description || e.encounterClass || 'Description unavailable'}</Text><Text className="text-textSecondary text-xs mt-1">{e.date || 'Date unavailable'} · {e.reasonDescription || 'Reason unavailable'}</Text></View>)}
  </ScrollView>;
}
