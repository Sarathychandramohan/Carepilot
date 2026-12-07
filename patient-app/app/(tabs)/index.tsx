import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator, RefreshControl } from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import { useAuthStore } from '../../store/authStore';
import { consultationApi, PatientConsultationView } from '../../services/api/consultationApi';
import { notificationApi } from '../../services/api/notificationApi';
import { Feather, MaterialCommunityIcons } from '@expo/vector-icons';
import { COLORS } from '../../constants/colors';
import { BrandLogo } from '../../components/BrandLogo';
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
      <View className="flex-row items-center justify-between mb-5">
        <BrandLogo size="sm" subtitle={`Welcome, ${user?.displayName || 'Patient'}`} />
        <TouchableOpacity onPress={() => router.push('/notifications')} className="p-2.5 bg-card rounded-full border border-border relative shadow-sm">
          <Feather name="bell" size={20} color={COLORS.TEXT_PRIMARY} />
          {notificationCount !== null && notificationCount > 0 && (
            <View className="absolute -top-1 -right-1 bg-primary min-w-4 h-4 px-1 rounded-full items-center justify-center">
              <Text className="text-white text-[10px] font-bold">{notificationCount}</Text>
            </View>
          )}
        </TouchableOpacity>
      </View>

      <TouchableOpacity className="bg-primary p-5 rounded-2xl flex-row items-center justify-between mb-5 shadow-sm" onPress={() => router.push('/(tabs)/chat')}>
        <View className="flex-1 pr-3">
          <Text className="text-white font-bold text-lg" style={{ fontFamily: 'Inter_700Bold' }}>
            New Clinical Consultation
          </Text>
          <Text className="text-white/85 text-xs mt-1" style={{ fontFamily: 'Inter_400Regular' }}>
            Ask about symptoms, medications, or labs — grounded in your EHR &amp; reviewed by your doctor.
          </Text>
        </View>
        <View className="bg-white/20 p-2.5 rounded-xl">
          <Feather name="arrow-right" size={22} color="white" />
        </View>
      </TouchableOpacity>

      <View className="flex-row justify-between mb-5">
        <TouchableOpacity
          onPress={() => router.push('/(tabs)/records/labs')}
          className="bg-card w-[48%] p-4 rounded-2xl border border-border flex-row items-center"
        >
          <View className="bg-primary/10 p-2.5 rounded-xl mr-3">
            <MaterialCommunityIcons name="flask-outline" size={22} color={COLORS.PRIMARY} />
          </View>
          <View className="flex-1">
            <Text className="text-textPrimary font-semibold text-sm" style={{ fontFamily: 'Inter_600SemiBold' }}>Lab Trends</Text>
            <Text className="text-textSecondary text-[11px]">View ranges</Text>
          </View>
        </TouchableOpacity>

        <TouchableOpacity
          onPress={() => router.push('/(tabs)/appointments')}
          className="bg-card w-[48%] p-4 rounded-2xl border border-border flex-row items-center"
        >
          <View className="bg-secondary/10 p-2.5 rounded-xl mr-3">
            <Feather name="calendar" size={20} color={COLORS.SECONDARY} />
          </View>
          <View className="flex-1">
            <Text className="text-textPrimary font-semibold text-sm" style={{ fontFamily: 'Inter_600SemiBold' }}>Follow-ups</Text>
            <Text className="text-textSecondary text-[11px]">Visit proposals</Text>
          </View>
        </TouchableOpacity>
      </View>

      {loading && <ActivityIndicator color={COLORS.PRIMARY} />}
      {error && <View className="bg-urgent/10 border border-urgent/30 p-4 rounded-xl"><Text className="text-urgent font-semibold">Portal data unavailable</Text><Text className="text-textSecondary text-xs mt-1">{error}</Text></View>}
      {!loading && !error && !recent && <View className="bg-card p-4 rounded-2xl border border-border"><Text className="text-textSecondary">No consultations have been submitted.</Text></View>}
      {recent && (
        <View className="bg-card p-4 rounded-2xl border border-border mb-6">
          <View className="flex-row items-center justify-between mb-2">
            <Text className="font-semibold text-textPrimary" style={{ fontFamily: 'Inter_600SemiBold' }}>Recent Consultation</Text>
            <View className={`px-2.5 py-0.5 rounded-full ${recent.thread_status === 'delivered' ? 'bg-success/10' : 'bg-warning/10'}`}>
              <Text className={`text-[10px] font-bold uppercase ${recent.thread_status === 'delivered' ? 'text-success' : 'text-warning'}`}>
                {recent.thread_status.replace('_', ' ')}
              </Text>
            </View>
          </View>
          <Text className="text-textSecondary mb-3 text-sm" numberOfLines={2}>{recent.query_text}</Text>
          <TouchableOpacity onPress={() => router.push(`/(tabs)/chat/${recent.consultation_id}` as any)}>
            <Text className="text-primary font-semibold text-sm">View Consultation Thread →</Text>
          </TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}
