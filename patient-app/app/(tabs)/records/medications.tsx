import { View, Text, ScrollView, ActivityIndicator } from 'react-native';
import { useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../services/api/patientApi';
import { COLORS } from '../../../constants/colors';

export default function MedicationsScreen() {
  const user = useAuthStore(s => s.user);
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (user) patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Medication records unavailable')); }, [user]);
  if (!ehr && !error) return <View className="flex-1 items-center justify-center bg-background"><ActivityIndicator color={COLORS.PRIMARY} /></View>;
  return <ScrollView className="flex-1 bg-background p-4">
    <Text className="text-xl font-bold text-textPrimary mb-4">Documented Medications</Text>
    {error && <Text className="text-urgent">{error}</Text>}
    {!error && ehr?.medications.length === 0 && <Text className="text-textSecondary">No medication records were returned. This does not confirm that no medications are being taken.</Text>}
    {ehr?.medications.map(med => <View key={med.id} className="bg-card p-4 rounded-xl border border-border mb-3">
      <Text className="font-bold text-textPrimary text-lg">{med.name || 'Medication name unavailable'}</Text>
      <Text className="text-textSecondary mt-2">Status: {med.active ? 'Recorded active' : 'Recorded stopped'}</Text>
      <Text className="text-textSecondary">Dosage: {med.dosage || 'Unavailable'}</Text>
      <Text className="text-textSecondary">Frequency: {med.frequency || 'Unavailable'}</Text>
      <Text className="text-textSecondary">Start date: {med.startDate || 'Unavailable'}</Text>
    </View>)}
  </ScrollView>;
}
