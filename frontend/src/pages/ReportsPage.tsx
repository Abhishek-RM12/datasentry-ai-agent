import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Download, FileSpreadsheet, FileText } from 'lucide-react';
import { api, downloadReportFile, extractErrorMessage } from '../services/api';
import { ReconciliationRun } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';
import { formatCurrency } from '../utils/money';

interface ReportPayload {
  client: {
    client_code: string;
    name: string;
    business_name: string;
    financial_year: string;
    currency: string;
  };
  run: {
    id: number;
    run_code: string;
    period_label: string;
    reconciliation_type: string;
    status: string;
    created_by: string;
    created_at: string;
    completed_at: string | null;
    bank_file: string | null;
    cashbook_file: string | null;
  };
  summary: Record<string, string | number>;
  counts: {
    matched_records: number;
    unmatched_records: number;
    total_exceptions: number;
    approved_or_resolved: number;
    pending_items: number;
  };
  exceptions: Array<{
    exception_code: string;
    category: string;
    severity: string;
    status: string;
    title: string;
    currency?: string;
    expected_amount: string;
    actual_amount: string;
    difference_amount: string;
    recommended_action: string;
    resolved_by: string | null;
  }>;
}

export const ReportsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [runs, setRuns] = useState<ReconciliationRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [report, setReport] = useState<ReportPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const { pushToast } = useToast();

  useEffect(() => {
    api
      .get('/reconciliations')
      .then((res) => {
        const list = (res.data as ReconciliationRun[]).filter((r) => r.status !== 'Draft');
        setRuns(list);
        const qId = Number(searchParams.get('runId'));
        const initial = qId && list.some((r) => r.id === qId) ? qId : list[0]?.id || null;
        setSelectedRunId(initial);
      })
      .catch((err) => pushToast(extractErrorMessage(err, 'Unable to load reports.'), 'error'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selectedRunId) {
      setReport(null);
      return;
    }
    api
      .get(`/reports/${selectedRunId}/summary`)
      .then((res) => setReport(res.data))
      .catch((err) => pushToast(extractErrorMessage(err, 'Failed to load report summary.'), 'error'));
  }, [selectedRunId]);

  const handleDownload = async (fmt: 'csv' | 'xlsx' | 'pdf') => {
    if (!report) return;
    try {
      await downloadReportFile(report.run.id, fmt, `DataSentry_${report.run.run_code}`);
      pushToast(`Downloaded ${fmt.toUpperCase()} reconciliation report.`, 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Export failed.'), 'error');
    }
  };

  if (loading) {
    return (
      <div className="bg-white border border-[#E2E8F0] rounded-md">
        <TableSkeleton rows={6} />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Reconciliation Reports</h1>
          <p className="text-[13px] text-[#64748B]">
            Audit-ready CSV, styled Excel (XLSX), and formatted PDF reconciliation statements.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedRunId ?? ''}
            onChange={(e) => {
              const id = Number(e.target.value);
              setSelectedRunId(id);
              setSearchParams({ runId: String(id) });
            }}
            className="h-9 px-3 text-[13px] bg-white border border-[#E2E8F0] rounded"
          >
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.run_code} — {r.client_name} ({r.period_label})
              </option>
            ))}
          </select>
          {report && (
            <>
              <button
                onClick={() => handleDownload('csv')}
                className="h-9 px-3 text-[12.5px] font-medium bg-white border border-[#E2E8F0] hover:bg-[#F8FAFC] rounded inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                CSV
              </button>
              <button
                onClick={() => handleDownload('xlsx')}
                className="h-9 px-3 text-[12.5px] font-medium bg-white border border-[#E2E8F0] hover:bg-[#F8FAFC] rounded inline-flex items-center gap-1.5"
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-[#15803D]" />
                XLSX
              </button>
              <button
                onClick={() => handleDownload('pdf')}
                className="h-9 px-3 text-[12.5px] font-medium bg-[#2563EB] hover:bg-[#1D4ED8] text-white rounded inline-flex items-center gap-1.5"
              >
                <FileText className="w-3.5 h-3.5" />
                Download PDF
              </button>
            </>
          )}
        </div>
      </div>

      {!report ? (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-8 text-center text-[13px] text-[#64748B]">
          No completed or processed reconciliation runs available for reporting yet.
        </div>
      ) : (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-6 space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4 border-b border-[#E2E8F0] pb-4">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                Auditable Reconciliation Statement
              </div>
              <h2 className="text-[18px] font-semibold text-[#0F172A] mt-0.5">
                {report.client.business_name} ({report.client.client_code})
              </h2>
              <div className="text-[12.5px] text-[#475569] mt-1 space-y-0.5">
                <div>
                  Period: <strong>{report.run.period_label}</strong> · Financial Year: {report.client.financial_year} · Run ID:{' '}
                  <span className="font-mono">{report.run.run_code}</span>
                </div>
                <div>
                  Source Files: Bank (<span className="font-mono">{report.run.bank_file}</span>) vs. Cashbook (
                  <span className="font-mono">{report.run.cashbook_file}</span>)
                </div>
              </div>
            </div>
            <div className="flex flex-col items-start sm:items-end gap-1">
              <StatusBadge value={report.run.status} />
              <span className="text-[11.5px] text-[#64748B]">Prepared by {report.run.created_by}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              { label: 'Bank Txns', val: report.summary.total_bank_transactions ?? 0 },
              { label: 'Cashbook Txns', val: report.summary.total_cashbook_transactions ?? 0 },
              { label: 'Matched Records', val: report.counts.matched_records },
              { label: 'Approved / Resolved', val: report.counts.approved_or_resolved },
              { label: 'Pending Items', val: report.counts.pending_items },
              {
                label: 'Unresolved Variance',
                val: formatCurrency(report.summary.unresolved_variance ?? '0', report.client.currency || 'USD'),
              },
            ].map((item) => (
              <div key={item.label} className="p-3 bg-[#F8FAFC] border border-[#E2E8F0] rounded">
                <div className="text-[11px] text-[#64748B]">{item.label}</div>
                <div className="text-[16px] font-semibold text-[#0F172A] tabular-nums mt-0.5">{item.val}</div>
              </div>
            ))}
          </div>

          <div>
            <h3 className="text-[14px] font-semibold text-[#0F172A] mb-2">Exceptions, Adjustments & Sign-Off Schedule</h3>
            <div className="border border-[#E2E8F0] rounded overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                    <th className="py-2 px-3">Code</th>
                    <th className="py-2 px-2">Category</th>
                    <th className="py-2 px-2">Description</th>
                    <th className="py-2 px-2 text-right">Difference</th>
                    <th className="py-2 px-2">Status</th>
                    <th className="py-2 px-3">Reviewed By</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] text-[12.5px]">
                  {report.exceptions.map((e) => (
                    <tr key={e.exception_code}>
                      <td className="py-2 px-3 font-mono font-semibold text-[#0F172A]">{e.exception_code}</td>
                      <td className="py-2 px-2">
                        <StatusBadge value={e.category} />
                      </td>
                      <td className="py-2 px-2 text-[#0F172A]">{e.title}</td>
                      <td className="py-2 px-2 text-right tabular-nums font-medium">
                        {formatCurrency(e.difference_amount, e.currency || report.client.currency || 'USD')}
                      </td>
                      <td className="py-2 px-2">
                        <StatusBadge value={e.status} />
                      </td>
                      <td className="py-2 px-3 text-[#475569]">{e.resolved_by || 'Pending'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
