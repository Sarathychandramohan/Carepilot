import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';

const DEFAULT_URL = Platform.OS === 'android' ? 'http://10.0.2.2:8000' : 'http://localhost:8000';
export const API_BASE_URL = process.env.EXPO_PUBLIC_API_URL || DEFAULT_URL;

export interface RequestOptions extends RequestInit {
  params?: Record<string, string | number | boolean | undefined>;
}

export class ApiError extends Error {
  status: number;
  data: any;

  constructor(status: number, message: string, data?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

type UnauthorizedHandler = () => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;
let refreshInFlight: Promise<string | null> | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

async function tryRefreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  const refreshToken = await AsyncStorage.getItem('carepilot:refresh-token');
  if (!refreshToken) return null;

  refreshInFlight = (async () => {
    try {
      const resp = await fetch(`${API_BASE_URL}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      if (!data?.access_token) return null;
      await AsyncStorage.setItem('carepilot:access-token', data.access_token);
      if (data.refresh_token) {
        await AsyncStorage.setItem('carepilot:refresh-token', data.refresh_token);
      }
      return data.access_token as string;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

async function request<T>(endpoint: string, options: RequestOptions = {}, allowRefresh = true): Promise<T> {
  const { params, headers, ...customConfig } = options;

  let url = `${API_BASE_URL}${endpoint}`;
  if (params) {
    const searchParams = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        searchParams.append(key, String(value));
      }
    });
    const queryString = searchParams.toString();
    if (queryString) {
      url += (url.includes('?') ? '&' : '?') + queryString;
    }
  }

  const defaultHeaders: Record<string, string> = { 'Content-Type': 'application/json' };
  const token = await AsyncStorage.getItem('carepilot:access-token');
  if (token) defaultHeaders.Authorization = `Bearer ${token}`;

  const response = await fetch(url, {
    ...customConfig,
    headers: {
      ...defaultHeaders,
      ...headers,
    },
  });

  if (response.status === 401 && 'Authorization' in defaultHeaders && allowRefresh) {
    const nextToken = await tryRefreshAccessToken();
    if (nextToken) {
      return request<T>(endpoint, options, false);
    }
  }

  if (!response.ok) {
    let errorData: any = null;
    try {
      errorData = await response.json();
    } catch {
      errorData = await response.text();
    }
    if (response.status === 401 && 'Authorization' in defaultHeaders && unauthorizedHandler) {
      unauthorizedHandler();
    }
    const message = (errorData && (errorData.detail || errorData.message)) || `HTTP ${response.status}`;
    throw new ApiError(response.status, message, errorData);
  }

  return response.json();
}

export const apiClient = {
  get: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: 'GET', ...options }),

  post: <T>(endpoint: string, body?: any, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  put: <T>(endpoint: string, body?: any, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: 'PUT',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  patch: <T>(endpoint: string, body?: any, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: 'PATCH',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  delete: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: 'DELETE', ...options }),

  fetchBlob: async (endpoint: string, allowRefresh = true): Promise<Blob> => {
    const token = await AsyncStorage.getItem('carepilot:access-token');
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = `Bearer ${token}`;

    const resp = await fetch(`${API_BASE_URL}${endpoint}`, { method: 'GET', headers });
    if (resp.status === 401 && token && allowRefresh) {
      const nextToken = await tryRefreshAccessToken();
      if (nextToken) {
        return apiClient.fetchBlob(endpoint, false);
      }
    }
    if (!resp.ok) {
      if (resp.status === 401 && token && unauthorizedHandler) {
        unauthorizedHandler();
      }
      throw new ApiError(resp.status, `HTTP ${resp.status}`);
    }
    return resp.blob();
  },
};
