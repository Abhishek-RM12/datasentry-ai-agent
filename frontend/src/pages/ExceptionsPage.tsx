import React, { useEffect, useState } from 'react';
import { api, extractErrorMessage } from '../services/api';
import { Client, DiscrepancyException } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { EvidenceInspector, TreatmentConfirmPayload } from '../components/EvidenceInspector';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';
import { formatCurrency } from '../utils/money';

export const ExceptionsPage: React.FC = () => {
  const [exceptions, setExceptions] = useState<DiscrepancyException[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [loading, setLoading] = useState(true);
  const [clientId, setClientId] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [investigating, setInvestigating] = useState(false);
  const { pushToast } = useToast();

  const loadData = async () => {
    setLoading(true);
    try {
      const [excRes, clRes] = await Promise.all([
        api.get('/exceptions', {
          params: {
            client_id: clientId || undefined,
            status_filter: statusFilter || undefined,
          },
        }),
        api.get('/clients'),
      ]);
      const list = excRes.data as DiscrepancyException[];
      setExceptions(list);
      setClients(clRes.data);
      if (list.length > 0 && !list.some((x) => x.id === selectedId)) {
        setSelectedId(list[0].id);
      } else if (list.length === 0) {
        setSelectedId(null);
      }
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to load exception queue.'), 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [clientId, statusFilter]);

  const handleDecision = async (
    exceptionId: number,
    decision: 'approved' | 'rejected' | 'manual_resolved',
    comment: string,
  ) => {
    setSubmitting(true);
    try {
      await api.post(`/exceptions/${exceptionId}/decision`, { decision, comment });
      await loadData();
      pushToast(`Exception decision recorded (${decision.replace('_', ' ')}).`, 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to record decision.'), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleApplyCorrection = async (exceptionId: number, comment: string) => {
    setSubmitting(true);
    try {
      await api.post(`/exceptions/${exceptionId}/apply-correction`, { decision: 'approved', comment });
      await loadData();
      pushToast('Approved adjustment posted to ledger.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to apply correction.'), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmTreatment = async (exceptionId: number, payload: TreatmentConfirmPayload) => {
    setSubmitting(true);
    try {
      await api.post(`/exceptions/${exceptionId}/confirm-treatment`, payload);
      await loadData();
      pushToast('Confirmed accounting treatment for exception.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to confirm accounting treatment.'), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeApproval = async (exceptionId: number, comment: string) => {
    setSubmitting(true);
    try {
      await api.post(`/exceptions/${exceptionId}/revoke`, { comment });
      await loadData();
      pushToast('Approval revoked; exception returned to Open.', 'info');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to revoke approval.'), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleVerifyCorrection = async (exceptionId: number, comment: string) => {
    setSubmitting(true);
    try {
      await api.post(`/exceptions/${exceptionId}/verify`, { decision: 'approved', comment });
      await loadData();
      pushToast('Applied correction verified.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to verify correction.'), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleReinvestigate = async (exceptionId: number) => {
    setInvestigating(true);
    try {
      const res = await api.post(`/exceptions/${exceptionId}/investigate`);
      await loadData();
      const src = res.data.trace?.explanation_source || 'unknown';
      pushToast(`Investigation complete (${src}).`, src === 'deterministic_fallback' ? 'info' : 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Investigation failed.'), 'error');
    } finally {
      setInvestigating(false);
    }
  };

  const selectedExc = exceptions.find((e) => e.id === selectedId) || null;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Exception Queue</h1>
          <p className="text-[13px] text-[#64748B]">
            Review discrepancies across all client runs, verify source evidence, and approve or reject corrections.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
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
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-9 px-2.5 text-[13px] bg-white border border-[#E2E8F0] rounded"
          >
            <option value="">All Statuses</option>
            <option value="Open">Open</option>
            <option value="Approved">Approved (Pending Apply)</option>
            <option value="Pending Verification">Pending Verification</option>
            <option value="Applied">Applied</option>
            <option value="Verified">Verified</option>
            <option value="Resolved">Resolved</option>
            <option value="Rejected">Rejected</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_410px] gap-4 items-start">
        <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden min-w-0">
          {loading ? (
            <TableSkeleton rows={6} />
          ) : exceptions.length === 0 ? (
            <div className="p-10 text-center text-[13px] text-[#64748B]">
              No discrepancies match the selected filters.
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[680px] overflow-y-auto">
              <table className="w-full text-left border-collapse">
                <thead className="sticky top-0 bg-[#F8FAFC] z-10">
                  <tr className="border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                    <th className="py-2.5 px-2.5">Exception</th>
                    <th className="py-2.5 px-2">Client</th>
                    <th className="py-2.5 px-2">Category</th>
                    <th className="py-2.5 px-2 text-right">Variance</th>
                    <th className="py-2.5 px-2.5 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] text-[12px]">
                  {exceptions.map((e) => (
                    <tr
                      key={e.id}
                      onClick={() => setSelectedId(e.id)}
                      className={`cursor-pointer transition-colors ${
                        e.id === selectedId ? 'bg-[#EFF6FF]' : 'hover:bg-[#F8FAFC]'
                      }`}
                    >
                      <td className="py-2.5 px-2.5">
                        <div className="font-mono text-[11.5px] font-semibold text-[#2563EB]">{e.exception_code}</div>
                        <div className="text-[#0F172A] max-w-[165px] truncate">{e.title}</div>
                      </td>
                      <td className="py-2.5 px-2 text-[#475569]">
                        <div className="truncate max-w-[115px]">{e.client_name}</div>
                        <div className="font-mono text-[10.5px] text-[#64748B]">{e.run_code}</div>
                      </td>
                      <td className="py-2.5 px-2 whitespace-nowrap">
                        <StatusBadge value={e.category} />
                      </td>
                      <td className="py-2.5 px-2 text-right font-medium tabular-nums whitespace-nowrap">
                        {formatCurrency(e.difference_amount, e.currency || 'USD')}
                      </td>
                      <td className="py-2.5 px-2.5 text-right whitespace-nowrap">
                        <StatusBadge value={e.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="xl:sticky xl:top-[72px] xl:h-[680px]">
          <EvidenceInspector
            exception={selectedExc}
            onDecision={handleDecision}
            onConfirmTreatment={handleConfirmTreatment}
            onRevokeApproval={handleRevokeApproval}
            onApplyCorrection={handleApplyCorrection}
            onVerifyCorrection={handleVerifyCorrection}
            onReinvestigate={handleReinvestigate}
            submitting={submitting}
            investigating={investigating}
          />
        </div>
      </div>
    </div>
  );
};
