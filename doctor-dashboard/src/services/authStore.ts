import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import { Doctor } from '../types';
import { API_BASE_URL, setUnauthorizedHandler } from './api/apiClient';

interface AuthState {
  user: Doctor | null;
  authProvider: 'auth0' | 'local';
  login: (identifier: string, password: string) => Promise<void>;
  setOidcUser: (user: Doctor) => void;
  updateName: (fullName: string) => void;
  logout: () => Promise<void>;
}

type ExternalLogoutHandler = () => void;
let externalLogoutHandler: ExternalLogoutHandler | null = null;
let externalLoginTrigger: (() => Promise<void>) | null = null;

export function setExternalLogoutHandler(handler: ExternalLogoutHandler | null): void {
  externalLogoutHandler = handler;
}

export function setExternalLoginTrigger(trigger: (() => Promise<void>) | null): void {
  externalLoginTrigger = trigger;
}

export async function triggerAuth0Login(): Promise<void> {
  if (!externalLoginTrigger) {
    throw new Error('Auth0 SSO is not configured in this environment');
  }
  await externalLoginTrigger();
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
    (set, get) => ({
      user: null,
      authProvider: 'local',
      login: async (identifier, password) => {
        const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ identifier, password }),
        });
        if (!response.ok) {
          const errBody = await response.json().catch(() => null);
          throw new Error(errBody?.detail || 'Invalid credentials or authentication unavailable');
        }
        const data = await response.json();
        if (data.role !== 'doctor' && data.role !== 'clinician' && data.role !== 'physician') {
          throw new Error('Clinician account required');
        }
        localStorage.setItem('carepilot:access-token', data.access_token);
        if (data.refresh_token) {
          localStorage.setItem('carepilot:refresh-token', data.refresh_token);
        }
        set({
          authProvider: 'local',
          user: {
            id: String(data.user_id),
            name: data.full_name || data.username,
            specialization: 'Clinician',
            email: identifier,
          },
        });
      },
      setOidcUser: (user) => {
        // Clear any stale local-dev tokens so OIDC stays strictly in-memory
        localStorage.removeItem('carepilot:access-token');
        localStorage.removeItem('carepilot:refresh-token');
        set({ user, authProvider: 'auth0' });
      },
      updateName: (fullName) => {
        set((state) => (state.user ? { user: { ...state.user, name: fullName } } : state));
      },
      logout: async () => {
        const wasAuth0 = get().authProvider === 'auth0';
        const accessToken = localStorage.getItem('carepilot:access-token');
        if (!wasAuth0 && accessToken) {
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
        localStorage.removeItem('carepilot:access-token');
        localStorage.removeItem('carepilot:refresh-token');
        set({ user: null, authProvider: 'local' });
        if (wasAuth0 && externalLogoutHandler) {
          externalLogoutHandler();
        }
      },
    }),
    {
      name: 'carepilot:auth',
      storage: createJSONStorage(() => localStorage),
    }
  )
);
