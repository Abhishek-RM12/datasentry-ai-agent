import React, { useEffect, useState } from 'react';
import {
  Search,
  Plus,
  Edit2,
  Eye,
  X,
  Building2,
  FileSpreadsheet,
  Calendar,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, extractErrorMessage } from '../services/api';
import { Client } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

interface ClientDetailData {
  client: Client;
  runs: Array<{
    id: number;
    run_code: string;
    period_label: string;
    reconciliation_type: string;
    status: string;
    summary: Record<string, string | number>;
    created_at: string;
  }>;
  documents: Array<{
    id: number;
    source_type: string;
    original_filename: string;
    file_size_bytes: number;
    row_count: number;
    uploaded_by: string;
    uploaded_at: string;
  }>;
}

export const ClientsPage: React.FC = () => {
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [fyFilter, setFyFilter] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editingClient, setEditingClient] = useState<Client | null>(null);
  const [detailData, setDetailData] = useState<ClientDetailData | null>(null);

  const [form, setForm] = useState({
    name: '',
    business_name: '',
    contact_name: '',
    contact_email: '',
    contact_phone: '',
    financial_year: 'FY 2025-26',
    currency: 'USD',
  });
  const [saving, setSaving] = useState(false);

  const { pushToast } = useToast();
  const navigate = useNavigate();

  const loadClients = async () => {
    setLoading(true);
    try {
      const res = await api.get('/clients', {
        params: { q: search || undefined, financial_year: fyFilter || undefined },
      });
      setClients(res.data);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to load clients.'), 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadClients();
  }, [fyFilter]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (detailData) setDetailData(null);
        if (modalOpen) setModalOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [detailData, modalOpen]);

  const openCreate = () => {
    setEditingClient(null);
    setForm({
      name: '',
      business_name: '',
      contact_name: '',
      contact_email: '',
      contact_phone: '',
      financial_year: 'FY 2025-26',
      currency: 'USD',
    });
    setModalOpen(true);
  };

  const openEdit = (c: Client) => {
    setEditingClient(c);
    setForm({
      name: c.name,
      business_name: c.business_name,
      contact_name: c.contact_name,
      contact_email: c.contact_email,
      contact_phone: c.contact_phone,
      financial_year: c.financial_year,
      currency: c.currency,
    });
    setModalOpen(true);
  };

  const openDetail = async (c: Client) => {
    try {
      const res = await api.get(`/clients/${c.id}`);
      setDetailData(res.data);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to load client details.'), 'error');
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      if (editingClient) {
        await api.put(`/clients/${editingClient.id}`, form);
        pushToast(`Updated client ${form.business_name}.`, 'success');
      } else {
        await api.post('/clients', form);
        pushToast(`Created client ${form.business_name}.`, 'success');
      }
      setModalOpen(false);
      await loadClients();
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to save client.'), 'error');
    } finally {
      setSaving(false);
    }
  };

  const filtered = clients.filter((c) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      c.name.toLowerCase().includes(q) ||
      c.business_name.toLowerCase().includes(q) ||
      c.client_code.toLowerCase().includes(q) ||
      c.contact_email.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Client Portfolio</h1>
          <p className="text-[13px] text-[#64748B]">
            Strict entity-level data isolation across client bank statements, cashbooks, and reconciliation logs.
          </p>
        </div>
        <button
          onClick={openCreate}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-[13px] font-medium rounded transition-colors self-start sm:self-auto"
        >
          <Plus className="w-4 h-4" />
          Add Client
        </button>
      </div>

      {/* Filters */}
      <div className="bg-white border border-[#E2E8F0] rounded-md p-3 flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-[#64748B] absolute left-3 top-2.5" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by client name, code, or email..."
            className="w-full h-9 pl-9 pr-3 text-[13px] bg-white border border-[#E2E8F0] rounded focus:outline-none focus:border-[#2563EB]"
          />
        </div>
        <div className="flex items-center gap-2">
          <label className="text-[12px] text-[#64748B]">Financial Year:</label>
          <select
            value={fyFilter}
            onChange={(e) => setFyFilter(e.target.value)}
            className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded focus:outline-none focus:border-[#2563EB]"
          >
            <option value="">All Years</option>
            <option value="FY 2025-26">FY 2025-26</option>
            <option value="FY 2024-25">FY 2024-25</option>
          </select>
        </div>
      </div>

      {/* Clients Table */}
      <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden">
        {loading ? (
          <TableSkeleton rows={5} />
        ) : filtered.length === 0 ? (
          <div className="p-10 text-center">
            <Building2 className="w-8 h-8 text-[#94A3B8] mx-auto mb-2" />
            <div className="text-[14px] font-medium text-[#0F172A]">No clients match your filter</div>
            <p className="text-[12px] text-[#64748B] mt-1">Add a new client entity or clear the search query.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                  <th className="py-2.5 px-4">Client ID</th>
                  <th className="py-2.5 px-3">Business & Contact</th>
                  <th className="py-2.5 px-3">Financial Year</th>
                  <th className="py-2.5 px-3 text-right">Runs</th>
                  <th className="py-2.5 px-3 text-right">Open Exceptions</th>
                  <th className="py-2.5 px-3">Created</th>
                  <th className="py-2.5 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-[13px]">
                {filtered.map((c) => (
                  <tr
                    key={c.id}
                    onClick={() => openDetail(c)}
                    className="hover:bg-[#F8FAFC] cursor-pointer"
                  >
                    <td className="py-2.5 px-4 font-mono text-[12px] font-medium text-[#0F172A]">
                      {c.client_code}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-[#0F172A]">{c.business_name}</span>
                        {c.is_demo_data && (
                          <span className="px-1.5 py-0.5 text-[10px] rounded bg-[#F1F5F9] text-[#64748B] border border-[#E2E8F0]">
                            Demo
                          </span>
                        )}
                      </div>
                      <div className="text-[12px] text-[#64748B]">
                        {c.contact_name ? `${c.contact_name} · ` : ''}
                        {c.contact_email}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 text-[#475569]">{c.financial_year}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums font-medium">{c.run_count}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums">
                      {c.open_exceptions > 0 ? (
                        <span className="text-[#B91C1C] font-semibold">{c.open_exceptions}</span>
                      ) : (
                        <span className="text-[#15803D] font-medium">0</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-[12px] text-[#64748B] tabular-nums">
                      {c.created_at.slice(0, 10)}
                    </td>
                    <td className="py-2.5 px-4 text-right" onClick={(e) => e.stopPropagation()}>
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => openDetail(c)}
                          className="p-1.5 text-[#475569] hover:text-[#2563EB] hover:bg-[#EFF6FF] rounded transition-colors"
                          title="View client details"
                          aria-label={`View details for ${c.business_name}`}
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                        <button
                          onClick={() => openEdit(c)}
                          className="p-1.5 text-[#475569] hover:text-[#0F172A] hover:bg-[#F1F5F9] rounded transition-colors"
                          title="Edit client"
                          aria-label={`Edit ${c.business_name}`}
                        >
                          <Edit2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Add/Edit Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-[#0F172A]/40 flex items-center justify-center p-4">
          <div className="bg-white border border-[#E2E8F0] rounded-lg max-w-lg w-full shadow-lg">
            <div className="px-5 py-3.5 border-b border-[#E2E8F0] flex items-center justify-between">
              <h2 className="text-[15px] font-semibold text-[#0F172A]">
                {editingClient ? `Edit Client — ${editingClient.client_code}` : 'Add New Accounting Client'}
              </h2>
              <button
                onClick={() => setModalOpen(false)}
                className="text-[#64748B] hover:text-[#0F172A]"
                aria-label="Close client form"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={handleSave} className="p-5 space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Client Short Name</label>
                  <input
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="Meridian Logistics"
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Registered Business Name</label>
                  <input
                    required
                    value={form.business_name}
                    onChange={(e) => setForm({ ...form, business_name: e.target.value })}
                    placeholder="Meridian Logistics Pvt Ltd"
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Primary Contact</label>
                  <input
                    value={form.contact_name}
                    onChange={(e) => setForm({ ...form, contact_name: e.target.value })}
                    placeholder="Rohan Kapoor"
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Contact Email</label>
                  <input
                    type="email"
                    required
                    value={form.contact_email}
                    onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
                    placeholder="finance@client.com"
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Phone</label>
                  <input
                    value={form.contact_phone}
                    onChange={(e) => setForm({ ...form, contact_phone: e.target.value })}
                    placeholder="+1 415 555 0100"
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Financial Year</label>
                  <input
                    required
                    value={form.financial_year}
                    onChange={(e) => setForm({ ...form, financial_year: e.target.value })}
                    className="w-full h-9 px-3 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Currency</label>
                  <select
                    value={form.currency}
                    onChange={(e) => setForm({ ...form, currency: e.target.value })}
                    className="w-full h-9 px-2.5 text-[13px] border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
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
              <div className="pt-3 flex justify-end gap-2 border-t border-[#E2E8F0]">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="px-3.5 py-1.5 text-[13px] font-medium text-[#475569] bg-white border border-[#E2E8F0] rounded hover:bg-[#F8FAFC]"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-1.5 text-[13px] font-medium text-white bg-[#2563EB] hover:bg-[#1D4ED8] rounded disabled:opacity-60"
                >
                  {saving ? 'Saving...' : editingClient ? 'Save Changes' : 'Create Client'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Client Detail Drawer */}
      {detailData && (
        <div className="fixed inset-0 z-50 bg-[#0F172A]/30 flex justify-end">
          <div className="bg-white border-l border-[#E2E8F0] w-full max-w-xl h-full overflow-y-auto p-5 space-y-5 shadow-xl">
            <div className="flex items-start justify-between border-b border-[#E2E8F0] pb-4">
              <div>
                <span className="font-mono text-[11px] font-semibold text-[#2563EB]">{detailData.client.client_code}</span>
                <h2 className="text-[18px] font-semibold text-[#0F172A]">{detailData.client.business_name}</h2>
                <p className="text-[12px] text-[#64748B] mt-0.5">
                  {detailData.client.contact_name} · {detailData.client.contact_email} · {detailData.client.financial_year}
                </p>
              </div>
              <button
                onClick={() => setDetailData(null)}
                className="p-1 text-[#64748B] hover:text-[#0F172A]"
                aria-label="Close client details"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-[13px] font-semibold text-[#0F172A] flex items-center gap-1.5">
                  <Calendar className="w-4 h-4 text-[#64748B]" />
                  Reconciliation History ({detailData.runs.length})
                </h3>
                <button
                  onClick={() => navigate(`/reconciliation?new=1&clientId=${detailData.client.id}`)}
                  className="text-[12px] font-medium text-[#2563EB] hover:underline"
                >
                  + New Run
                </button>
              </div>
              {detailData.runs.length === 0 ? (
                <div className="p-4 border border-[#E2E8F0] rounded text-[12px] text-[#64748B]">
                  No reconciliations executed for this client yet.
                </div>
              ) : (
                <div className="border border-[#E2E8F0] rounded divide-y divide-[#E2E8F0]">
                  {detailData.runs.map((r) => (
                    <div
                      key={r.id}
                      onClick={() => navigate(`/reconciliation?runId=${r.id}`)}
                      className="p-3 flex items-center justify-between hover:bg-[#F8FAFC] cursor-pointer"
                    >
                      <div>
                        <div className="text-[13px] font-medium text-[#0F172A]">
                          {r.period_label} <span className="font-mono text-[11px] text-[#64748B]">({r.run_code})</span>
                        </div>
                        <div className="text-[11px] text-[#64748B] tabular-nums">
                          Matched: {r.summary?.matched_transactions ?? 0} · Unresolved: {r.summary?.unresolved_exceptions ?? 0}
                        </div>
                      </div>
                      <StatusBadge value={r.status} />
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <h3 className="text-[13px] font-semibold text-[#0F172A] flex items-center gap-1.5 mb-2">
                <FileSpreadsheet className="w-4 h-4 text-[#64748B]" />
                Associated Uploaded Documents ({detailData.documents.length})
              </h3>
              {detailData.documents.length === 0 ? (
                <div className="p-4 border border-[#E2E8F0] rounded text-[12px] text-[#64748B]">
                  No files uploaded for this client.
                </div>
              ) : (
                <div className="border border-[#E2E8F0] rounded divide-y divide-[#E2E8F0]">
                  {detailData.documents.map((d) => (
                    <div key={d.id} className="p-3 flex items-center justify-between text-[12px]">
                      <div>
                        <div className="font-medium text-[#0F172A]">{d.original_filename}</div>
                        <div className="text-[#64748B]">
                          {d.source_type.toUpperCase()} · {d.row_count} rows · Uploaded by {d.uploaded_by}
                        </div>
                      </div>
                      <span className="text-[11px] font-mono text-[#64748B]">{d.uploaded_at.slice(0, 10)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
