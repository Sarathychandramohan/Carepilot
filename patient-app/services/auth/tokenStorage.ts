import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';

const ACCESS_KEY = 'carepilot_access_token';
const REFRESH_KEY = 'carepilot_refresh_token';
const LEGACY_ACCESS_KEY = 'carepilot:access-token';
const LEGACY_REFRESH_KEY = 'carepilot:refresh-token';

let inMemoryAccessToken: string | null = null;
let inMemoryRefreshToken: string | null = null;

export async function getAccessToken(): Promise<string | null> {
  if (inMemoryAccessToken) return inMemoryAccessToken;
  if (Platform.OS !== 'web') {
    try {
      const val = await SecureStore.getItemAsync(ACCESS_KEY);
      if (val) {
        inMemoryAccessToken = val;
        return val;
      }
    } catch {
      // Fall through if SecureStore unavailable in current runtime
    }
  }
  const fallback = await AsyncStorage.getItem(LEGACY_ACCESS_KEY);
  inMemoryAccessToken = fallback;
  return fallback;
}

export async function getRefreshToken(): Promise<string | null> {
  if (inMemoryRefreshToken) return inMemoryRefreshToken;
  if (Platform.OS !== 'web') {
    try {
      const val = await SecureStore.getItemAsync(REFRESH_KEY);
      if (val) {
        inMemoryRefreshToken = val;
        return val;
      }
    } catch {
      // Ignore
    }
  }
  const fallback = await AsyncStorage.getItem(LEGACY_REFRESH_KEY);
  inMemoryRefreshToken = fallback;
  return fallback;
}

export async function setAuthTokens(
  accessToken: string,
  refreshToken?: string | null,
  options?: { memoryOnlyOnWeb?: boolean },
): Promise<void> {
  inMemoryAccessToken = accessToken;
  if (refreshToken) {
    inMemoryRefreshToken = refreshToken;
  }

  if (Platform.OS !== 'web') {
    try {
      await SecureStore.setItemAsync(ACCESS_KEY, accessToken);
      if (refreshToken) {
        await SecureStore.setItemAsync(REFRESH_KEY, refreshToken);
      }
      return;
    } catch {
      // Fall back cleanly if running in an unbacked simulator
    }
  }

  if (options?.memoryOnlyOnWeb) {
    await AsyncStorage.multiRemove([LEGACY_ACCESS_KEY, LEGACY_REFRESH_KEY]);
    return;
  }

  await AsyncStorage.setItem(LEGACY_ACCESS_KEY, accessToken);
  if (refreshToken) {
    await AsyncStorage.setItem(LEGACY_REFRESH_KEY, refreshToken);
  }
}

export async function clearAuthTokens(): Promise<void> {
  inMemoryAccessToken = null;
  inMemoryRefreshToken = null;
  if (Platform.OS !== 'web') {
    try {
      await SecureStore.deleteItemAsync(ACCESS_KEY);
      await SecureStore.deleteItemAsync(REFRESH_KEY);
    } catch {
      // Ignore
    }
  }
  await AsyncStorage.multiRemove([LEGACY_ACCESS_KEY, LEGACY_REFRESH_KEY]).catch(() => undefined);
}
