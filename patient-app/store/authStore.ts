import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { API_BASE_URL, setUnauthorizedHandler } from '../services/api/apiClient';

export interface AuthenticatedPatient {
  id: string;
  displayName: string;
  userId: number;
}

interface AuthState {
  user: AuthenticatedPatient | null;
  isAuthenticated: boolean;
  login: (email: string, pass: string) => Promise<void>;
  updateDisplayName: (displayName: string) => void;
  logout: () => Promise<void>;
}

// An authenticated request rejected with 401 means the session is no longer
// valid (typically an expired token): clear it so route guards return to login.
setUnauthorizedHandler(() => {
  AsyncStorage.removeItem('carepilot:access-token').catch(() => undefined);
  AsyncStorage.removeItem('carepilot:refresh-token').catch(() => undefined);
  useAuthStore.setState({ user: null, isAuthenticated: false });
});

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      isAuthenticated: false,
      login: async (email, pass) => {
        const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ identifier: email, password: pass }),
        });
        if (!response.ok) throw new Error('Invalid credentials or authentication unavailable');
        const data = await response.json();
        if (data.role !== 'patient' || !data.patient_id) throw new Error('Patient account required');
        await AsyncStorage.setItem('carepilot:access-token', data.access_token);
        if (data.refresh_token) {
          await AsyncStorage.setItem('carepilot:refresh-token', data.refresh_token);
        }
        set({
          user: {
            id: data.patient_id,
            displayName: data.full_name || data.username,
            userId: data.user_id,
          },
          isAuthenticated: true,
        });
      },
      updateDisplayName: (displayName) => {
        set((state) => (state.user ? { user: { ...state.user, displayName } } : state));
      },
      logout: async () => {
        await AsyncStorage.removeItem('carepilot:access-token');
        await AsyncStorage.removeItem('carepilot:refresh-token');
        set({ user: null, isAuthenticated: false });
      },
    }),
    {
      name: 'auth-storage',
      storage: createJSONStorage(() => AsyncStorage),
    }
  )
);
