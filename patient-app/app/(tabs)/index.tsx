import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator, RefreshControl } from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import { useAuthStore } from '../../store/authStore';
import { consultationApi, PatientConsultationView } from '../../services/api/consultationApi';
import { notificationApi } from '../../services/api/notificationApi';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../constants/colors';
import { useRouter } from 'expo-router';

export default function HomeScreen() {
  const user = useAuthStore(s => s.user);
  const router = useRouter();
  const [recent, setRecent] = useState<PatientConsultationView | null>(null);
  const [notificationCount, setNotificationCount] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!user) return;
    try {
      const [consultations, notifications] = await Promise.all([
        consultationApi.listPatientConsultations(user.id, 1),
        notificationApi.getNotifications(user.id),
      ]);
      setRecent(consultations[0] || null);
      setNotificationCount(notifications.length);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Portal data unavailable');
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void loadData();
    const timer = setInterval(() => {
      void loadData();
    }, 10000);
    return () => clearInterval(timer);
  }, [loadData]);

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      await loadData();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <ScrollView
      className="flex-1 bg-background p-4"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void onRefresh()} />}
    >
      <View className="flex-row items-center justify-between mb-6">
        <View>
          <Text className="text-2xl font-bold text-textPrimary">Hello, {user?.displayName || 'Patient'}</Text>
          <Text className="text-textSecondary text-xs mt-0.5">Secure patient portal</Text>
        </View>
        <TouchableOpacity onPress={() => router.push('/notifications')} className="p-2.5 bg-card rounded-full border border-border relative">
          <Feather name="bell" size={20} color={COLORS.TEXT_PRIMARY} />
          {notificationCount !== null && notificationCount > 0 && (
            <View className="absolute -top-1 -right-1 bg-primary min-w-4 h-4 px-1 rounded-full items-center justify-center">
              <Text className="text-white text-[10px] font-bold">{notificationCount}</Text>
            </View>
          )}
        </TouchableOpacity>
      </View>

      <TouchableOpacity className="bg-primary p-4 rounded-xl flex-row items-center justify-between mb-6" onPress={() => router.push('/(tabs)/chat')}>
        <View><Text className="text-white font-semibold text-lg">New Consultation</Text><Text className="text-white/80 mt-1">Submit a question for clinician review</Text></View>
        <Feather name="arrow-right" size={24} color="white" />
      </TouchableOpacity>

      {loading && <ActivityIndicator color={COLORS.PRIMARY} />}
      {error && <View className="bg-urgent/10 border border-urgent/30 p-4 rounded-xl"><Text className="text-urgent font-semibold">Portal data unavailable</Text><Text className="text-textSecondary text-xs mt-1">{error}</Text></View>}
      {!loading && !error && !recent && <View className="bg-card p-4 rounded-xl border border-border"><Text className="text-textSecondary">No consultations have been submitted.</Text></View>}
      {recent && (
        <View className="bg-card p-4 rounded-xl border border-border mb-6">
          <View className="flex-row items-center justify-between mb-2">
            <Text className="font-semibold text-textPrimary">Recent Consultation</Text>
            <Text className="text-xs text-textSecondary">{recent.thread_status.replace('_', ' ').toUpperCase()}</Text>
          </View>
          <Text className="text-textSecondary mb-3" numberOfLines={2}>{recent.query_text}</Text>
          <TouchableOpacity onPress={() => router.push(`/(tabs)/chat/${recent.consultation_id}` as any)}><Text className="text-primary font-medium">View Details</Text></TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}
