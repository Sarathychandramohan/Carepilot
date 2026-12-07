import { View, Text, ScrollView, ActivityIndicator } from 'react-native';
import { useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../services/api/patientApi';
import { COLORS } from '../../../constants/colors';

export default function ConditionsScreen() {
  const user = useAuthStore(s => s.user);
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Records unavailable'));
    }
  }, [user]);

  if (!ehr && !error) {
    return (
      <View className="flex-1 items-center justify-center bg-background">
        <ActivityIndicator color={COLORS.PRIMARY} />
      </View>
    );
  }

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <Text className="text-xl font-bold text-textPrimary mb-4">Conditions &amp; Allergies</Text>
      {error && <Text className="text-urgent mb-4">{error}</Text>}

      <Text className="text-sm font-bold text-textSecondary uppercase mb-2">Documented Conditions</Text>
      {!error && ehr?.conditions.length === 0 && (
        <View className="bg-card p-4 rounded-xl border border-border mb-5">
          <Text className="text-textSecondary text-sm">No condition records were returned. This is not a verified negative finding.</Text>
        </View>
      )}
      {ehr?.conditions.map(c => (
        <View key={c.id} className="bg-card p-4 rounded-xl border border-border mb-3">
          <Text className="font-bold text-textPrimary">{c.description || 'Condition unavailable'}</Text>
          <Text className="text-textSecondary text-xs mt-1">
            {c.active ? 'Recorded active' : 'Historical'} · Start: {c.startDate || 'Unavailable'}
          </Text>
        </View>
      ))}

      <Text className="text-sm font-bold text-textSecondary uppercase mt-4 mb-2">Allergy Information</Text>
      {!error && ehr?.allergies.length === 0 && (
        <View className="bg-card p-4 rounded-xl border border-border mb-8">
          <Text className="text-textSecondary text-sm">No allergy records were returned; this does not establish NKDA.</Text>
        </View>
      )}
      {ehr?.allergies.map(a => (
        <View key={a.id} className="bg-card p-4 rounded-xl border border-border mb-3">
          <Text className="font-bold text-textPrimary">{a.description || 'Allergy unavailable'}</Text>
          <Text className="text-textSecondary text-xs mt-1">
            Severity: {a.severity || 'Unavailable'} · Type: {a.type || 'Unavailable'}
          </Text>
        </View>
      ))}
    </ScrollView>
  );
}
