import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

test('ConsultationReviewPage edit weights match backend pipeline EDIT_WEIGHTS', () => {
  const reviewSrc = fs.readFileSync(path.join(rootDir, 'src/pages/ConsultationReviewPage.tsx'), 'utf8');
  const expected = {
    factual_correction: 2,
    missing_ehr_fact: 2,
    wrong_ehr_fact: 3,
    unsupported_medical_claim: 3,
    citation_error: 2,
    urgency_correction: 3,
    missing_caution: 2,
    tone_change: 1,
    unnecessary_content: 1,
    retrieval_error: 2,
    no_change: 0,
    other: 1,
  };
  for (const [id, weight] of Object.entries(expected)) {
    const pattern = new RegExp(`id:\\s*'${id}'[^\\n]*weight:\\s*${weight}`);
    assert.match(reviewSrc, pattern, `Expected ${id} weight ${weight}`);
  }
});

test('authStore logout revokes server-side session best-effort before clearing localStorage', () => {
  const src = fs.readFileSync(path.join(rootDir, 'src/services/authStore.ts'), 'utf8');
  const logoutBlock = src.slice(src.indexOf('logout: async'));
  const logoutIdx = logoutBlock.indexOf('/api/auth/logout');
  const clearIdx = logoutBlock.indexOf("removeItem('carepilot:access-token')");
  assert.ok(logoutIdx !== -1, 'Expected POST /api/auth/logout call in authStore');
  assert.ok(clearIdx !== -1 && logoutIdx < clearIdx, 'Server revocation must happen before clearing localStorage');
});

test('KnowledgeBase, Analytics, Settings, and PatientWorkspace wire live governance endpoints', () => {
  const kbSrc = fs.readFileSync(path.join(rootDir, 'src/pages/KnowledgeBasePage.tsx'), 'utf8');
  const analyticsSrc = fs.readFileSync(path.join(rootDir, 'src/pages/AnalyticsPage.tsx'), 'utf8');
  const settingsSrc = fs.readFileSync(path.join(rootDir, 'src/pages/SettingsPage.tsx'), 'utf8');
  const workspaceSrc = fs.readFileSync(path.join(rootDir, 'src/pages/PatientWorkspacePage.tsx'), 'utf8');

  assert.match(kbSrc, /\/api\/kb\/freshness/);
  assert.match(kbSrc, /\/api\/kb\/guidelines/);
  assert.match(kbSrc, /\/api\/kb\/documents\//);
  assert.match(analyticsSrc, /\/api\/analytics\/nli-calibration/);
  assert.match(settingsSrc, /\/api\/ehr\/fhir\/status/);
  assert.match(workspaceSrc, /getExtractedDocumentText/);
});
