import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

test('profile password rotation updates tokens via setAuthTokens rather than raw AsyncStorage', () => {
  const profileSrc = fs.readFileSync(path.join(rootDir, 'app/(tabs)/profile/index.tsx'), 'utf8');
  assert.match(profileSrc, /await setAuthTokens\(/);
  assert.doesNotMatch(profileSrc, /AsyncStorage\.setItem/);
});

test('authStore logout calls /api/auth/logout before clearAuthTokens', () => {
  const authSrc = fs.readFileSync(path.join(rootDir, 'store/authStore.ts'), 'utf8');
  const logoutBlock = authSrc.slice(authSrc.indexOf('logout: async'));
  const logoutIdx = logoutBlock.indexOf('/api/auth/logout');
  const clearIdx = logoutBlock.indexOf('await clearAuthTokens()');
  assert.ok(logoutIdx !== -1, 'Expected /api/auth/logout revocation request');
  assert.ok(clearIdx !== -1 && logoutIdx < clearIdx, 'Expected logout request before clearAuthTokens');
});

test('documentApi supports native mobile downloads, delete, and extracted text preview', () => {
  const docApiSrc = fs.readFileSync(path.join(rootDir, 'services/api/documentApi.ts'), 'utf8');
  const docsScreenSrc = fs.readFileSync(path.join(rootDir, 'app/(tabs)/records/documents.tsx'), 'utf8');

  assert.doesNotMatch(docApiSrc, /Direct file saving is currently supported in the web portal/);
  assert.match(docApiSrc, /expo-file-system/);
  assert.match(docApiSrc, /deleteDocument/);
  assert.match(docApiSrc, /getExtractedText/);
  assert.match(docsScreenSrc, /getExtractedText/);
  assert.match(docsScreenSrc, /deleteDocument/);
});
