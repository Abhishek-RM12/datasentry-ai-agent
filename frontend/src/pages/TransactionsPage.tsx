import React, { useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { api, extractErrorMessage } from '../services/api';
import { Client, TransactionRecord } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';
import { formatCurrency, isPositiveMoney } from '../utils/money';

export const TransactionsPage: React.FC = () => {
  const [txns, setTxns] = useState<TransactionRecord[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [clientId, setClientId] = useState('');
  const [sourceType, setSourceType] = useState('');
  const [matchStatus, setMatchStatus] = useState('');
  const [q, setQ] = useState('');
  const { pushToast } = useToast();

  const loadData = async () => {
    setLoading(true);
    try {
      const [txRes, clRes] = await Promise.all([
        api.get('/transactions', {
          params: {
            client_id: clientId || undefined,
            source_type: sourceType || undefined,
            match_status: matchStatus || undefined,
            q: q || undefined,
          },
        }),
        api.get('/clients'),
      ]);
      setTxns(txRes.data);
      setClients(clRes.data);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to load transactions.'), 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [clientId, sourceType, matchStatus]);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Transactions Ledger</h1>
        <p className="text-[13px] text-[#64748B]">
          Immutable normalized records parsed from client bank statements and cashbooks.
        </p>
      </div>

      <div className="bg-white border border-[#E2E8F0] rounded-md p-3 flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-[#64748B] absolute left-3 top-2.5" />
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && loadData()}
            placeholder="Search description, reference, or row ID..."
            className="w-full h-9 pl-9 pr-3 text-[13px] border border-[#E2E8F0] rounded focus:outline-none focus:border-[#2563EB]"
          />
        </div>
        <select
          value={clientId}
          onChange={(e) => setClientId(e.target.value)}
          className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
        >
          <option value="">All Clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>
              {c.business_name}
            </option>
          ))}
        </select>
        <select
          value={sourceType}
          onChange={(e) => setSourceType(e.target.value)}
          className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
        >
          <option value="">All Sources</option>
          <option value="bank">Bank Statement</option>
          <option value="cashbook">Cashbook</option>
        </select>
        <select
          value={matchStatus}
          onChange={(e) => setMatchStatus(e.target.value)}
          className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
        >
          <option value="">All Match States</option>
          <option value="matched">Matched</option>
          <option value="date_drift">Date Drift</option>
          <option value="amount_mismatch">Amount Mismatch</option>
          <option value="duplicate">Duplicate</option>
          <option value="bank_charge">Bank Charge</option>
          <option value="unmatched">Unmatched</option>
        </select>
        <button
          onClick={loadData}
          className="h-9 px-3 bg-[#0F172A] text-white text-[12.5px] font-medium rounded"
        >
          Apply
        </button>
      </div>

      <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden">
        {loading ? (
          <TableSkeleton rows={8} />
        ) : txns.length === 0 ? (
          <div className="p-8 text-center text-[13px] text-[#64748B]">No transactions found matching filters.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                  <th className="py-2.5 px-4">Row ID</th>
                  <th className="py-2.5 px-3">Client / Run</th>
                  <th className="py-2.5 px-3">Source</th>
                  <th className="py-2.5 px-3">Date</th>
                  <th className="py-2.5 px-3">Description</th>
                  <th className="py-2.5 px-3">Ref</th>
                  <th className="py-2.5 px-3 text-right">Debit</th>
                  <th className="py-2.5 px-3 text-right">Credit</th>
                  <th className="py-2.5 px-4 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-[12.5px]">
                {txns.map((t) => (
                  <tr key={t.id} className="hover:bg-[#F8FAFC]">
                    <td className="py-2 px-4 font-mono text-[11.5px] font-medium text-[#0F172A]">{t.source_row_id}</td>
                    <td className="py-2 px-3">
                      <div className="font-medium text-[#0F172A]">{t.client_name}</div>
                      <div className="font-mono text-[11px] text-[#64748B]">{t.run_code}</div>
                    </td>
                    <td className="py-2 px-3 uppercase text-[11px] text-[#475569]">{t.source_type}</td>
                    <td className="py-2 px-3 tabular-nums text-[#475569]">{t.txn_date}</td>
                    <td className="py-2 px-3 text-[#0F172A] max-w-[260px] truncate">{t.description}</td>
                    <td className="py-2 px-3 font-mono text-[11.5px] text-[#64748B]">{t.reference || '—'}</td>
                    <td className="py-2 px-3 text-right tabular-nums text-[#0F172A]">
                      {isPositiveMoney(t.debit, t.currency || 'USD')
                        ? formatCurrency(t.debit, t.currency || 'USD')
                        : '—'}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-[#15803D]">
                      {isPositiveMoney(t.credit, t.currency || 'USD')
                        ? formatCurrency(t.credit, t.currency || 'USD')
                        : '—'}
                    </td>
                    <td className="py-2 px-4 text-right">
                      <StatusBadge value={t.match_status} />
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
