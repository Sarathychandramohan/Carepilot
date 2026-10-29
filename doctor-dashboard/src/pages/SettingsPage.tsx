import { ShieldAlert } from 'lucide-react';
import { useAuthStore } from '../services/authStore';

export function SettingsPage() {
  const user = useAuthStore(state => state.user);
  return <div className="max-w-3xl mx-auto space-y-8">
    <h1 className="text-2xl font-bold text-text-navy">Settings</h1>
    <div className="bg-white p-6 rounded-lg border border-border-subtle">
      <h2 className="text-lg font-semibold text-text-navy mb-4">Authenticated account</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-sm">
        <div><span className="text-text-muted">Display name</span><div className="font-medium text-text-navy mt-1">{user?.name || 'Unavailable'}</div></div>
        <div><span className="text-text-muted">Login identifier</span><div className="font-medium text-text-navy mt-1">{user?.email || 'Unavailable'}</div></div>
        <div><span className="text-text-muted">Role</span><div className="font-medium text-text-navy mt-1">Clinician</div></div>
      </div>
    </div>
    <div className="bg-amber-50 p-6 rounded-lg border border-amber-200 flex items-start">
      <ShieldAlert className="w-5 h-5 text-warning mr-3 mt-0.5" />
      <div><h2 className="font-semibold text-text-navy">Account changes are unavailable</h2><p className="text-sm text-text-muted mt-1">This local demo has no password-change or notification-preference API. No settings will be reported as saved until a backend operation persists them.</p></div>
    </div>
  </div>;
}
