import React, { useEffect } from 'react';
import { Auth0Provider, useAuth0 } from '@auth0/auth0-react';
import toast from 'react-hot-toast';
import { apiClient, setTokenProvider } from '../services/api/apiClient';
import {
  setExternalLoginTrigger,
  setExternalLogoutHandler,
  useAuthStore,
} from '../services/authStore';

const AUTH0_DOMAIN = ((import.meta as any).env?.VITE_AUTH0_DOMAIN || '').trim();
const AUTH0_CLIENT_ID = ((import.meta as any).env?.VITE_AUTH0_CLIENT_ID || '').trim();
const AUTH0_AUDIENCE = ((import.meta as any).env?.VITE_AUTH0_AUDIENCE || '').trim();

export const isAuth0Configured = Boolean(AUTH0_DOMAIN && AUTH0_CLIENT_ID);

function Auth0SessionSync({ children }: { children: React.ReactNode }) {
  const {
    isAuthenticated,
    isLoading,
    user: auth0User,
    getAccessTokenSilently,
    loginWithRedirect,
    logout: auth0Logout,
  } = useAuth0();
  const setOidcUser = useAuthStore((s) => s.setOidcUser);
  const storeLogout = useAuthStore((s) => s.logout);

  useEffect(() => {
    setTokenProvider(async () => {
      if (!isAuthenticated) return null;
      const token = await getAccessTokenSilently({
        authorizationParams: AUTH0_AUDIENCE ? { audience: AUTH0_AUDIENCE } : undefined,
      });
      return token ?? null;
    });

    setExternalLoginTrigger(async () => {
      await loginWithRedirect({
        authorizationParams: AUTH0_AUDIENCE ? { audience: AUTH0_AUDIENCE } : undefined,
      });
    });

    setExternalLogoutHandler(() => {
      auth0Logout({ logoutParams: { returnTo: window.location.origin } });
    });

    return () => {
      setTokenProvider(null);
      setExternalLoginTrigger(null);
      setExternalLogoutHandler(null);
    };
  }, [isAuthenticated, getAccessTokenSilently, loginWithRedirect, auth0Logout]);

  useEffect(() => {
    if (isLoading || !isAuthenticated) return;
    let cancelled = false;
    void (async () => {
      try {
        const me = await apiClient.get<{
          user_id: number;
          username: string;
          full_name: string | null;
          role: string;
          is_clinician: boolean;
        }>('/api/auth/me');
        if (cancelled) return;
        if (!me.is_clinician) {
          toast.error('Clinician role required to access CarePilot Clinical Workspace');
          storeLogout();
          return;
        }
        setOidcUser({
          id: String(me.user_id),
          name: me.full_name || auth0User?.name || me.username,
          specialization: 'Clinician',
          email: auth0User?.email || me.username,
        });
      } catch (err) {
        if (!cancelled) {
          toast.error(err instanceof Error ? err.message : 'Auth0 session verification failed');
          storeLogout();
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isLoading, isAuthenticated, auth0User, setOidcUser, storeLogout]);

  return <>{children}</>;
}

export function Auth0Bridge({ children }: { children: React.ReactNode }) {
  if (!isAuth0Configured) {
    return <>{children}</>;
  }

  return (
    <Auth0Provider
      domain={AUTH0_DOMAIN}
      clientId={AUTH0_CLIENT_ID}
      authorizationParams={{
        redirect_uri: window.location.origin,
        ...(AUTH0_AUDIENCE ? { audience: AUTH0_AUDIENCE } : {}),
        scope: 'openid profile email',
      }}
      cacheLocation="memory"
      useRefreshTokens={true}
    >
      <Auth0SessionSync>{children}</Auth0SessionSync>
    </Auth0Provider>
  );
}
