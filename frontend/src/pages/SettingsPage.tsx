import React, { useEffect, useState } from 'react';
import { Save, Shield, Cpu, Activity, Users } from 'lucide-react';
import { api, extractErrorMessage, getStoredUser } from '../services/api';
import { FirmSettings, User } from '../types';
import { useToast } from '../components/ui/Toast';

const CANONICAL_ROLES = [
  'Associate / Preparer',
  'Approver',
  'Correction Applier',
  'Verifier',
  'Firm Administrator',
] as const;

export const SettingsPage: React.FC = () => {
  const [cfg, setCfg] = useState<FirmSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [testingLlm, setTestingLlm] = useState(false);
  const [firmUsers, setFirmUsers] = useState<User[]>([]);
  const [newUserEmail, setNewUserEmail] = useState('');
  const [newUserName, setNewUserName] = useState('');
  const [newUserRole, setNewUserRole] = useState<string>('Associate / Preparer');
  const [newUserPass, setNewUserPass] = useState('');
  const [creatingUser, setCreatingUser] = useState(false);
  const { pushToast } = useToast();
  const storedUser = getStoredUser();
  const canManageSettings = Boolean(storedUser?.permissions?.includes('manage_settings'));
  const canManageUsers = Boolean(storedUser?.permissions?.includes('manage_users'));

  const loadUsers = () => {
    if (!canManageUsers) return;
    api
      .get('/users')
      .then((res) => setFirmUsers(res.data))
      .catch(() => {});
  };

  useEffect(() => {
    api
      .get('/settings')
      .then((res) => setCfg(res.data))
      .catch((err) => pushToast(extractErrorMessage(err, 'Unable to load settings.'), 'error'));
    loadUsers();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    try {
      const res = await api.put('/settings', {
        firm_name: cfg.firm_name,
        default_currency: cfg.default_currency,
        date_drift_window_days: Number(cfg.date_drift_window_days),
        materiality_threshold: String(cfg.materiality_threshold),
        require_partner_approval_above: String(cfg.require_partner_approval_above),
        enforce_segregation_of_duties: Boolean(cfg.enforce_segregation_of_duties ?? true),
        prevent_self_approval: Boolean(cfg.prevent_self_approval ?? true),
        prevent_same_user_apply_verify: Boolean(cfg.prevent_same_user_apply_verify ?? true),
      });
      setCfg(res.data);
      pushToast('Saved firm reconciliation settings.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to update settings.'), 'error');
    } finally {
      setSaving(false);
    }
  };

  if (!cfg) {
    return <div className="p-6 text-[13px] text-[#64748B]">Loading settings...</div>;
  }

  return (
    <div className="max-w-3xl space-y-5">
      <div>
        <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Workspace Settings</h1>
        <p className="text-[13px] text-[#64748B]">
          Configure firm defaults, deterministic matching tolerances, and review active AI/database runtime status.
        </p>
      </div>

      <form onSubmit={handleSave} className="bg-white border border-[#E2E8F0] rounded-md p-5 space-y-4">
        <h2 className="text-[14px] font-semibold text-[#0F172A] border-b border-[#E2E8F0] pb-2">
          Firm & Reconciliation Engine Parameters
        </h2>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Firm / Practice Name</label>
            <input
              value={cfg.firm_name}
              onChange={(e) => setCfg({ ...cfg, firm_name: e.target.value })}
              className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
            />
          </div>
          <div>
            <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Default Currency</label>
            <select
              value={cfg.default_currency}
              onChange={(e) => setCfg({ ...cfg, default_currency: e.target.value })}
              className="w-full h-9 px-2.5 text-[13px] border border-[#CBD5E1] rounded"
            >
              <option value="USD">USD</option>
              <option value="INR">INR</option>
              <option value="GBP">GBP</option>
              <option value="EUR">EUR</option>
              <option value="JPY">JPY</option>
              <option value="KWD">KWD</option>
              <option value="AED">AED</option>
              <option value="SGD">SGD</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Date Drift Window (Days)</label>
            <input
              type="number"
              min={0}
              max={30}
              value={cfg.date_drift_window_days}
              onChange={(e) => setCfg({ ...cfg, date_drift_window_days: Number(e.target.value) })}
              className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded tabular-nums"
            />
          </div>
          <div>
            <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Materiality Threshold ({cfg.default_currency})</label>
            <input
              type="text"
              inputMode="decimal"
              value={cfg.materiality_threshold}
              onChange={(e) => setCfg({ ...cfg, materiality_threshold: e.target.value })}
              className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded tabular-nums"
            />
          </div>
          <div>
            <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Partner Sign-off Above ({cfg.default_currency})</label>
            <input
              type="text"
              inputMode="decimal"
              value={cfg.require_partner_approval_above}
              onChange={(e) => setCfg({ ...cfg, require_partner_approval_above: e.target.value })}
              className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded tabular-nums"
            />
          </div>
        </div>

        <div className="pt-2 grid grid-cols-1 sm:grid-cols-3 gap-3 text-[12px] text-[#334155]">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              disabled={!canManageSettings}
              checked={cfg.enforce_segregation_of_duties ?? true}
              onChange={(e) => setCfg({ ...cfg, enforce_segregation_of_duties: e.target.checked })}
            />
            <span>Enforce Segregation of Duties</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              disabled={!canManageSettings}
              checked={cfg.prevent_self_approval ?? true}
              onChange={(e) => setCfg({ ...cfg, prevent_self_approval: e.target.checked })}
            />
            <span>Prevent Preparer Self-Approval</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              disabled={!canManageSettings}
              checked={cfg.prevent_same_user_apply_verify ?? true}
              onChange={(e) => setCfg({ ...cfg, prevent_same_user_apply_verify: e.target.checked })}
            />
            <span>Prevent Same-User Apply & Verify</span>
          </label>
        </div>

        <div className="pt-3 border-t border-[#E2E8F0] flex items-center justify-between">
          <span className="text-[11.5px] text-[#64748B]">
            {canManageSettings ? 'Firm Administrator permissions active.' : 'Read-only view (requires Firm Administrator).'}
          </span>
          <button
            type="submit"
            disabled={saving || !canManageSettings}
            className="h-9 px-4 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-[13px] font-medium rounded inline-flex items-center gap-1.5"
          >
            <Save className="w-4 h-4" />
            {saving ? 'Saving...' : 'Save Parameters'}
          </button>
        </div>
      </form>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="bg-white border border-[#E2E8F0] rounded-md p-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-[#0F172A]">
              <Cpu className="w-4 h-4 text-[#2563EB]" />
              AI Investigation Runtime
            </div>
            <button
              type="button"
              disabled={testingLlm}
              onClick={async () => {
                setTestingLlm(true);
                try {
                  const res = await api.post('/diagnostics/llm-test');
                  setCfg((prev) => (prev ? { ...prev, llm_diagnostics: res.data.diagnostics } : prev));
                  if (res.data.success) {
                    pushToast(`Connected to ${res.data.provider}:${res.data.model} (${res.data.latency_ms} ms).`, 'success');
                  } else {
                    pushToast(`Probe failed (${res.data.error_category}): ${res.data.safe_error_message}`, 'error');
                  }
                } catch (err) {
                  pushToast(extractErrorMessage(err, 'Connectivity test failed.'), 'error');
                } finally {
                  setTestingLlm(false);
                }
              }}
              className="px-2.5 py-1 text-[11.5px] font-medium bg-white border border-[#CBD5E1] hover:border-[#2563EB] hover:text-[#2563EB] rounded inline-flex items-center gap-1 disabled:opacity-50"
            >
              <Activity className="w-3.5 h-3.5" />
              {testingLlm ? 'Testing...' : 'Test Connection'}
            </button>
          </div>
          <div className="text-[12.5px] text-[#475569] space-y-1">
            <div>
              Provider:{' '}
              <span className="font-mono font-semibold text-[#0F172A]">
                {cfg.llm_diagnostics?.configured_provider || cfg.llm_provider}
              </span>{' '}
              · Model:{' '}
              <span className="font-mono font-semibold text-[#0F172A]">
                {cfg.llm_diagnostics?.configured_model || cfg.llm_model || 'none'}
              </span>
            </div>
            <div>
              Status:{' '}
              <span className="font-mono font-semibold text-[#0F172A]">
                {cfg.llm_diagnostics?.status || (cfg.llm_configured ? 'not_tested' : 'not_configured')}
              </span>
              {cfg.llm_diagnostics?.last_latency_ms ? ` (${cfg.llm_diagnostics.last_latency_ms} ms)` : ''}
            </div>
            {cfg.llm_diagnostics?.last_error_category && (
              <div className="text-[11.5px] text-[#B91C1C]">
                Last Error ({cfg.llm_diagnostics.last_error_category}): {cfg.llm_diagnostics.safe_error_message}
              </div>
            )}
          </div>
          <p className="text-[12px] text-[#64748B]">
            Deterministic Python always executes matching and totals. Configure <span className="font-mono">LLM_PROVIDER</span>,{' '}
            <span className="font-mono">LLM_MODEL</span>, and <span className="font-mono">LLM_API_KEY</span> in <span className="font-mono">.env</span>.
          </p>
        </div>

        <div className="bg-white border border-[#E2E8F0] rounded-md p-4 space-y-2">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-[#0F172A]">
            <Shield className="w-4 h-4 text-[#15803D]" />
            Security & Storage Runtime
          </div>
          <div className="text-[12.5px] text-[#475569]">
            Auth Mode: <span className="font-mono font-semibold text-[#0F172A]">{cfg.auth_mode}</span> · DB:{' '}
            <span className="font-mono font-semibold text-[#0F172A]">{cfg.database_backend}</span>
          </div>
          <p className="text-[12px] text-[#64748B]">
            Uploaded client statements are stored outside public web roots with SHA-256 verification and strict{' '}
            <span className="font-mono">client_id</span> isolation.
          </p>
        </div>
      </div>

      {canManageUsers && (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-5 space-y-4">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-[#0F172A] border-b border-[#E2E8F0] pb-2">
            <Users className="w-4 h-4 text-[#2563EB]" />
            Firm Team & Canonical Roles
          </div>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setCreatingUser(true);
              try {
                await api.post('/users', {
                  email: newUserEmail,
                  full_name: newUserName,
                  role: newUserRole,
                  password: newUserPass,
                });
                setNewUserEmail('');
                setNewUserName('');
                setNewUserPass('');
                loadUsers();
                pushToast('Created firm user.', 'success');
              } catch (err) {
                pushToast(extractErrorMessage(err, 'Unable to create firm user.'), 'error');
              } finally {
                setCreatingUser(false);
              }
            }}
            className="grid grid-cols-1 sm:grid-cols-5 gap-2"
          >
            <input
              type="text"
              required
              placeholder="Full Name"
              value={newUserName}
              onChange={(e) => setNewUserName(e.target.value)}
              className="h-9 px-2.5 text-[12.5px] border border-[#CBD5E1] rounded"
            />
            <input
              type="email"
              required
              placeholder="Work Email"
              value={newUserEmail}
              onChange={(e) => setNewUserEmail(e.target.value)}
              className="h-9 px-2.5 text-[12.5px] border border-[#CBD5E1] rounded"
            />
            <select
              value={newUserRole}
              onChange={(e) => setNewUserRole(e.target.value)}
              className="h-9 px-2 text-[12.5px] border border-[#CBD5E1] rounded"
            >
              {CANONICAL_ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <input
              type="password"
              required
              minLength={6}
              placeholder="Temp Password"
              value={newUserPass}
              onChange={(e) => setNewUserPass(e.target.value)}
              className="h-9 px-2.5 text-[12.5px] border border-[#CBD5E1] rounded"
            />
            <button
              type="submit"
              disabled={creatingUser}
              className="h-9 px-3 bg-[#0F172A] hover:bg-[#1E293B] text-white text-[12.5px] font-medium rounded"
            >
              {creatingUser ? 'Adding...' : 'Add User'}
            </button>
          </form>

          <div className="divide-y divide-[#E2E8F0] border border-[#E2E8F0] rounded">
            {firmUsers.map((u) => (
              <div key={u.id} className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                <div>
                  <span className="font-medium text-[#0F172A]">{u.full_name}</span>{' '}
                  <span className="text-[#64748B] font-mono text-[11.5px]">({u.email})</span>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={u.role}
                    onChange={async (e) => {
                      try {
                        await api.put(`/users/${u.id}/role`, { role: e.target.value });
                        loadUsers();
                        pushToast('Updated user role.', 'success');
                      } catch (err) {
                        pushToast(extractErrorMessage(err, 'Role change rejected.'), 'error');
                      }
                    }}
                    className="h-8 px-2 text-[12px] border border-[#CBD5E1] rounded bg-white"
                  >
                    {CANONICAL_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await api.put(`/users/${u.id}/status`, { is_active: !(u.is_active ?? true) });
                        loadUsers();
                        pushToast('Updated user status.', 'success');
                      } catch (err) {
                        pushToast(extractErrorMessage(err, 'Status change rejected.'), 'error');
                      }
                    }}
                    className={`h-8 px-2.5 text-[11.5px] font-medium rounded border ${
                      u.is_active ?? true
                        ? 'bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]'
                        : 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]'
                    }`}
                  >
                    {u.is_active ?? true ? 'Active' : 'Inactive'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
