import React, { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard,
  Users,
  GitCompareArrows,
  ArrowLeftRight,
  AlertTriangle,
  FileBarChart2,
  History,
  Settings,
  PanelLeftClose,
  PanelLeftOpen,
  LogOut,
  Plus,
  Menu,
  X,
  ShieldCheck,
} from 'lucide-react';
import { User } from '../types';

interface AppShellProps {
  user: User;
  onLogout: () => void;
}

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/clients', label: 'Clients', icon: Users },
  { to: '/reconciliation', label: 'Reconciliation', icon: GitCompareArrows },
  { to: '/transactions', label: 'Transactions', icon: ArrowLeftRight },
  { to: '/exceptions', label: 'Exceptions', icon: AlertTriangle },
  { to: '/reports', label: 'Reports', icon: FileBarChart2 },
  { to: '/audit-trail', label: 'Audit Trail', icon: History },
  { to: '/settings', label: 'Settings', icon: Settings },
];

const ROUTE_TITLES: Record<string, string> = {
  '/': 'Overview',
  '/clients': 'Clients',
  '/reconciliation': 'Reconciliation',
  '/transactions': 'Transactions',
  '/exceptions': 'Exceptions',
  '/reports': 'Reports',
  '/audit-trail': 'Audit Trail',
  '/settings': 'Settings',
};

export const AppShell: React.FC<AppShellProps> = ({ user, onLogout }) => {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  const currentTitle =
    Object.entries(ROUTE_TITLES).find(([path]) =>
      path === '/' ? location.pathname === '/' : location.pathname.startsWith(path),
    )?.[1] || 'Workspace';

  const SidebarBody = ({ mobile = false }: { mobile?: boolean }) => (
    <div className="flex flex-col h-full bg-white border-r border-[#E2E8F0]">
      <div className="h-14 px-3.5 flex items-center justify-between border-b border-[#E2E8F0] shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded bg-[#2563EB] text-white flex items-center justify-center shrink-0">
            <ShieldCheck className="w-4 h-4" />
          </div>
          {(!collapsed || mobile) && (
            <div className="min-w-0">
              <div className="text-[13px] font-semibold text-[#0F172A] truncate">DataSentry</div>
              <div className="text-[11px] text-[#64748B] truncate">{user.firm_name}</div>
            </div>
          )}
        </div>
        {mobile ? (
          <button
            onClick={() => setMobileOpen(false)}
            className="p-1 text-[#64748B] hover:text-[#0F172A] rounded"
            aria-label="Close navigation"
          >
            <X className="w-4 h-4" />
          </button>
        ) : (
          <button
            onClick={() => setCollapsed((c) => !c)}
            className="p-1 text-[#64748B] hover:text-[#0F172A] hover:bg-[#F1F5F9] rounded transition-colors"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
          </button>
        )}
      </div>

      <nav className="flex-1 py-3 px-2 space-y-0.5 overflow-y-auto" aria-label="Primary Navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              onClick={() => mobile && setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-2.5 py-2 rounded text-[13px] font-medium transition-colors duration-150 ${
                  isActive
                    ? 'bg-[#EFF6FF] text-[#2563EB] border border-[#DBEAFE]'
                    : 'text-[#475569] hover:text-[#0F172A] hover:bg-[#F8FAFC] border border-transparent'
                }`
              }
              title={collapsed && !mobile ? item.label : undefined}
            >
              <Icon className="w-4 h-4 shrink-0" />
              {(!collapsed || mobile) && <span className="truncate">{item.label}</span>}
            </NavLink>
          );
        })}
      </nav>

      <div className="p-3 border-t border-[#E2E8F0] shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-7 h-7 rounded bg-[#F1F5F9] border border-[#E2E8F0] text-[#0F172A] flex items-center justify-center text-[11px] font-semibold shrink-0">
              {user.full_name
                .split(' ')
                .map((p) => p[0])
                .slice(0, 2)
                .join('')}
            </div>
            {(!collapsed || mobile) && (
              <div className="min-w-0">
                <div className="text-[12px] font-medium text-[#0F172A] truncate">{user.full_name}</div>
                <div className="text-[11px] text-[#64748B] truncate">{user.role}</div>
              </div>
            )}
          </div>
          {(!collapsed || mobile) && (
            <button
              onClick={onLogout}
              className="p-1.5 text-[#64748B] hover:text-[#B91C1C] hover:bg-[#FEF2F2] rounded transition-colors"
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[#F8FAFC] text-[#0F172A]">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden lg:block shrink-0 transition-[width] duration-200 ease-out sticky top-0 h-screen ${
          collapsed ? 'w-[64px]' : 'w-[240px]'
        }`}
      >
        <SidebarBody />
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-[#0F172A]/30" onClick={() => setMobileOpen(false)} />
          <div className="relative w-64 max-w-[80vw] h-full z-10">
            <SidebarBody mobile />
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 bg-white border-b border-[#E2E8F0] px-4 lg:px-6 flex items-center justify-between gap-3 sticky top-0 z-30">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 text-[#475569] hover:text-[#0F172A] hover:bg-[#F1F5F9] rounded"
              aria-label="Open navigation"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 text-[13px] min-w-0">
              <span className="font-semibold text-[#0F172A] hidden sm:inline">DataSentry</span>
              <span className="text-[#CBD5E1] hidden sm:inline">/</span>
              <span className="font-medium text-[#0F172A] truncate">{currentTitle}</span>
              {user.is_demo && (
                <span className="hidden md:inline-flex items-center px-2 py-0.5 text-[11px] font-medium rounded border bg-[#F1F5F9] text-[#475569] border-[#E2E8F0]">
                  Demo Workspace
                </span>
              )}
            </div>
          </div>

          <button
            onClick={() => navigate('/reconciliation?new=1')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-[13px] font-medium rounded transition-colors shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>Start Reconciliation</span>
          </button>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto page-enter">
          <Outlet />
        </main>
      </div>
    </div>
  );
};
