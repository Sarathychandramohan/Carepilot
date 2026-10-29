import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator } from 'react-native';
import { useEffect, useState } from 'react';
import { notificationApi, PatientNotification } from '../services/api/notificationApi';
import { useAuthStore } from '../store/authStore';
import { useRouter } from 'expo-router';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../constants/colors';

export default function NotificationsScreen() {
  const user = useAuthStore(s => s.user);
  const [notifications, setNotifications] = useState<PatientNotification[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();

  useEffect(() => {
    if (!user) return;
    notificationApi.getNotifications(user.id).then(setNotifications)
      .catch(err => setError(err instanceof Error ? err.message : 'Notifications unavailable'))
      .finally(() => setLoading(false));
  }, [user]);

  return <View className="flex-1 bg-background">
    <View className="bg-card p-4 border-b border-border flex-row items-center">
      <TouchableOpacity onPress={() => router.back()} className="mr-3 p-1"><Feather name="arrow-left" size={20} color={COLORS.TEXT_PRIMARY} /></TouchableOpacity>
      <Text className="text-textPrimary font-bold text-lg">Available Responses</Text>
    </View>
    <ScrollView className="flex-1 p-4">
      {loading && <ActivityIndicator color={COLORS.PRIMARY} />}
      {error && <Text className="text-urgent text-center py-8">{error}</Text>}
      {!loading && !error && notifications.length === 0 && <View className="items-center py-16"><Feather name="bell-off" size={40} color={COLORS.TEXT_SECONDARY} /><Text className="text-textSecondary mt-3">No released responses are available.</Text></View>}
      {notifications.map(n => <TouchableOpacity key={n.id} onPress={() => n.relatedId && router.push(`/(tabs)/chat/${n.relatedId}` as any)} className="p-4 rounded-xl border mb-3 bg-card border-border">
        <Text className="text-sm font-bold text-textPrimary">{n.title}</Text>
        <Text className="text-textSecondary text-xs mt-1 leading-5">{n.body}</Text>
        <Text className="text-textSecondary text-[10px] mt-2">{new Date(n.createdAt).toLocaleString()}</Text>
      </TouchableOpacity>)}
    </ScrollView>
  </View>;
}
