import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import { Doctor } from '../types';
import { API_BASE_URL, setUnauthorizedHandler } from './api/apiClient';

interface AuthState {
  user: Doctor | null;
  login: (identifier: string, password: string) => Promise<void>;
  updateName: (fullName: string) => void;
  logout: () => void;
}

// An authenticated request rejected with 401 means the session is no longer
// valid (typically an expired token): clear it so route guards return to login.
setUnauthorizedHandler(() => {
  localStorage.removeItem('carepilot:access-token');
  localStorage.removeItem('carepilot:refresh-token');
  useAuthStore.setState({ user: null });
});

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      login: async (identifier, password) => {
        const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ identifier, password }),
        });
        if (!response.ok) throw new Error('Invalid credentials or authentication unavailable');
        const data = await response.json();
        if (data.role !== 'doctor' && data.role !== 'clinician' && data.role !== 'physician') {
          throw new Error('Clinician account required');
        }
        localStorage.setItem('carepilot:access-token', data.access_token);
        if (data.refresh_token) {
          localStorage.setItem('carepilot:refresh-token', data.refresh_token);
        }
        set({
          user: {
            id: String(data.user_id),
            name: data.full_name || data.username,
            specialization: 'Clinician',
            email: identifier,
          },
        });
      },
      updateName: (fullName) => {
        set((state) => (state.user ? { user: { ...state.user, name: fullName } } : state));
      },
      logout: () => {
        localStorage.removeItem('carepilot:access-token');
        localStorage.removeItem('carepilot:refresh-token');
        set({ user: null });
      },
    }),
    {
      name: 'carepilot:auth',
      storage: createJSONStorage(() => localStorage),
    }
  )
);
