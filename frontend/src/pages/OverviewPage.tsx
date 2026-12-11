import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Users,
  CheckCircle2,
  ArrowLeftRight,
  AlertTriangle,
  Clock,
  ArrowUpRight,
} from 'lucide-react';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';
import { api, extractErrorMessage } from '../services/api';
import { DashboardOverview } from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { CardSkeleton, TableSkeleton } from '../components/ui/Skeleton';
import { formatCurrency } from '../utils/money';

export const OverviewPage: React.FC = () => {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    api
      .get('/dashboard/overview')
      .then((res) => {
        if (active) setData(res.data);
      })
      .catch((err) => {
        if (active) setError(extractErrorMessage(err, 'Failed to load dashboard overview.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return (
      <div className="space-y-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
          {Array.from({ length: 5 }).map((_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
        <div className="bg-white border border-[#E2E8F0] rounded-md">
          <TableSkeleton rows={6} />
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="bg-white border border-[#FECACA] rounded-md p-6 text-[13px] text-[#B91C1C]">
        {error || 'Unable to render dashboard metrics.'}
      </div>
    );
  }

  const { kpis, status_overview, monthly_activity, recent_runs, recent_exceptions } = data;

  const kpiCards = [
    {
      label: 'Total Clients',
      value: kpis.total_clients.toLocaleString(),
      sub: 'Active entities',
      icon: Users,
      tone: 'text-[#0F172A]',
    },
    {
      label: 'Reconciliations Completed',
      value: kpis.reconciliations_completed.toLocaleString(),
      sub: `${kpis.total_runs} total runs`,
      icon: CheckCircle2,
      tone: 'text-[#15803D]',
    },
    {
      label: 'Transactions Processed',
      value: kpis.transactions_processed.toLocaleString(),
      sub: `${kpis.average_match_rate}% avg match`,
      icon: ArrowLeftRight,
      tone: 'text-[#2563EB]',
    },
    {
      label: 'Unresolved Discrepancies',
      value: kpis.unresolved_discrepancies.toLocaleString(),
      sub: 'Requires review',
      icon: AlertTriangle,
      tone: kpis.unresolved_discrepancies > 0 ? 'text-[#B91C1C]' : 'text-[#15803D]',
    },
    {
      label: 'Pending Approvals',
      value: kpis.pending_approvals.toLocaleString(),
      sub: 'Awaiting sign-off',
      icon: Clock,
      tone: kpis.pending_approvals > 0 ? 'text-[#B45309]' : 'text-[#0F172A]',
    },
  ];

  const statusRows = [
    { label: 'Completed', count: status_overview['Completed'] || 0, color: 'bg-[#15803D]' },
    { label: 'Pending Approval', count: status_overview['Pending Approval'] || 0, color: 'bg-[#B45309]' },
    { label: 'Flagged', count: status_overview['Flagged'] || 0, color: 'bg-[#B91C1C]' },
    { label: 'Draft / Ready', count: (status_overview['Draft'] || 0) + (status_overview['Mapping Ready'] || 0), color: 'bg-[#2563EB]' },
  ];
  const totalStatusRuns = Math.max(kpis.total_runs, 1);

  return (
    <div className="space-y-5">
      {/* Header Row */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold text-[#0F172A] tracking-tight">Reconciliation Operations</h1>
          <p className="text-[13px] text-[#64748B]">
            Real-time metrics computed from uploaded bank statements, cashbooks, and verified exception queues.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {data.has_demo_data && (
            <span className="px-2.5 py-1 text-[11px] font-medium rounded border bg-white text-[#475569] border-[#E2E8F0] whitespace-nowrap">
              Demo Data · {data.llm_mode === 'llm' ? 'LLM Active' : 'Deterministic Agent'}
            </span>
          )}
        </div>
      </div>

      {/* 5 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-4">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <div key={card.label} className="bg-white border border-[#E2E8F0] rounded-md p-4">
              <div className="flex items-center justify-between text-[#64748B] mb-2">
                <span className="text-[12px] font-medium">{card.label}</span>
                <Icon className="w-4 h-4 text-[#64748B]" />
              </div>
              <div className="flex items-baseline justify-between gap-2">
                <span className={`text-[24px] font-semibold tabular-nums tracking-tight ${card.tone}`}>
                  {card.value}
                </span>
                <span className="text-[11px] text-[#64748B] tabular-nums">{card.sub}</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Middle Analytics Row */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-[#E2E8F0] rounded-md p-4">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h2 className="text-[14px] font-semibold text-[#0F172A]">Reconciliation Activity by Period</h2>
              <p className="text-[12px] text-[#64748B]">Matched transactions vs. flagged exceptions across processed runs</p>
            </div>
          </div>
          <div className="h-[220px] w-full">
            {monthly_activity.length === 0 ? (
              <div className="h-full flex items-center justify-center text-[13px] text-[#64748B]">
                No completed runs yet. Start a reconciliation to generate period analytics.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthly_activity} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis dataKey="period" tick={{ fontSize: 12, fill: '#64748B' }} axisLine={{ stroke: '#E2E8F0' }} tickLine={false} />
                  <YAxis tick={{ fontSize: 12, fill: '#64748B' }} axisLine={false} tickLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#FFFFFF',
                      border: '1px solid #E2E8F0',
                      borderRadius: '6px',
                      fontSize: '12px',
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  <Bar dataKey="reconciled" name="Matched Txns" fill="#2563EB" radius={[3, 3, 0, 0]} maxBarSize={42} />
                  <Bar dataKey="exceptions" name="Exceptions" fill="#B91C1C" radius={[3, 3, 0, 0]} maxBarSize={42} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="lg:col-span-5 bg-white border border-[#E2E8F0] rounded-md p-4 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <div>
                <h2 className="text-[14px] font-semibold text-[#0F172A]">Reconciliation Status Overview</h2>
                <p className="text-[12px] text-[#64748B]">Run distribution across {kpis.total_runs} active cycles</p>
              </div>
            </div>
            <div className="space-y-3.5 mt-4">
              {statusRows.map((row) => {
                const pct = Math.round((row.count / totalStatusRuns) * 100);
                return (
                  <div key={row.label}>
                    <div className="flex items-center justify-between text-[12px] mb-1">
                      <span className="font-medium text-[#0F172A]">{row.label}</span>
                      <span className="text-[#64748B] tabular-nums">
                        {row.count} ({pct}%)
                      </span>
                    </div>
                    <div className="h-2 bg-[#F1F5F9] rounded overflow-hidden">
                      <div className={`h-full ${row.color}`} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="pt-3 mt-4 border-t border-[#E2E8F0] flex items-center justify-between text-[12px]">
            <span className="text-[#64748B]">Average Deterministic Match Rate</span>
            <span className="font-semibold text-[#0F172A] tabular-nums">{kpis.average_match_rate}%</span>
          </div>
        </div>
      </div>

      {/* Bottom Operational Row */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-[#E2E8F0] rounded-md overflow-hidden">
          <div className="px-4 py-3 border-b border-[#E2E8F0] flex items-center justify-between">
            <div>
              <h2 className="text-[14px] font-semibold text-[#0F172A]">Recent Reconciliation Runs</h2>
              <p className="text-[12px] text-[#64748B]">Click any run to open the split-pane workbench</p>
            </div>
            <button
              onClick={() => navigate('/reconciliation')}
              className="text-[12px] font-medium text-[#2563EB] hover:underline"
            >
              View workspace
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                  <th className="py-2.5 px-4">Client</th>
                  <th className="py-2.5 px-3">Period</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3 text-right">Matched %</th>
                  <th className="py-2.5 px-4 text-right">Open</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-[13px]">
                {recent_runs.map((r) => (
                  <tr
                    key={r.id}
                    onClick={() => navigate(`/reconciliation?runId=${r.id}`)}
                    className="hover:bg-[#F8FAFC] cursor-pointer transition-colors"
                  >
                    <td className="py-2.5 px-4 font-medium text-[#0F172A]">
                      <div>{r.client_name}</div>
                      <div className="text-[11px] font-mono text-[#64748B]">{r.run_code}</div>
                    </td>
                    <td className="py-2.5 px-3 text-[#475569]">{r.period_label}</td>
                    <td className="py-2.5 px-3">
                      <StatusBadge value={r.status} />
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums font-medium">{r.match_rate_pct}%</td>
                    <td className="py-2.5 px-4 text-right tabular-nums text-[#475569]">{r.unresolved_exceptions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="lg:col-span-5 bg-white border border-[#E2E8F0] rounded-md overflow-hidden">
          <div className="px-4 py-3 border-b border-[#E2E8F0] flex items-center justify-between">
            <div>
              <h2 className="text-[14px] font-semibold text-[#0F172A]">Recent High-Priority Exceptions</h2>
              <p className="text-[12px] text-[#64748B]">Discrepancies awaiting accountant review</p>
            </div>
            <button
              onClick={() => navigate('/exceptions')}
              className="text-[12px] font-medium text-[#2563EB] hover:underline"
            >
              Exception queue
            </button>
          </div>
          <div className="divide-y divide-[#E2E8F0]">
            {recent_exceptions.length === 0 ? (
              <div className="p-6 text-center text-[13px] text-[#64748B]">
                All discrepancies across active runs have been resolved.
              </div>
            ) : (
              recent_exceptions.map((exc) => (
                <div key={exc.id} className="px-4 py-3 flex items-center justify-between gap-3 hover:bg-[#F8FAFC]">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 mb-0.5">
                      <span className="font-mono text-[11px] font-semibold text-[#0F172A]">{exc.exception_code}</span>
                      <StatusBadge value={exc.severity} />
                      <StatusBadge value={exc.category} />
                    </div>
                    <div className="text-[13px] font-medium text-[#0F172A] truncate">{exc.title}</div>
                    <div className="text-[11px] text-[#64748B] tabular-nums">
                      {exc.client_name} · Variance: {formatCurrency(exc.difference_amount, exc.currency || 'USD')}
                    </div>
                  </div>
                  <button
                    onClick={() => navigate(`/reconciliation?runId=${exc.run_id}&exc=${exc.exception_code}`)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-[12px] font-medium text-[#0F172A] bg-white border border-[#E2E8F0] hover:border-[#2563EB] hover:text-[#2563EB] rounded shrink-0 transition-colors"
                  >
                    Inspect
                    <ArrowUpRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
