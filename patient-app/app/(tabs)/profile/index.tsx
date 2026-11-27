import { View, Text, ScrollView, TouchableOpacity, ActivityIndicator, TextInput, Alert } from 'react-native';
import { useEffect, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { useAuthStore } from '../../../store/authStore';
import { patientApi, PatientEhrData } from '../../../services/api/patientApi';
import { apiClient } from '../../../services/api/apiClient';
import { Feather } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

export default function ProfileScreen() {
  const { user, logout, updateDisplayName } = useAuthStore();
  const [ehr, setEhr] = useState<PatientEhrData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fullName, setFullName] = useState(user?.displayName || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (user) {
      setFullName(user.displayName || '');
      patientApi.getEhr(user.id).then(setEhr).catch(err => setError(err instanceof Error ? err.message : 'Profile unavailable'));
    }
  }, [user]);

  const handleSaveProfile = async () => {
    if (saving || !user) return;
    const payload: Record<string, string> = {};
    if (fullName.trim() && fullName.trim() !== user.displayName) {
      payload.full_name = fullName.trim();
    }
    if (newPassword) {
      payload.current_password = currentPassword;
      payload.new_password = newPassword;
    }
    if (Object.keys(payload).length === 0) {
      Alert.alert('No changes', 'Enter a new display name or password to update.');
      return;
    }

    setSaving(true);
    try {
      const updated = await apiClient.patch<{
        full_name: string | null;
        password_updated: boolean;
        access_token?: string | null;
        refresh_token?: string | null;
      }>(
        '/api/auth/profile',
        payload
      );
      if (updated.access_token) {
        await AsyncStorage.setItem('carepilot:access-token', updated.access_token);
      }
      if (updated.refresh_token) {
        await AsyncStorage.setItem('carepilot:refresh-token', updated.refresh_token);
      }
      if (updated.full_name) {
        updateDisplayName(updated.full_name);
      }
      setCurrentPassword('');
      setNewPassword('');
      Alert.alert('Saved', updated.password_updated ? 'Profile and password updated.' : 'Profile updated.');
    } catch (err) {
      Alert.alert('Update failed', err instanceof Error ? err.message : 'Could not update profile');
    } finally {
      setSaving(false);
    }
  };

  if (!ehr && !error) return <View className="flex-1 items-center justify-center bg-background"><ActivityIndicator color={COLORS.PRIMARY} /></View>;

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <View className="bg-card p-6 rounded-xl border border-border mb-6 items-center">
        <Text className="text-xl font-bold text-textPrimary">{ehr ? `${ehr.firstName} ${ehr.lastName}` : user?.displayName}</Text>
        <Text className="text-textSecondary">ID: {user?.id}</Text>
      </View>

      {error ? <Text className="text-urgent mb-6">{error}</Text> : (
        <View className="bg-card rounded-xl border border-border mb-6 p-4">
          <Text className="font-semibold text-textPrimary mb-3">Personal Information</Text>
          <Text className="text-textSecondary mb-2">Date of Birth: {ehr?.dateOfBirth || 'Unavailable'}</Text>
          <Text className="text-textSecondary mb-2">Gender: {ehr?.gender || 'Unavailable'}</Text>
          <Text className="text-textSecondary">Age: {ehr?.age ?? 'Unavailable'}</Text>
        </View>
      )}

      <View className="bg-card rounded-xl border border-border mb-6 p-4">
        <Text className="font-semibold text-textPrimary mb-3">Account Settings</Text>
        <Text className="text-xs text-textSecondary mb-1">Portal Display Name</Text>
        <TextInput
          value={fullName}
          onChangeText={setFullName}
          className="border border-border rounded-lg p-2.5 text-textPrimary mb-3"
          placeholder="Display name"
        />
        <Text className="text-xs text-textSecondary mb-1">Current Password (for password change)</Text>
        <TextInput
          value={currentPassword}
          onChangeText={setCurrentPassword}
          secureTextEntry
          className="border border-border rounded-lg p-2.5 text-textPrimary mb-3"
          placeholder="Current password"
        />
        <Text className="text-xs text-textSecondary mb-1">New Password (min 8 chars)</Text>
        <TextInput
          value={newPassword}
          onChangeText={setNewPassword}
          secureTextEntry
          className="border border-border rounded-lg p-2.5 text-textPrimary mb-4"
          placeholder="New password"
        />
        <TouchableOpacity
          onPress={() => void handleSaveProfile()}
          disabled={saving}
          className={`py-3 rounded-xl items-center ${saving ? 'bg-primary/50' : 'bg-primary'}`}
        >
          <Text className="text-white font-semibold">{saving ? 'Saving…' : 'Save Changes'}</Text>
        </TouchableOpacity>
      </View>

      <TouchableOpacity className="bg-card p-4 rounded-xl border border-urgent items-center flex-row justify-center mb-8" onPress={() => void logout()}>
        <Feather name="log-out" size={20} color={COLORS.URGENT} className="mr-2" />
        <Text className="text-urgent font-semibold">Sign Out</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}
