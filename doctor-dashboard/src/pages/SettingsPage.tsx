import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { apiClient } from '../services/api/apiClient';
import { useAuthStore } from '../services/authStore';

interface FhirStatusResponse {
  ehr_data_source: string;
  fhir_configured: boolean;
  fhir_auth_mode: string;
  scheduling_webhook_configured: boolean;
  notification_webhook_configured: boolean;
}

export function SettingsPage() {
  const user = useAuthStore((state) => state.user);
  const authProvider = useAuthStore((state) => state.authProvider);
  const updateName = useAuthStore((state) => state.updateName);

  const { data: fhirStatus } = useQuery({
    queryKey: ['ehr', 'fhir-status'],
    queryFn: () => apiClient.get<FhirStatusResponse>('/api/ehr/fhir/status'),
  });

  const [fullName, setFullName] = useState(user?.name || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [saving, setSaving] = useState(false);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const payload: Record<string, string> = {};
    if (fullName.trim() && fullName.trim() !== (user?.name || '')) {
      payload.full_name = fullName.trim();
    }
    if (authProvider !== 'auth0' && newPassword) {
      payload.current_password = currentPassword;
      payload.new_password = newPassword;
    }
    if (Object.keys(payload).length === 0) {
      toast('No changes to save');
      return;
    }

    setSaving(true);
    try {
      const updated = await apiClient.patch<{
        full_name: string | null;
        password_updated: boolean;
        access_token?: string | null;
        refresh_token?: string | null;
      }>(
        '/api/auth/profile',
        payload
      );
      if (authProvider !== 'auth0' && updated.access_token) {
        localStorage.setItem('carepilot:access-token', updated.access_token);
      }
      if (authProvider !== 'auth0' && updated.refresh_token) {
        localStorage.setItem('carepilot:refresh-token', updated.refresh_token);
      }
      if (updated.full_name) {
        updateName(updated.full_name);
      }
      setCurrentPassword('');
      setNewPassword('');
      toast.success(updated.password_updated ? 'Profile and password updated' : 'Profile updated');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not update profile');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-8">
      <h1 className="text-2xl font-bold text-text-navy">Settings</h1>

      <div className="bg-white p-6 rounded-lg border border-border-subtle">
        <h2 className="text-lg font-semibold text-text-navy mb-4">Authenticated account</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
          <div>
            <span className="text-text-muted">Display name</span>
            <div className="font-medium text-text-navy mt-1">{user?.name || 'Unavailable'}</div>
          </div>
          <div>
            <span className="text-text-muted">Login identifier</span>
            <div className="font-medium text-text-navy mt-1">{user?.email || 'Unavailable'}</div>
          </div>
          <div>
            <span className="text-text-muted">Role</span>
            <div className="font-medium text-text-navy mt-1">Clinician</div>
          </div>
        </div>
      </div>

      <form onSubmit={(e) => void handleSave(e)} className="bg-white p-6 rounded-lg border border-border-subtle space-y-4">
        <h2 className="text-lg font-semibold text-text-navy">
          {authProvider === 'auth0' ? 'Update Display Profile' : 'Update Profile & Password'}
        </h2>
        <div>
          <label className="block text-sm font-medium text-text-navy mb-1">Display name</label>
          <input
            type="text"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-text-navy"
          />
        </div>
        {authProvider === 'auth0' ? (
          <p className="text-xs text-text-muted">
            Password and multi-factor security for this account are managed by Auth0 SSO.
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-text-navy mb-1">Current password (for password change)</label>
              <input
                type="password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-text-navy"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-text-navy mb-1">New password (min 8 chars)</label>
              <input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                minLength={8}
                className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-text-navy"
              />
            </div>
          </div>
        )}
        <button
          type="submit"
          disabled={saving}
          className="px-4 py-2 bg-primary text-white rounded-md text-sm font-semibold hover:bg-blue-700 disabled:opacity-50"
        >
          {saving ? 'Saving…' : 'Save Changes'}
        </button>
      </form>

      {fhirStatus && (
        <div className="bg-white p-6 rounded-lg border border-border-subtle">
          <h2 className="text-lg font-semibold text-text-navy mb-3">EHR &amp; Webhook Integrations</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
            <div>
              <span className="text-text-muted">EHR Data Source</span>
              <div className="font-medium text-text-navy mt-1 font-mono">{fhirStatus.ehr_data_source}</div>
            </div>
            <div>
              <span className="text-text-muted">HL7 FHIR R4 Connector</span>
              <div className="font-medium text-text-navy mt-1">
                {fhirStatus.fhir_configured ? `Configured (${fhirStatus.fhir_auth_mode})` : 'Not configured'}
              </div>
            </div>
            <div>
              <span className="text-text-muted">Scheduling Webhook</span>
              <div className="font-medium text-text-navy mt-1">
                {fhirStatus.scheduling_webhook_configured ? 'Enabled' : 'Not configured'}
              </div>
            </div>
            <div>
              <span className="text-text-muted">Notification Webhook</span>
              <div className="font-medium text-text-navy mt-1">
                {fhirStatus.notification_webhook_configured ? 'Enabled' : 'Not configured'}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
