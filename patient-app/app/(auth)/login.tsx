import { useEffect, useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, Alert, ActivityIndicator } from 'react-native';
import { Feather } from '@expo/vector-icons';
import * as WebBrowser from 'expo-web-browser';
import { makeRedirectUri, useAuthRequest, exchangeCodeAsync, ResponseType } from 'expo-auth-session';
import { useAuthStore } from '../../store/authStore';
import { API_BASE_URL } from '../../services/api/apiClient';
import { BrandLogo } from '../../components/BrandLogo';
import { COLORS } from '../../constants/colors';

WebBrowser.maybeCompleteAuthSession();

const AUTH0_DOMAIN = (process.env.EXPO_PUBLIC_AUTH0_DOMAIN || '').trim();
const AUTH0_CLIENT_ID = (process.env.EXPO_PUBLIC_AUTH0_CLIENT_ID || '').trim();
const AUTH0_AUDIENCE = (process.env.EXPO_PUBLIC_AUTH0_AUDIENCE || '').trim();
const IS_AUTH0_CONFIGURED = Boolean(AUTH0_DOMAIN && AUTH0_CLIENT_ID);
const AUTH0_DISCOVERY = AUTH0_DOMAIN
  ? {
      authorizationEndpoint: `https://${AUTH0_DOMAIN}/authorize`,
      tokenEndpoint: `https://${AUTH0_DOMAIN}/oauth/token`,
    }
  : null;

export default function LoginScreen() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [localLoginEnabled, setLocalLoginEnabled] = useState(true);
  const login = useAuthStore(s => s.login);
  const completeOidcLogin = useAuthStore(s => s.completeOidcLogin);

  const redirectUri = makeRedirectUri({ scheme: 'carepilotpatient' });
  const [authRequest, authResponse, promptAsync] = useAuthRequest(
    {
      clientId: AUTH0_CLIENT_ID || 'unconfigured',
      redirectUri,
      responseType: ResponseType.Code,
      usePKCE: true,
      scopes: ['openid', 'profile', 'email'],
      extraParams: AUTH0_AUDIENCE ? { audience: AUTH0_AUDIENCE } : undefined,
    },
    AUTH0_DISCOVERY,
  );

  useEffect(() => {
    fetch(`${API_BASE_URL}/api/auth/config`)
      .then(r => (r.ok ? r.json() : null))
      .then(cfg => {
        if (cfg && typeof cfg.local_login_enabled === 'boolean') {
          setLocalLoginEnabled(cfg.local_login_enabled);
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!IS_AUTH0_CONFIGURED || !AUTH0_DISCOVERY || authResponse?.type !== 'success') return;
    const code = authResponse.params?.code;
    if (!code || !authRequest?.codeVerifier) return;
    setSubmitting(true);
    void exchangeCodeAsync(
      {
        clientId: AUTH0_CLIENT_ID,
        code,
        redirectUri,
        extraParams: { code_verifier: authRequest.codeVerifier },
      },
      AUTH0_DISCOVERY,
    )
      .then(tokenResp => completeOidcLogin(tokenResp.accessToken))
      .catch((e: any) => {
        Alert.alert('Auth0 Sign-In Failed', e?.message || 'Unable to verify patient identity');
      })
      .finally(() => setSubmitting(false));
  }, [authResponse, authRequest, redirectUri, completeOidcLogin]);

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

        {IS_AUTH0_CONFIGURED && (
          <View className={localLoginEnabled ? 'mb-5 pb-5 border-b border-border' : 'mb-3'}>
            <TouchableOpacity
              className={`py-3.5 rounded-xl items-center flex-row justify-center ${submitting || !authRequest ? 'bg-slate-600' : 'bg-slate-900'}`}
              onPress={() => void promptAsync()}
              disabled={submitting || !authRequest}
            >
              <Feather name="key" size={16} color="white" />
              <Text className="text-white font-semibold text-sm ml-2" style={{ fontFamily: 'Inter_600SemiBold' }}>
                {submitting ? 'Completing Auth0 SSO…' : 'Sign in with Auth0 SSO (PKCE)'}
              </Text>
            </TouchableOpacity>
            <Text className="text-[11px] text-textSecondary text-center mt-2" style={{ fontFamily: 'Inter_400Regular' }}>
              Universal Login with OAuth 2.0 PKCE &amp; RS256 verification
            </Text>
          </View>
        )}

        {localLoginEnabled ? (
        <View>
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
        </View>
        ) : !IS_AUTH0_CONFIGURED ? (
          <Text className="text-xs text-urgent text-center font-semibold">
            OIDC-only mode is enabled on the backend, but EXPO_PUBLIC_AUTH0_DOMAIN / EXPO_PUBLIC_AUTH0_CLIENT_ID are unset.
          </Text>
        ) : null}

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
