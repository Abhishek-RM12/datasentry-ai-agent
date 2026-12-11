import React, { useEffect, useState } from 'react';
import { History, ArrowRight, ChevronDown, ChevronUp } from 'lucide-react';
import { api, extractErrorMessage } from '../services/api';
import { AuditEvent, Client } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';
import { formatCurrency } from '../utils/money';

const CURRENCY_KEYS = new Set([
  'difference_amount',
  'adjustment_amount',
  'original_bank_amount',
  'original_cashbook_amount',
  'unresolved_variance',
  'bank_total_debits',
  'bank_total_credits',
  'bank_net_movement',
  'cashbook_total_debits',
  'cashbook_total_credits',
  'cashbook_net_movement',
  'net_difference',
  'materiality_threshold',
  'total_debits',
  'total_credits',
]);

function formatMetricValue(key: string, value: unknown, currency = 'USD'): string {
  if (CURRENCY_KEYS.has(key) && (typeof value === 'string' || typeof value === 'number')) {
    return formatCurrency(value, currency);
  }
  if (typeof value === 'number') {
    if (key.endsWith('_pct')) {
      return `${value}%`;
    }
    return value.toLocaleString();
  }
  return String(value ?? '—');
}

function humanizeKey(key: string): string {
  return key
    .replace(/_pct$/, ' %')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

const AuditDeltaSummary: React.FC<{ event: AuditEvent; clientCurrency?: string }> = ({
  event,
  clientCurrency,
}) => {
  const [showRaw, setShowRaw] = useState(false);
  const before = event.before_json || {};
  const after = event.after_json || {};
  const hasPayload = Object.keys(before).length > 0 || Object.keys(after).length > 0;

  if (!hasPayload) return null;

  const beforeStatus = typeof before.status === 'string' ? before.status : null;
  const afterStatus = typeof after.status === 'string' ? after.status : null;

  const chips: Array<{ label: string; value: string }> = [];

  const ccy =
    typeof after.currency === 'string'
      ? after.currency
      : typeof (after.summary as Record<string, unknown> | undefined)?.currency === 'string'
        ? String((after.summary as Record<string, unknown>).currency)
        : clientCurrency || 'USD';
  if (typeof after.difference_amount === 'string' || typeof after.difference_amount === 'number' || typeof before.difference_amount === 'string' || typeof before.difference_amount === 'number') {
    const val = after.difference_amount ?? before.difference_amount;
    chips.push({ label: 'Variance', value: formatMetricValue('difference_amount', val, ccy) });
  }
  if (typeof after.run_status === 'string') {
    chips.push({ label: 'Run Status', value: after.run_status });
  }
  if (typeof after.comment === 'string' && after.comment.trim()) {
    chips.push({ label: 'Note', value: `“${after.comment}”` });
  }
  if (typeof after.filename === 'string') {
    chips.push({ label: 'File', value: after.filename });
  }
  if (typeof after.row_count === 'number') {
    chips.push({ label: 'Rows', value: after.row_count.toLocaleString() });
  }
  if (typeof after.format === 'string') {
    chips.push({ label: 'Format', value: after.format.toUpperCase() });
  }

  // Reconciliation summary metrics
  if (after.summary && typeof after.summary === 'object') {
    const s = after.summary as Record<string, unknown>;
    const summaryKeys = [
      'total_bank_transactions',
      'total_cashbook_transactions',
      'matched_transactions',
      'unresolved_exceptions',
      'unresolved_variance',
      'match_rate_pct',
    ];
    for (const k of summaryKeys) {
      if (s[k] !== undefined && s[k] !== null) {
        chips.push({ label: humanizeKey(k), value: formatMetricValue(k, s[k], ccy) });
      }
    }
  }

  // Column mappings summary
  if (after.bank_mapping && typeof after.bank_mapping === 'object') {
    const mapped = Object.entries(after.bank_mapping as Record<string, unknown>)
      .filter(([, v]) => Boolean(v))
      .map(([k, v]) => `${humanizeKey(k)}: ${v}`);
    if (mapped.length > 0) {
      chips.push({ label: 'Bank Columns', value: mapped.join(' · ') });
    }
  }
  if (after.cashbook_mapping && typeof after.cashbook_mapping === 'object') {
    const mapped = Object.entries(after.cashbook_mapping as Record<string, unknown>)
      .filter(([, v]) => Boolean(v))
      .map(([k, v]) => `${humanizeKey(k)}: ${v}`);
    if (mapped.length > 0) {
      chips.push({ label: 'Cashbook Columns', value: mapped.join(' · ') });
    }
  }

  // Fallback for other flat fields (e.g., client updates / settings updates)
  if (chips.length === 0) {
    for (const [k, v] of Object.entries(after)) {
      if (k === 'status' || k === 'currency' || typeof v === 'object') continue;
      chips.push({ label: humanizeKey(k), value: formatMetricValue(k, v, ccy) });
    }
  }

  return (
    <div className="mt-1.5 space-y-1.5">
      {(beforeStatus || afterStatus) && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {beforeStatus && <StatusBadge value={beforeStatus} />}
          {beforeStatus && afterStatus && <ArrowRight className="w-3 h-3 text-[#94A3B8]" />}
          {afterStatus && <StatusBadge value={afterStatus} />}
        </div>
      )}

      {chips.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chips.map((c, idx) => (
            <span
              key={idx}
              className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] bg-[#F8FAFC] border border-[#E2E8F0] rounded text-[#334155]"
            >
              <span className="text-[#64748B]">{c.label}:</span>
              <span className="font-medium text-[#0F172A] tabular-nums">{c.value}</span>
            </span>
          ))}
        </div>
      )}

      <div>
        <button
          type="button"
          onClick={() => setShowRaw((v) => !v)}
          className="inline-flex items-center gap-1 text-[11px] text-[#64748B] hover:text-[#2563EB] transition-colors"
        >
          {showRaw ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          <span>{showRaw ? 'Hide technical payload' : 'View technical payload'}</span>
        </button>
        {showRaw && (
          <pre className="mt-1 font-mono text-[10.5px] bg-[#F8FAFC] border border-[#E2E8F0] rounded p-2 text-[#475569] overflow-x-auto max-w-[420px] whitespace-pre-wrap">
            {JSON.stringify({ before, after }, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
};

export const AuditTrailPage: React.FC = () => {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [clientId, setClientId] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const { pushToast } = useToast();
  const clientCurrencyMap = Object.fromEntries(clients.map((c) => [c.id, c.currency]));

  const loadAudit = async () => {
    setLoading(true);
    try {
      const [aRes, cRes] = await Promise.all([
        api.get('/audit-trail', {
          params: {
            client_id: clientId || undefined,
            action: actionFilter || undefined,
          },
        }),
        api.get('/clients'),
      ]);
      setEvents(aRes.data);
      setClients(cRes.data);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to load audit trail.'), 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAudit();
  }, [clientId, actionFilter]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Immutable Audit Trail</h1>
          <p className="text-[13px] text-[#64748B]">
            Append-only log of uploads, mappings, reconciliation runs, exception approvals, and report exports.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
          >
            <option value="">All Entities</option>
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.business_name}
              </option>
            ))}
          </select>
          <select
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
          >
            <option value="">All Actions</option>
            <option value="EXCEPTION_APPROVED">Exception Approved</option>
            <option value="CORRECTION_APPLIED">Correction Applied</option>
            <option value="CORRECTION_VERIFIED">Correction Verified</option>
            <option value="EXCEPTION_REJECTED">Exception Rejected</option>
            <option value="EXCEPTION_MANUAL_RESOLVED">Exception Resolved</option>
            <option value="RECONCILIATION_EXECUTED">Reconciliation Executed</option>
            <option value="FILE_UPLOADED">File Uploaded</option>
            <option value="REPORT_EXPORTED">Report Exported</option>
          </select>
        </div>
      </div>

      <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden">
        {loading ? (
          <TableSkeleton rows={7} />
        ) : events.length === 0 ? (
          <div className="p-8 text-center text-[13px] text-[#64748B]">
            <History className="w-7 h-7 text-[#94A3B8] mx-auto mb-2" />
            No audit events recorded for this filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                  <th className="py-2.5 px-4">Timestamp (UTC)</th>
                  <th className="py-2.5 px-3">Actor</th>
                  <th className="py-2.5 px-3">Action</th>
                  <th className="py-2.5 px-3">Entity</th>
                  <th className="py-2.5 px-4">Details & State Change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-[12.5px]">
                {events.map((ev) => (
                  <tr key={ev.id} className="hover:bg-[#F8FAFC] align-top">
                    <td className="py-2.5 px-4 font-mono text-[11.5px] text-[#64748B] whitespace-nowrap">
                      {ev.created_at.slice(0, 19).replace('T', ' ')}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="font-medium text-[#0F172A]">{ev.actor_name}</div>
                      <div className="text-[11px] text-[#64748B]">{ev.actor_email}</div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span className="px-2 py-0.5 text-[11px] font-mono font-medium rounded border bg-[#F1F5F9] text-[#0F172A] border-[#E2E8F0] whitespace-nowrap">
                        {ev.action}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-[12px]">
                      <div className="font-medium text-[#0F172A]">{ev.client_name}</div>
                      <div className="font-mono text-[11px] text-[#64748B]">
                        {ev.entity_type} · {ev.entity_id}
                      </div>
                    </td>
                    <td className="py-2.5 px-4 text-[#334155] max-w-[440px]">
                      <div className="break-words font-medium text-[#0F172A]">{ev.details}</div>
                      <AuditDeltaSummary
                        event={ev}
                        clientCurrency={ev.client_id ? clientCurrencyMap[ev.client_id] : undefined}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
