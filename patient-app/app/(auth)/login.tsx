import { useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, Alert, ActivityIndicator } from 'react-native';
import { Feather } from '@expo/vector-icons';
import { useAuthStore } from '../../store/authStore';
import { BrandLogo } from '../../components/BrandLogo';
import { COLORS } from '../../constants/colors';

export default function LoginScreen() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const login = useAuthStore(s => s.login);

  const handleLogin = async () => {
    if (!email.trim() || !password || submitting) return;
    setSubmitting(true);
    try {
      await login(email.trim(), password);
    } catch (e: any) {
      Alert.alert('Sign-in failed', e?.message || 'Invalid credentials');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <View className="flex-1 justify-center px-6 bg-background">
      <View className="items-center mb-8">
        <BrandLogo size="lg" subtitle="Secure Patient Portal" />
      </View>

      <View className="bg-card p-6 rounded-2xl shadow-sm border border-border">
        <Text className="text-lg font-bold text-textPrimary mb-1" style={{ fontFamily: 'Inter_700Bold' }}>
          Patient Sign In
        </Text>
        <Text className="text-xs text-textSecondary mb-5" style={{ fontFamily: 'Inter_400Regular' }}>
          Access your clinical EHR records, lab trends, visits, and clinician-reviewed guidance.
        </Text>

        <Text className="text-xs font-semibold text-textPrimary mb-1.5" style={{ fontFamily: 'Inter_600SemiBold' }}>
          Username or Email
        </Text>
        <TextInput
          className="border border-border rounded-xl p-3.5 mb-4 text-textPrimary bg-background"
          placeholder="patient.idalia306.ryan260@carepilot.local"
          placeholderTextColor={COLORS.TEXT_SECONDARY}
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          style={{ fontFamily: 'Inter_400Regular' }}
        />

        <Text className="text-xs font-semibold text-textPrimary mb-1.5" style={{ fontFamily: 'Inter_600SemiBold' }}>
          Password
        </Text>
        <View className="relative mb-6">
          <TextInput
            className="border border-border rounded-xl p-3.5 pr-12 text-textPrimary bg-background"
            placeholder="Enter your password"
            placeholderTextColor={COLORS.TEXT_SECONDARY}
            value={password}
            onChangeText={setPassword}
            secureTextEntry={!showPassword}
            style={{ fontFamily: 'Inter_400Regular' }}
          />
          <TouchableOpacity
            onPress={() => setShowPassword(v => !v)}
            className="absolute right-3.5 top-3.5"
          >
            <Feather name={showPassword ? 'eye-off' : 'eye'} size={18} color={COLORS.TEXT_SECONDARY} />
          </TouchableOpacity>
        </View>

        <TouchableOpacity
          className={`py-3.5 rounded-xl items-center flex-row justify-center ${submitting ? 'bg-primary/60' : 'bg-primary'}`}
          onPress={() => void handleLogin()}
          disabled={submitting}
        >
          {submitting ? (
            <ActivityIndicator color="white" size="small" />
          ) : (
            <Text className="text-white font-semibold text-base" style={{ fontFamily: 'Inter_600SemiBold' }}>
              Sign In
            </Text>
          )}
        </TouchableOpacity>

        <View className="mt-4 pt-3 border-t border-border flex-row items-start">
          <Feather name="shield" size={14} color={COLORS.SECONDARY} style={{ marginTop: 2 }} />
          <Text className="text-[11px] text-textSecondary ml-2 flex-1" style={{ fontFamily: 'Inter_400Regular' }}>
            Every response is reviewed and approved by a clinician before it becomes visible in your portal.
          </Text>
        </View>
      </View>
    </View>
  );
}
