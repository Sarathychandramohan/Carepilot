const _rawApiUrl = (import.meta as any).env?.VITE_API_URL;
export const API_BASE_URL =
  _rawApiUrl !== undefined && String(_rawApiUrl).length > 0
    ? String(_rawApiUrl) === '/'
      ? ''
      : String(_rawApiUrl).replace(/\/$/, '')
    : _rawApiUrl === ''
      ? ''
      : 'http://localhost:8000';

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
type TokenProvider = () => Promise<string | null>;
let unauthorizedHandler: UnauthorizedHandler | null = null;
let tokenProvider: TokenProvider | null = null;
let refreshInFlight: Promise<string | null> | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

export function setTokenProvider(provider: TokenProvider | null): void {
  tokenProvider = provider;
}

export async function getAccessToken(): Promise<string | null> {
  if (tokenProvider) {
    try {
      const oidcToken = await tokenProvider();
      if (oidcToken) return oidcToken;
    } catch {
      return null;
    }
  }
  return localStorage.getItem('carepilot:access-token');
}

async function tryRefreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  const refreshToken = localStorage.getItem('carepilot:refresh-token');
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
      localStorage.setItem('carepilot:access-token', data.access_token);
      if (data.refresh_token) {
        localStorage.setItem('carepilot:refresh-token', data.refresh_token);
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
  const token = await getAccessToken();
  if (token) defaultHeaders.Authorization = `Bearer ${token}`;

  const response = await fetch(url, {
    ...customConfig,
    headers: {
      ...defaultHeaders,
      ...headers,
    },
  });

  if (response.status === 401 && 'Authorization' in defaultHeaders && allowRefresh && !tokenProvider) {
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
};
