import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator } from 'react-native';
import { useEffect, useState } from 'react';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../services/api/patientApi';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

export default function ProfileScreen() {
  const { user, logout } = useAuthStore();
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (user) patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Profile unavailable')); }, [user]);
  if (!ehr && !error) return <View className="flex-1 items-center justify-center bg-background"><ActivityIndicator color={COLORS.PRIMARY} /></View>;
  return <ScrollView className="flex-1 bg-background p-4">
    <View className="bg-card p-6 rounded-xl border border-border mb-6 items-center">
      <Text className="text-xl font-bold text-textPrimary">{ehr ? `${ehr.firstName} ${ehr.lastName}` : user?.displayName}</Text><Text className="text-textSecondary">ID: {user?.id}</Text>
    </View>
    {error ? <Text className="text-urgent mb-6">{error}</Text> : <View className="bg-card rounded-xl border border-border mb-6 p-4">
      <Text className="font-semibold text-textPrimary mb-3">Personal Information</Text>
      <Text className="text-textSecondary mb-2">Date of Birth: {ehr?.dateOfBirth || 'Unavailable'}</Text>
      <Text className="text-textSecondary mb-2">Gender: {ehr?.gender || 'Unavailable'}</Text>
      <Text className="text-textSecondary">Age: {ehr?.age ?? 'Unavailable'}</Text>
    </View>}
    <TouchableOpacity className="bg-card p-4 rounded-xl border border-urgent items-center flex-row justify-center mb-8" onPress={() => void logout()}><Feather name="log-out" size={20} color={COLORS.URGENT} className="mr-2" /><Text className="text-urgent font-semibold">Sign Out</Text></TouchableOpacity>
  </ScrollView>;
}
