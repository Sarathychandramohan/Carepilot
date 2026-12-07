import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator, Alert } from 'react-native';
import { useEffect, useMemo, useState } from 'react';
import { useRouter } from 'expo-router';
import { useAuthStore } from '../../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../../services/api/patientApi';
import { consultationApi } from '../../../../services/api/consultationApi';
import { trendApi, LabTrendResponse } from '../../../../services/api/trendApi';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../../constants/colors';

export default function LabsScreen() {
  const user = useAuthStore(s => s.user);
  const router = useRouter();
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [trend, setTrend] = useState<LabTrendResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!user) return;
    patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Lab records unavailable'));
  }, [user]);

  const groups = useMemo(() => {
    const grouped = new Map<string, PatientEhrData['labResults']>();
    for (const lab of ehr?.labResults || []) {
      if (!lab.testName) continue;
      grouped.set(lab.testName, [...(grouped.get(lab.testName) || []), lab]);
    }
    for (const rows of grouped.values()) rows.sort((a, b) => (a.date || '').localeCompare(b.date || ''));
    return [...grouped.entries()];
  }, [ehr]);
  const current = groups.find(([name]) => name === selectedName) || groups[0];
  const currentName = current?.[0] || null;

  useEffect(() => {
    if (!user || !currentName) {
      setTrend(null);
      return;
    }
    trendApi.getTrends(user.id, currentName).then(setTrend).catch(() => setTrend(null));
  }, [user, currentName]);

  const askAboutResults = async () => {
    if (!user || !current || submitting) return;
    setSubmitting(true);
    try {
      const response = await consultationApi.submitConsultation(user.id, `Please review and explain my documented ${current[0]} laboratory results.`);
      router.push(`/(tabs)/chat/${response.consultation_id}` as any);
    } catch (err) {
      Alert.alert('Request not saved', err instanceof Error ? err.message : 'Consultation service unavailable');
    } finally { setSubmitting(false); }
  };

  if (!ehr && !error) return <View className="flex-1 items-center justify-center bg-background"><ActivityIndicator color={COLORS.PRIMARY} /></View>;
  return <ScrollView className="flex-1 bg-background p-4">
    <Text className="text-2xl font-bold text-textPrimary">My Lab Results</Text>
    <Text className="text-textSecondary text-xs mt-1 mb-4">Documented source results, empirical trend direction, and dates; no values are inferred.</Text>
    {error && <View className="bg-urgent/10 p-4 rounded-xl"><Text className="text-urgent">{error}</Text></View>}
    {!error && groups.length === 0 && <View className="bg-card p-5 rounded-xl border border-border"><Text className="text-textSecondary">No laboratory records were returned. This is not a negative clinical finding.</Text></View>}
    {groups.length > 0 && <>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} className="mb-4">
        {groups.map(([name]) => <TouchableOpacity key={name} onPress={() => setSelectedName(name)} className={`mr-2 px-3 py-2 rounded-xl border ${current?.[0] === name ? 'bg-primary border-primary' : 'bg-card border-border'}`}><Text className={current?.[0] === name ? 'text-white font-bold' : 'text-textPrimary'}>{name}</Text></TouchableOpacity>)}
      </ScrollView>
      <View className="bg-card p-5 rounded-2xl border border-border mb-6">
        <View className="flex-row items-center justify-between mb-3">
          <Text className="text-textPrimary font-bold text-lg flex-1 pr-2">{current?.[0]}</Text>
          {trend?.trendDirection && (
            <View className={`px-2.5 py-1 rounded-full ${trend.trendDirection === 'rising' ? 'bg-warning/10' : trend.trendDirection === 'falling' ? 'bg-primary/10' : 'bg-success/10'}`}>
              <Text className="text-xs font-bold text-textPrimary uppercase">Trend: {trend.trendDirection}</Text>
            </View>
          )}
        </View>
        {trend && (trend.referenceMin != null || trend.referenceMax != null) && (
          <Text className="text-textSecondary text-xs mb-3">
            Reference range: {trend.referenceMin ?? '—'} – {trend.referenceMax ?? '—'} {trend.unit || ''}
          </Text>
        )}
        {(current?.[1] || []).map((reading, index, rows) => <View key={reading.id} className="flex-row justify-between p-3 mb-2 bg-background rounded-xl border border-border">
          <View><Text className="text-textPrimary font-semibold">{reading.value ?? 'Value unavailable'} {reading.unit || ''}</Text><Text className="text-textSecondary text-xs">{reading.date || 'Date unavailable'}</Text></View>
          <Text className={`text-xs ${reading.isOutOfRange ? 'text-urgent' : 'text-textSecondary'}`}>{reading.isOutOfRange === true ? 'Flagged abnormal in source' : reading.isOutOfRange === false ? 'No abnormal flag in source' : 'Abnormal flag unavailable'}{index === rows.length - 1 ? ' · Latest' : ''}</Text>
        </View>)}
        <Text className="text-textSecondary text-[10px] mt-2">Reference limits are shown only when supplied by the source record. Result interpretation requires clinician review.</Text>
        <TouchableOpacity disabled={submitting} onPress={askAboutResults} className="bg-primary py-3.5 px-4 rounded-xl flex-row items-center justify-center mt-4">
          <Feather name="message-circle" size={16} color="white" className="mr-2" /><Text className="text-white font-bold text-xs">{submitting ? 'Submitting…' : 'Ask About These Results'}</Text>
        </TouchableOpacity>
      </View>
    </>}
  </ScrollView>;
}
