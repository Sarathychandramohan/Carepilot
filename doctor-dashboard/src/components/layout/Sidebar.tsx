import { NavLink } from 'react-router-dom';
import { LayoutDashboard, Inbox, Users, Calendar, BarChart2, Bell, Settings, LogOut, BookOpen } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useAuthStore } from '../../services/authStore';
import { consultationApi } from '../../services/api/consultationApi';
import { BrandLogo } from '../BrandLogo';
import { cn } from '../../utils/cn';

export function Sidebar() {
  const logout = useAuthStore(state => state.logout);
  const user = useAuthStore(state => state.user);

  const { data: stats } = useQuery({
    queryKey: ['queue', 'stats'],
    queryFn: () => consultationApi.getQueueStats(),
    refetchInterval: 15_000,
  });
  const pendingCount = stats?.total_pending ?? null;

  const navItems = [
    { icon: LayoutDashboard, label: 'Dashboard', to: '/dashboard' },
    { icon: Inbox, label: 'Review Queue', to: '/reviews', badge: pendingCount ?? undefined },
    { icon: Users, label: 'Patients', to: '/patients' },
    { icon: Calendar, label: 'Appointments', to: '/appointments' },
    { icon: BookOpen, label: 'KB Citations', to: '/kb' },
    { icon: BarChart2, label: 'Analytics', to: '/analytics' },
    { icon: Bell, label: 'Notifications', to: '/notifications' },
    { icon: Settings, label: 'Settings', to: '/settings' },
  ];

  const initials = (user?.name || 'DR')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || '')
    .join('');

  return (
    <div className="fixed inset-y-0 left-0 w-64 bg-white border-r border-border-subtle flex flex-col z-10 shadow-sm">
      <div className="h-16 flex items-center px-5 border-b border-border-subtle">
        <BrandLogo size="sm" subtitle="Clinician Portal" />
      </div>

      <nav className="flex-1 overflow-y-auto py-4">
        <ul className="space-y-1 px-3">
          {navItems.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                className={({ isActive }) => cn(
                  "flex items-center justify-between px-3 py-2.5 rounded-lg text-sm transition-all",
                  isActive
                    ? "bg-primary/10 text-primary font-semibold shadow-sm"
                    : "text-text-muted hover:bg-bg-app hover:text-text-navy font-medium"
                )}
              >
                <div className="flex items-center">
                  <item.icon className="h-4 w-4 mr-3 shrink-0" />
                  {item.label}
                </div>
                {item.badge !== undefined && item.badge > 0 && (
                  <span className="bg-urgent text-white text-[11px] font-bold px-2 py-0.5 rounded-full">
                    {item.badge}
                  </span>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      <div className="p-4 border-t border-border-subtle bg-gray-50/70">
        <div className="flex items-center justify-between">
          <div className="flex items-center space-x-2.5 min-w-0">
            <div className="w-9 h-9 rounded-full bg-gradient-to-br from-primary to-secondary text-white text-xs font-bold flex items-center justify-center shrink-0">
              {initials || 'DR'}
            </div>
            <div className="flex flex-col min-w-0">
              <span className="text-sm font-semibold text-text-navy truncate">{user?.name}</span>
              <span className="text-[11px] text-text-muted truncate">{user?.specialization}</span>
            </div>
          </div>
          <button
            onClick={logout}
            className="p-2 text-text-muted hover:text-urgent hover:bg-red-50 rounded-lg transition-colors shrink-0"
            title="Log out"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
