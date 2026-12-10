import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { API_BASE_URL, setUnauthorizedHandler } from '../services/api/apiClient';
import { clearAuthTokens, getAccessToken, setAuthTokens } from '../services/auth/tokenStorage';

export interface AuthenticatedPatient {
  id: string;
  displayName: string;
  userId: number;
}

interface AuthState {
  user: AuthenticatedPatient | null;
  authProvider: 'auth0' | 'local';
  isAuthenticated: boolean;
  login: (email: string, pass: string) => Promise<void>;
  completeOidcLogin: (accessToken: string) => Promise<void>;
  updateDisplayName: (displayName: string) => void;
  logout: () => Promise<void>;
}

// An authenticated request rejected with 401 means the session is no longer
// valid (typically an expired token): clear it so route guards return to login.
setUnauthorizedHandler(() => {
  void clearAuthTokens();
  useAuthStore.setState({ user: null, authProvider: 'local', isAuthenticated: false });
});

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      authProvider: 'local',
      isAuthenticated: false,
      login: async (email, pass) => {
        const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ identifier: email, password: pass }),
        });
        if (!response.ok) {
          const errBody = await response.json().catch(() => null);
          throw new Error(errBody?.detail || 'Invalid credentials or authentication unavailable');
        }
        const data = await response.json();
        if (data.role !== 'patient' || !data.patient_id) throw new Error('Patient account required');
        await setAuthTokens(data.access_token, data.refresh_token);
        set({
          authProvider: 'local',
          user: {
            id: data.patient_id,
            displayName: data.full_name || data.username,
            userId: data.user_id,
          },
          isAuthenticated: true,
        });
      },
      completeOidcLogin: async (accessToken) => {
        await setAuthTokens(accessToken, null, { memoryOnlyOnWeb: true });
        const resp = await fetch(`${API_BASE_URL}/api/auth/me`, {
          headers: { Authorization: `Bearer ${accessToken}` },
        });
        if (!resp.ok) {
          await clearAuthTokens();
          const errBody = await resp.json().catch(() => null);
          throw new Error(errBody?.detail || 'Auth0 identity is not linked to an active patient account');
        }
        const me = await resp.json();
        if (me.role !== 'patient' || !me.patient_id) {
          await clearAuthTokens();
          throw new Error('Patient account required to use the Patient Portal');
        }
        set({
          authProvider: 'auth0',
          user: {
            id: me.patient_id,
            displayName: me.full_name || me.username,
            userId: me.user_id,
          },
          isAuthenticated: true,
        });
      },
      updateDisplayName: (displayName) => {
        set((state) => (state.user ? { user: { ...state.user, displayName } } : state));
      },
      logout: async () => {
        const accessToken = await getAccessToken().catch(() => null);
        if (accessToken) {
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort(), 1500);
          try {
            await fetch(`${API_BASE_URL}/api/auth/logout`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${accessToken}` },
              signal: controller.signal,
            });
          } catch {
            // Best-effort revocation must never block or fail local logout
          } finally {
            clearTimeout(timer);
          }
        }
        await clearAuthTokens();
        set({ user: null, authProvider: 'local', isAuthenticated: false });
      },
    }),
    {
      name: 'auth-storage',
      storage: createJSONStorage(() => AsyncStorage),
    }
  )
);
