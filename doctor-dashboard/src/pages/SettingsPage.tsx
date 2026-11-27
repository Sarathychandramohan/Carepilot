import { useState } from 'react';
import toast from 'react-hot-toast';
import { apiClient } from '../services/api/apiClient';
import { useAuthStore } from '../services/authStore';

export function SettingsPage() {
  const user = useAuthStore((state) => state.user);
  const updateName = useAuthStore((state) => state.updateName);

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
    if (newPassword) {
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
      if (updated.access_token) {
        localStorage.setItem('carepilot:access-token', updated.access_token);
      }
      if (updated.refresh_token) {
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
        <h2 className="text-lg font-semibold text-text-navy">Update Profile &amp; Password</h2>
        <div>
          <label className="block text-sm font-medium text-text-navy mb-1">Display name</label>
          <input
            type="text"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className="w-full border border-border-subtle rounded-md py-2 px-3 text-sm text-text-navy"
          />
        </div>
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
        <button
          type="submit"
          disabled={saving}
          className="px-4 py-2 bg-primary text-white rounded-md text-sm font-semibold hover:bg-blue-700 disabled:opacity-50"
        >
          {saving ? 'Saving…' : 'Save Changes'}
        </button>
      </form>
    </div>
  );
}
