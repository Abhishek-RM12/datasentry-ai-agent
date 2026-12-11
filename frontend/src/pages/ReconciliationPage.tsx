import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  CheckCircle2,
  UploadCloud,
  FileSpreadsheet,
  Trash2,
  ArrowRight,
  ArrowLeft,
  Loader2,
  Search,
  Download,
  Bot,
  Plus,
  Building2,
  Lock,
} from 'lucide-react';
import { api, downloadReportFile, extractErrorMessage } from '../services/api';
import { formatCurrency, isPositiveMoney } from '../utils/money';
import {
  Client,
  DiscrepancyException,
  ReconciliationDetail,
  ReconciliationRun,
  UploadedDocument,
} from '../types';
import { StatusBadge } from '../components/ui/Badge';
import { EvidenceInspector, TreatmentConfirmPayload } from '../components/EvidenceInspector';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useToast } from '../components/ui/Toast';

type WizardStep = 1 | 2 | 3 | 4 | 5 | 6;
type WorkbenchTab = 'exceptions' | 'matched' | 'unmatched_bank' | 'unmatched_cashbook' | 'duplicates' | 'agent_logs';

const TARGET_FIELDS = [
  { key: 'transaction_date', label: 'Transaction Date *' },
  { key: 'description', label: 'Description *' },
  { key: 'debit', label: 'Debit (Outflow)' },
  { key: 'credit', label: 'Credit (Inflow)' },
  { key: 'amount', label: 'Signed Amount' },
  { key: 'reference', label: 'Transaction Reference' },
  { key: 'balance', label: 'Running Balance' },
] as const;

const PIPELINE_STAGES = [
  'Reading uploaded files',
  'Validating financial records',
  'Normalizing dates and amounts',
  'Matching transactions',
  'Detecting discrepancies',
  'Investigating exceptions',
  'Preparing reconciliation results',
];

export const ReconciliationPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [runs, setRuns] = useState<ReconciliationRun[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [loadingInit, setLoadingInit] = useState(true);

  const [step, setStep] = useState<WizardStep>(6);
  const [selectedClientId, setSelectedClientId] = useState<number | ''>('');
  const [periodLabel, setPeriodLabel] = useState('Dec 2026');
  const [quickClientOpen, setQuickClientOpen] = useState(false);
  const [quickClient, setQuickClient] = useState({
    name: '',
    business_name: '',
    contact_email: '',
    financial_year: 'FY 2025-26',
  });

  const [activeRunId, setActiveRunId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ReconciliationDetail | null>(null);

  // Upload state
  const [bankUploadPct, setBankUploadPct] = useState<number | null>(null);
  const [cbUploadPct, setCbUploadPct] = useState<number | null>(null);
  const [uploadError, setUploadError] = useState('');

  // Mapping state
  const [bankMapping, setBankMapping] = useState<Record<string, string | null>>({});
  const [cbMapping, setCbMapping] = useState<Record<string, string | null>>({});

  // Processing state
  const [runningPipeline, setRunningPipeline] = useState(false);

  // Step 6 Workbench state
  const [activeTab, setActiveTab] = useState<WorkbenchTab>('exceptions');
  const [tableSearch, setTableSearch] = useState('');
  const [selectedExcId, setSelectedExcId] = useState<number | null>(null);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [reinvestigating, setReinvestigating] = useState(false);

  const loadRunsAndClients = async () => {
    setLoadingInit(true);
    try {
      const [runsRes, clientsRes] = await Promise.all([api.get('/reconciliations'), api.get('/clients')]);
      setRuns(runsRes.data);
      setClients(clientsRes.data);
      return { runs: runsRes.data as ReconciliationRun[], clients: clientsRes.data as Client[] };
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to load reconciliation workspace.'), 'error');
      return { runs: [], clients: [] };
    } finally {
      setLoadingInit(false);
    }
  };

  const loadRunDetail = async (runId: number, focusExcCode?: string | null) => {
    try {
      const res = await api.get(`/reconciliations/${runId}`);
      const d = res.data as ReconciliationDetail;
      setDetail(d);
      setActiveRunId(runId);

      const bMap = d.run.column_mappings?.bank_mapping || d.bank_doc?.suggested_mapping?.mapping || {};
      const cMap = d.run.column_mappings?.cashbook_mapping || d.cashbook_doc?.suggested_mapping?.mapping || {};
      setBankMapping(bMap);
      setCbMapping(cMap);

      if (d.exceptions.length > 0) {
        const matchExc = focusExcCode
          ? d.exceptions.find((e) => e.exception_code === focusExcCode)
          : d.exceptions[0];
        setSelectedExcId((matchExc || d.exceptions[0]).id);
      } else {
        setSelectedExcId(null);
      }

      if (d.run.status === 'Draft') setStep(3);
      else if (d.run.status === 'Mapping Ready') setStep(4);
      else setStep(6);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to load reconciliation run details.'), 'error');
    }
  };

  useEffect(() => {
    loadRunsAndClients().then(({ runs: rList, clients: cList }) => {
      const isNew = searchParams.get('new') === '1';
      const qRunId = searchParams.get('runId');
      const qExc = searchParams.get('exc');
      const qClientId = searchParams.get('clientId');

      if (isNew) {
        setDetail(null);
        setActiveRunId(null);
        setStep(1);
        if (qClientId) setSelectedClientId(Number(qClientId));
        else if (cList.length > 0) setSelectedClientId(cList[0].id);
      } else if (qRunId) {
        loadRunDetail(Number(qRunId), qExc);
      } else if (rList.length > 0) {
        loadRunDetail(rList[0].id);
      } else {
        setStep(1);
      }
    });
  }, [searchParams.get('new'), searchParams.get('runId')]);

  const startNewWorkflow = () => {
    setSearchParams({ new: '1' });
    setDetail(null);
    setActiveRunId(null);
    setUploadError('');
    setStep(1);
    if (!selectedClientId && clients.length > 0) {
      setSelectedClientId(clients[0].id);
    }
  };

  const handleQuickClientCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await api.post('/clients', {
        name: quickClient.name,
        business_name: quickClient.business_name || quickClient.name,
        contact_email: quickClient.contact_email,
        financial_year: quickClient.financial_year,
        currency: 'USD',
      });
      const created = res.data as Client;
      setClients((prev) => [created, ...prev]);
      setSelectedClientId(created.id);
      setQuickClientOpen(false);
      pushToast(`Created client ${created.business_name}.`, 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to create client.'), 'error');
    }
  };

  const ensureDraftRunAndGoStep3 = async () => {
    if (!selectedClientId) {
      pushToast('Please select a client first.', 'error');
      return;
    }
    if (!activeRunId || detail?.run.client_id !== Number(selectedClientId)) {
      try {
        const res = await api.post('/reconciliations', {
          client_id: Number(selectedClientId),
          reconciliation_type: 'bank_vs_cashbook',
          period_label: periodLabel.trim() || 'Dec 2026',
        });
        const newRunId = res.data.id as number;
        await loadRunDetail(newRunId);
        await loadRunsAndClients();
        setStep(3);
      } catch (err) {
        pushToast(extractErrorMessage(err, 'Failed to initialize reconciliation run.'), 'error');
      }
    } else {
      setStep(3);
    }
  };

  const handleFileUpload = async (sourceType: 'bank' | 'cashbook', file: File) => {
    if (!activeRunId) return;
    setUploadError('');
    const setPct = sourceType === 'bank' ? setBankUploadPct : setCbUploadPct;
    setPct(5);
    const fd = new FormData();
    fd.append('source_type', sourceType);
    fd.append('file', file);

    try {
      await api.post(`/reconciliations/${activeRunId}/upload`, fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (evt) => {
          if (evt.total) {
            setPct(Math.round((evt.loaded / evt.total) * 100));
          }
        },
      });
      await loadRunDetail(activeRunId);
      setStep(3);
      pushToast(`Uploaded ${sourceType} file '${file.name}'.`, 'success');
    } catch (err) {
      setUploadError(extractErrorMessage(err, `Upload failed for ${file.name}.`));
    } finally {
      setPct(null);
    }
  };

  const handleLoadSamplePack = async () => {
    if (!activeRunId) return;
    setUploadError('');
    try {
      await api.post(`/reconciliations/${activeRunId}/load-sample`, null, { params: { pack: 'kestrel' } });
      await loadRunDetail(activeRunId);
      setStep(3);
      pushToast('Loaded real CSV & XLSX sample files for column mapping.', 'success');
    } catch (err) {
      setUploadError(extractErrorMessage(err, 'Unable to load sample pack.'));
    }
  };

  const handleRemoveFile = async (sourceType: 'bank' | 'cashbook') => {
    if (!activeRunId) return;
    try {
      await api.delete(`/reconciliations/${activeRunId}/files/${sourceType}`);
      await loadRunDetail(activeRunId);
      setStep(3);
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to remove file.'), 'error');
    }
  };

  const handleConfirmAndRun = async () => {
    if (!activeRunId) return;
    try {
      await api.put(`/reconciliations/${activeRunId}/mappings`, {
        bank_mapping: {
          transaction_date: bankMapping.transaction_date || '',
          description: bankMapping.description || '',
          debit: bankMapping.debit || null,
          credit: bankMapping.credit || null,
          amount: bankMapping.amount || null,
          reference: bankMapping.reference || null,
          balance: bankMapping.balance || null,
        },
        cashbook_mapping: {
          transaction_date: cbMapping.transaction_date || '',
          description: cbMapping.description || '',
          debit: cbMapping.debit || null,
          credit: cbMapping.credit || null,
          amount: cbMapping.amount || null,
          reference: cbMapping.reference || null,
          balance: cbMapping.balance || null,
        },
      });
      setStep(5);
      setRunningPipeline(true);
      const res = await api.post(`/reconciliations/${activeRunId}/run`);
      setDetail(res.data);
      const updatedDetail = res.data as ReconciliationDetail;
      if (updatedDetail.exceptions.length > 0) {
        setSelectedExcId(updatedDetail.exceptions[0].id);
        setActiveTab('exceptions');
      } else {
        setSelectedExcId(null);
        setActiveTab('matched');
      }
      await loadRunsAndClients();
      setStep(6);
      pushToast('Reconciliation pipeline completed.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Reconciliation run failed.'), 'error');
      setStep(4);
    } finally {
      setRunningPipeline(false);
    }
  };

  const handleDecision = async (
    exceptionId: number,
    decision: 'approved' | 'rejected' | 'manual_resolved',
    comment: string,
  ) => {
    if (!activeRunId) return;
    setSubmittingDecision(true);
    try {
      await api.post(`/exceptions/${exceptionId}/decision`, { decision, comment });
      await loadRunDetail(activeRunId, selectedException?.exception_code);
      await loadRunsAndClients();
      pushToast(`Recorded decision (${decision.replace('_', ' ')}).`, 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to submit decision.'), 'error');
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleApplyCorrection = async (exceptionId: number, comment: string) => {
    if (!activeRunId) return;
    setSubmittingDecision(true);
    try {
      await api.post(`/exceptions/${exceptionId}/apply-correction`, { decision: 'approved', comment });
      await loadRunDetail(activeRunId, selectedException?.exception_code);
      await loadRunsAndClients();
      pushToast('Approved adjustment posted to ledger.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to apply correction.'), 'error');
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleConfirmTreatment = async (exceptionId: number, payload: TreatmentConfirmPayload) => {
    if (!activeRunId) return;
    setSubmittingDecision(true);
    try {
      await api.post(`/exceptions/${exceptionId}/confirm-treatment`, payload);
      await loadRunDetail(activeRunId, selectedException?.exception_code);
      pushToast('Confirmed accounting treatment for exception.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Unable to confirm accounting treatment.'), 'error');
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleRevokeApproval = async (exceptionId: number, comment: string) => {
    if (!activeRunId) return;
    setSubmittingDecision(true);
    try {
      await api.post(`/exceptions/${exceptionId}/revoke`, { comment });
      await loadRunDetail(activeRunId, selectedException?.exception_code);
      await loadRunsAndClients();
      pushToast('Approval revoked; exception returned to Open.', 'info');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to revoke approval.'), 'error');
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleVerifyCorrection = async (exceptionId: number, comment: string) => {
    if (!activeRunId) return;
    setSubmittingDecision(true);
    try {
      await api.post(`/exceptions/${exceptionId}/verify`, { decision: 'approved', comment });
      await loadRunDetail(activeRunId, selectedException?.exception_code);
      await loadRunsAndClients();
      pushToast('Applied correction verified.', 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Failed to verify correction.'), 'error');
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleReinvestigate = async (exceptionId: number) => {
    if (!activeRunId) return;
    setReinvestigating(true);
    try {
      const res = await api.post(`/exceptions/${exceptionId}/investigate`);
      await loadRunDetail(activeRunId, res.data.exception.exception_code);
      const src = res.data.trace?.explanation_source || 'unknown';
      pushToast(`Investigation complete (${src}).`, src === 'deterministic_fallback' ? 'info' : 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Investigation failed.'), 'error');
    } finally {
      setReinvestigating(false);
    }
  };

  const selectedException: DiscrepancyException | null = useMemo(() => {
    if (!detail || !selectedExcId) return null;
    return detail.exceptions.find((e) => e.id === selectedExcId) || null;
  }, [detail, selectedExcId]);

  const filteredExceptions = useMemo(() => {
    if (!detail) return [];
    const q = tableSearch.trim().toLowerCase();
    return detail.exceptions.filter((e) => {
      if (!q) return true;
      return (
        e.exception_code.toLowerCase().includes(q) ||
        e.title.toLowerCase().includes(q) ||
        e.category.toLowerCase().includes(q)
      );
    });
  }, [detail, tableSearch]);

  const filteredTxns = useMemo(() => {
    if (!detail) return [];
    const q = tableSearch.trim().toLowerCase();
    return detail.transactions.filter((t) => {
      if (activeTab === 'matched' && !['matched', 'date_drift'].includes(t.match_status)) return false;
      if (activeTab === 'unmatched_bank' && !(t.source_type === 'bank' && ['unmatched', 'bank_charge'].includes(t.match_status))) return false;
      if (activeTab === 'unmatched_cashbook' && !(t.source_type === 'cashbook' && t.match_status === 'unmatched')) return false;
      if (activeTab === 'duplicates' && t.match_status !== 'duplicate') return false;
      if (!q) return true;
      return (
        t.description.toLowerCase().includes(q) ||
        t.source_row_id.toLowerCase().includes(q) ||
        t.reference.toLowerCase().includes(q)
      );
    });
  }, [detail, activeTab, tableSearch]);

  const handleExport = async (fmt: 'csv' | 'xlsx' | 'pdf') => {
    if (!detail) return;
    try {
      await downloadReportFile(detail.run.id, fmt, `DataSentry_${detail.run.run_code}`);
      pushToast(`Exported ${fmt.toUpperCase()} report.`, 'success');
    } catch (err) {
      pushToast(extractErrorMessage(err, 'Report export failed.'), 'error');
    }
  };

  if (loadingInit) {
    return (
      <div className="bg-white border border-[#E2E8F0] rounded-md">
        <TableSkeleton rows={6} />
      </div>
    );
  }

  const wizardSteps = [
    { num: 1, label: 'Client' },
    { num: 2, label: 'Type' },
    { num: 3, label: 'Upload Files' },
    { num: 4, label: 'Column Mapping' },
    { num: 5, label: 'Processing' },
    { num: 6, label: 'Results & Review' },
  ] as const;

  const s = detail?.run.summary || {};

  return (
    <div className="space-y-4">
      {/* Top Run Selector & Actions */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 bg-white border border-[#E2E8F0] rounded-md px-4 py-3">
        <div className="flex flex-wrap items-center gap-3 min-w-0">
          <div className="min-w-0 flex-1 sm:flex-initial">
            <h1 className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
              Reconciliation Run
            </h1>
            <select
              value={activeRunId ?? ''}
              onChange={(e) => {
                const id = Number(e.target.value);
                if (id) {
                  setSearchParams({ runId: String(id) });
                  loadRunDetail(id);
                }
              }}
              className="mt-0.5 h-9 max-w-full w-full sm:w-auto px-2.5 text-[13px] font-medium text-[#0F172A] bg-white border border-[#E2E8F0] rounded truncate focus:outline-none focus:border-[#2563EB]"
            >
              <option value="" disabled>
                Select a reconciliation run...
              </option>
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.run_code} — {r.client_name} ({r.period_label})
                </option>
              ))}
            </select>
          </div>
          {detail && (
            <div className="flex items-center gap-2 pt-3 lg:pt-4">
              <StatusBadge value={detail.run.status} />
              <span className="text-[12px] text-[#64748B]">{detail.run.financial_year}</span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {detail && step === 6 && (
            <>
              <button
                onClick={() => handleExport('pdf')}
                className="h-8 px-2.5 text-[12px] font-medium text-[#0F172A] bg-white border border-[#E2E8F0] hover:bg-[#F8FAFC] rounded inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                PDF Report
              </button>
              <button
                onClick={() => handleExport('xlsx')}
                className="h-8 px-2.5 text-[12px] font-medium text-[#0F172A] bg-white border border-[#E2E8F0] hover:bg-[#F8FAFC] rounded inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                XLSX
              </button>
              <button
                onClick={() => navigate(`/reports?runId=${detail.run.id}`)}
                className="h-8 px-2.5 text-[12px] font-medium text-[#2563EB] bg-[#EFF6FF] border border-[#DBEAFE] hover:bg-[#DBEAFE]/60 rounded"
              >
                Full Report View
              </button>
            </>
          )}
          <button
            onClick={startNewWorkflow}
            className="h-8 px-3 bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-[12px] font-medium rounded inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            New Run
          </button>
        </div>
      </div>

      {/* 6-Stage Guided Stepper */}
      <div className="bg-white border border-[#E2E8F0] rounded-md px-4 py-2.5">
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:flex lg:items-center lg:justify-between gap-2.5">
          {wizardSteps.map((ws, idx) => {
            const isCompleted = step > ws.num || (step === 6 && ws.num < 6);
            const isActive = step === ws.num;
            return (
              <React.Fragment key={ws.num}>
                <button
                  type="button"
                  disabled={ws.num === 5 || (ws.num > 3 && !detail?.bank_doc)}
                  onClick={() => {
                    if (ws.num <= 4 || (ws.num === 6 && detail && detail.transactions.length > 0)) {
                      setStep(ws.num);
                    }
                  }}
                  className={`flex items-center gap-2 text-[12px] font-medium transition-colors ${
                    isActive
                      ? 'text-[#2563EB]'
                      : isCompleted
                        ? 'text-[#0F172A]'
                        : 'text-[#94A3B8]'
                  }`}
                >
                  <span
                    className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold shrink-0 ${
                      isActive
                        ? 'bg-[#2563EB] text-white'
                        : isCompleted
                          ? 'bg-[#F0FDF4] text-[#15803D] border border-[#BBF7D0]'
                          : 'bg-[#F1F5F9] text-[#64748B]'
                    }`}
                  >
                    {isCompleted ? '✓' : ws.num}
                  </span>
                  <span className="whitespace-nowrap">{ws.label}</span>
                </button>
                {idx < wizardSteps.length - 1 && <div className="hidden lg:block flex-1 h-px bg-[#E2E8F0] min-w-[16px]" />}
              </React.Fragment>
            );
          })}
        </div>
      </div>

      {/* STEP 1: Select Client */}
      {step === 1 && (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-6 max-w-3xl space-y-5">
          <div>
            <h2 className="text-[16px] font-semibold text-[#0F172A]">Step 1: Select Client & Reconciliation Period</h2>
            <p className="text-[13px] text-[#64748B] mt-0.5">
              All uploaded statements, transactions, and approvals are strictly isolated to the selected client entity.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Client Entity</label>
              <select
                value={selectedClientId}
                onChange={(e) => setSelectedClientId(Number(e.target.value))}
                className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
              >
                <option value="">Choose a client...</option>
                {clients.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.client_code} — {c.business_name} ({c.financial_year})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[12px] font-medium text-[#0F172A] mb-1">Reconciliation Period</label>
              <input
                type="text"
                value={periodLabel}
                onChange={(e) => setPeriodLabel(e.target.value)}
                placeholder="e.g., Dec 2026"
                className="w-full h-9 px-3 text-[13px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
              />
            </div>
          </div>

          <div>
            <button
              type="button"
              onClick={() => setQuickClientOpen((v) => !v)}
              className="text-[12px] font-medium text-[#2563EB] hover:underline inline-flex items-center gap-1"
            >
              <Building2 className="w-3.5 h-3.5" />
              {quickClientOpen ? 'Hide quick client form' : '+ Create a new client entity'}
            </button>

            {quickClientOpen && (
              <form onSubmit={handleQuickClientCreate} className="mt-3 p-4 bg-[#F8FAFC] border border-[#E2E8F0] rounded space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <input
                    required
                    placeholder="Short Name"
                    value={quickClient.name}
                    onChange={(e) => setQuickClient({ ...quickClient, name: e.target.value })}
                    className="h-8 px-2.5 text-[12.5px] bg-white border border-[#CBD5E1] rounded"
                  />
                  <input
                    required
                    placeholder="Business Name"
                    value={quickClient.business_name}
                    onChange={(e) => setQuickClient({ ...quickClient, business_name: e.target.value })}
                    className="h-8 px-2.5 text-[12.5px] bg-white border border-[#CBD5E1] rounded"
                  />
                  <input
                    required
                    type="email"
                    placeholder="Contact Email"
                    value={quickClient.contact_email}
                    onChange={(e) => setQuickClient({ ...quickClient, contact_email: e.target.value })}
                    className="h-8 px-2.5 text-[12.5px] bg-white border border-[#CBD5E1] rounded"
                  />
                </div>
                <button
                  type="submit"
                  className="px-3 py-1.5 text-[12px] font-medium bg-[#0F172A] text-white rounded"
                >
                  Save & Select Client
                </button>
              </form>
            )}
          </div>

          <div className="pt-4 border-t border-[#E2E8F0] flex justify-end">
            <button
              type="button"
              disabled={!selectedClientId}
              onClick={() => setStep(2)}
              className="px-4 py-2 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-[13px] font-medium rounded inline-flex items-center gap-1.5"
            >
              Continue to Reconciliation Type
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* STEP 2: Reconciliation Type */}
      {step === 2 && (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-6 max-w-3xl space-y-5">
          <div>
            <h2 className="text-[16px] font-semibold text-[#0F172A]">Step 2: Select Reconciliation Workflow</h2>
            <p className="text-[13px] text-[#64748B] mt-0.5">
              Choose the verification methodology for this client period.
            </p>
          </div>

          <div className="space-y-3">
            <div className="p-4 border-2 border-[#2563EB] bg-[#EFF6FF]/40 rounded-md flex items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold text-[#0F172A]">
                    Bank Statement vs Cashbook Reconciliation
                  </span>
                  <span className="px-2 py-0.5 text-[10px] font-semibold uppercase rounded bg-[#2563EB] text-white">
                    Supported
                  </span>
                </div>
                <p className="text-[12.5px] text-[#475569] mt-1">
                  Deterministic multi-pass matching across bank statements (CSV/XLSX) and internal cashbooks, detecting duplicates, date drift, bank service charges, missing entries, and monetary variances.
                </p>
              </div>
              <CheckCircle2 className="w-5 h-5 text-[#2563EB] shrink-0" />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 opacity-60">
              <div className="p-3.5 border border-[#E2E8F0] bg-[#F8FAFC] rounded-md">
                <div className="flex items-center justify-between">
                  <span className="text-[13px] font-medium text-[#0F172A]">General Ledger vs Subledger</span>
                  <Lock className="w-3.5 h-3.5 text-[#64748B]" />
                </div>
                <p className="text-[11.5px] text-[#64748B] mt-1">Planned future capability (AP/AR control tie-out).</p>
              </div>
              <div className="p-3.5 border border-[#E2E8F0] bg-[#F8FAFC] rounded-md">
                <div className="flex items-center justify-between">
                  <span className="text-[13px] font-medium text-[#0F172A]">Tax Return vs Book Revenue</span>
                  <Lock className="w-3.5 h-3.5 text-[#64748B]" />
                </div>
                <p className="text-[11.5px] text-[#64748B] mt-1">Planned future capability (GST/VAT filing audit).</p>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-[#E2E8F0] flex justify-between">
            <button
              type="button"
              onClick={() => setStep(1)}
              className="px-3.5 py-2 text-[13px] font-medium text-[#475569] bg-white border border-[#E2E8F0] rounded inline-flex items-center gap-1.5"
            >
              <ArrowLeft className="w-4 h-4" />
              Back
            </button>
            <button
              type="button"
              onClick={ensureDraftRunAndGoStep3}
              className="px-4 py-2 bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-[13px] font-medium rounded inline-flex items-center gap-1.5"
            >
              Continue to File Upload
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* STEP 3: Upload Files */}
      {step === 3 && (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-[16px] font-semibold text-[#0F172A]">Step 3: Upload Bank Statement & Cashbook</h2>
              <p className="text-[13px] text-[#64748B] mt-0.5">
                Accepts <span className="font-mono">.csv</span> and <span className="font-mono">.xlsx</span> up to 15 MB. Files are validated and stored in private client-scoped storage.
              </p>
            </div>
            <button
              type="button"
              onClick={handleLoadSamplePack}
              className="px-3 py-1.5 text-[12px] font-medium text-[#2563EB] bg-[#EFF6FF] border border-[#DBEAFE] hover:bg-[#DBEAFE]/60 rounded shrink-0"
            >
              Load Kestrel Sample Files (.csv + .xlsx)
            </button>
          </div>

          {uploadError && (
            <div className="p-3 rounded bg-[#FEF2F2] border border-[#FECACA] text-[13px] text-[#B91C1C]">
              {uploadError}
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <UploadDropzone
              title="Bank Statement"
              subtitle="Exported CSV or XLSX statement from client bank"
              doc={detail?.bank_doc || null}
              progress={bankUploadPct}
              onFile={(f) => handleFileUpload('bank', f)}
              onRemove={() => handleRemoveFile('bank')}
            />
            <UploadDropzone
              title="Client Cashbook"
              subtitle="Accounting cashbook / bank ledger export (.csv or .xlsx)"
              doc={detail?.cashbook_doc || null}
              progress={cbUploadPct}
              onFile={(f) => handleFileUpload('cashbook', f)}
              onRemove={() => handleRemoveFile('cashbook')}
            />
          </div>

          <div className="pt-4 border-t border-[#E2E8F0] flex justify-between">
            <button
              type="button"
              onClick={() => setStep(2)}
              className="px-3.5 py-2 text-[13px] font-medium text-[#475569] bg-white border border-[#E2E8F0] rounded inline-flex items-center gap-1.5"
            >
              <ArrowLeft className="w-4 h-4" />
              Back
            </button>
            <button
              type="button"
              disabled={!detail?.bank_doc || !detail?.cashbook_doc}
              onClick={() => setStep(4)}
              className="px-4 py-2 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-[13px] font-medium rounded inline-flex items-center gap-1.5"
            >
              Proceed to Column Mapping
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* STEP 4: Column Mapping & Raw Preview */}
      {step === 4 && detail?.bank_doc && detail?.cashbook_doc && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-[18px] font-semibold text-[#0F172A]">Column Mapping & File Preview</h2>
              <p className="text-[13px] text-[#64748B]">
                Verify auto-detected schema mappings for {detail.run.client_name} ({detail.run.period_label}) before deterministic processing.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <MappingCard
              title={`Bank Statement: ${detail.bank_doc.original_filename} (${detail.bank_doc.row_count} rows)`}
              doc={detail.bank_doc}
              mapping={bankMapping}
              onChange={(field, col) => setBankMapping((prev) => ({ ...prev, [field]: col || null }))}
            />
            <MappingCard
              title={`Cashbook: ${detail.cashbook_doc.original_filename} (${detail.cashbook_doc.row_count} rows)`}
              doc={detail.cashbook_doc}
              mapping={cbMapping}
              onChange={(field, col) => setCbMapping((prev) => ({ ...prev, [field]: col || null }))}
            />
          </div>

          <div className="bg-white border border-[#E2E8F0] rounded-md px-4 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <span className="text-[12.5px] text-[#64748B]">
              Required fields: <strong className="text-[#0F172A]">Transaction Date</strong>, <strong className="text-[#0F172A]">Description</strong>, and either <strong className="text-[#0F172A]">Debit/Credit</strong> or <strong className="text-[#0F172A]">Signed Amount</strong>.
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setStep(3)}
                className="px-3.5 py-2 text-[13px] font-medium text-[#475569] bg-white border border-[#E2E8F0] rounded"
              >
                Back to Upload
              </button>
              <button
                type="button"
                onClick={handleConfirmAndRun}
                className="px-4 py-2 bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-[13px] font-medium rounded inline-flex items-center gap-1.5"
              >
                Confirm Mappings & Run Reconciliation
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* STEP 5: Real Backend Processing Stages */}
      {step === 5 && (
        <div className="bg-white border border-[#E2E8F0] rounded-md p-6 max-w-2xl mx-auto space-y-4">
          <div className="flex items-center gap-2.5">
            <Loader2 className={`w-5 h-5 text-[#2563EB] ${runningPipeline ? 'animate-spin' : ''}`} />
            <div>
              <h2 className="text-[16px] font-semibold text-[#0F172A]">Executing Reconciliation Pipeline</h2>
              <p className="text-[12.5px] text-[#64748B]">
                Running deterministic Python matching and controlled agent investigation tools on backend...
              </p>
            </div>
          </div>

          <div className="space-y-2 pt-2">
            {PIPELINE_STAGES.map((stageName, i) => {
              const completed = detail?.run.stages_log?.some((st) => st.stage === stageName);
              return (
                <div
                  key={stageName}
                  className="flex items-center justify-between px-3.5 py-2.5 rounded border border-[#E2E8F0] bg-[#F8FAFC] text-[13px]"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="font-mono text-[11px] text-[#64748B]">0{i + 1}</span>
                    <span className="font-medium text-[#0F172A]">{stageName}</span>
                  </div>
                  {completed ? (
                    <span className="text-[11px] font-medium text-[#15803D]">Completed</span>
                  ) : (
                    <span className="text-[11px] text-[#2563EB]">Executing...</span>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* STEP 6: Split-Pane Results & Exception Investigation Workbench */}
      {step === 6 && detail && (
        <div className="space-y-4">
          {/* 9-Metric Reconciliation Bridge Strip */}
          <div className="bg-white border border-[#E2E8F0] rounded-md p-3 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9 gap-2.5">
            {[
              { label: 'Bank Txns', val: s.total_bank_transactions ?? 0, tone: 'text-[#0F172A]' },
              { label: 'Cashbook Entries', val: s.total_cashbook_transactions ?? 0, tone: 'text-[#0F172A]' },
              { label: 'Matched', val: s.matched_transactions ?? 0, tone: 'text-[#2563EB]' },
              { label: 'Unmatched Bank', val: s.unmatched_bank_transactions ?? 0, tone: 'text-[#B45309]' },
              { label: 'Unmatched Cashbook', val: s.unmatched_cashbook_transactions ?? 0, tone: 'text-[#B45309]' },
              { label: 'Duplicates', val: s.duplicate_records ?? 0, tone: 'text-[#0F172A]' },
              { label: 'Amount Diffs', val: s.amount_discrepancies ?? 0, tone: 'text-[#0F172A]' },
              { label: 'Bank Charges', val: s.potential_bank_charges ?? 0, tone: 'text-[#0F172A]' },
              {
                label: 'Unresolved Variance',
                val: formatCurrency(s.unresolved_variance ?? '0', detail.run.currency || 'USD'),
                tone: isPositiveMoney(s.unresolved_variance ?? '0', detail.run.currency || 'USD')
                  ? 'text-[#B91C1C]'
                  : 'text-[#15803D]',
              },
            ].map((m) => (
              <div key={m.label} className="px-2 py-1 border-r last:border-r-0 border-[#F1F5F9] flex flex-col justify-between">
                <div className="text-[11px] leading-tight text-[#64748B]">{m.label}</div>
                <div className={`text-[15px] font-semibold tabular-nums mt-1 ${m.tone}`}>{m.val}</div>
              </div>
            ))}
          </div>

          {/* 2-Pane Split Workbench */}
          <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_410px] gap-4 items-start">
            {/* Left Pane */}
            <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden min-w-0">
              <div className="p-3 border-b border-[#E2E8F0] flex flex-col gap-2 bg-[#F8FAFC]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1">
                    {[
                      { id: 'exceptions', label: `Exceptions (${detail.exceptions.length})` },
                      { id: 'matched', label: `Matched (${s.matched_transactions ?? 0})` },
                      { id: 'unmatched_bank', label: 'Unmatched Bank' },
                      { id: 'unmatched_cashbook', label: 'Unmatched Cashbook' },
                      { id: 'duplicates', label: 'Duplicates' },
                      { id: 'agent_logs', label: `Agent Logs (${detail.agent_logs.length})` },
                    ].map((tab) => (
                      <button
                        key={tab.id}
                        onClick={() => setActiveTab(tab.id as WorkbenchTab)}
                        className={`px-2 py-1 text-[11.5px] font-medium rounded transition-colors whitespace-nowrap ${
                          activeTab === tab.id
                            ? 'bg-[#EFF6FF] text-[#2563EB] border border-[#BFDBFE]'
                            : 'text-[#475569] hover:text-[#0F172A] hover:bg-white border border-transparent'
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                  {activeTab !== 'agent_logs' && (
                    <div className="relative w-full sm:w-56">
                      <Search className="w-3.5 h-3.5 text-[#64748B] absolute left-2.5 top-2.5" />
                      <input
                        type="text"
                        value={tableSearch}
                        onChange={(e) => setTableSearch(e.target.value)}
                        placeholder="Filter ID or description..."
                        className="w-full h-8 pl-8 pr-2.5 text-[12px] bg-white border border-[#E2E8F0] rounded focus:outline-none focus:border-[#2563EB]"
                      />
                    </div>
                  )}
                </div>
              </div>

              {activeTab === 'exceptions' && (
                <div className="overflow-x-auto max-h-[620px] overflow-y-auto">
                  {filteredExceptions.length === 0 ? (
                    <div className="p-8 text-center text-[13px] text-[#64748B]">
                      No exceptions match the current filter.
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead className="sticky top-0 bg-[#F8FAFC] z-10">
                        <tr className="border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                          <th className="py-2 px-2.5">ID</th>
                          <th className="py-2 px-2">Type</th>
                          <th className="py-2 px-2">Description</th>
                          <th className="py-2 px-2 text-right">Diff</th>
                          <th className="py-2 px-2.5 text-right">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E2E8F0] text-[12px]">
                        {filteredExceptions.map((exc) => {
                          const selected = exc.id === selectedExcId;
                          return (
                            <tr
                              key={exc.id}
                              onClick={() => setSelectedExcId(exc.id)}
                              className={`cursor-pointer transition-colors ${
                                selected ? 'bg-[#EFF6FF]' : 'hover:bg-[#F8FAFC]'
                              }`}
                            >
                              <td className="py-2.5 px-2.5 font-mono text-[11.5px] font-semibold text-[#2563EB] whitespace-nowrap">
                                {exc.exception_code}
                              </td>
                              <td className="py-2.5 px-2 whitespace-nowrap">
                                <StatusBadge value={exc.category} />
                              </td>
                              <td className="py-2.5 px-2 text-[#0F172A] max-w-[165px] truncate">{exc.title}</td>
                              <td className="py-2.5 px-2 text-right font-medium tabular-nums whitespace-nowrap">
                                {formatCurrency(exc.difference_amount, exc.currency || detail.run.currency || 'USD')}
                              </td>
                              <td className="py-2.5 px-2.5 text-right whitespace-nowrap">
                                <StatusBadge value={exc.status} />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {activeTab !== 'exceptions' && activeTab !== 'agent_logs' && (
                <div className="overflow-x-auto max-h-[620px] overflow-y-auto">
                  {filteredTxns.length === 0 ? (
                    <div className="p-8 text-center text-[13px] text-[#64748B]">
                      No transactions in this category.
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead className="sticky top-0 bg-[#F8FAFC] z-10">
                        <tr className="border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                          <th className="py-2 px-3">Row ID</th>
                          <th className="py-2 px-2">Source</th>
                          <th className="py-2 px-2">Date</th>
                          <th className="py-2 px-2">Description</th>
                          <th className="py-2 px-2 text-right">Amount</th>
                          <th className="py-2 px-3 text-right">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E2E8F0] text-[12.5px]">
                        {filteredTxns.map((t) => (
                          <tr key={t.id} className="hover:bg-[#F8FAFC]">
                            <td className="py-2 px-3 font-mono text-[11.5px] text-[#0F172A]">{t.source_row_id}</td>
                            <td className="py-2 px-2 uppercase text-[11px] text-[#64748B]">{t.source_type}</td>
                            <td className="py-2 px-2 tabular-nums text-[#475569]">{t.txn_date}</td>
                            <td className="py-2 px-2 text-[#0F172A] max-w-[230px] truncate">{t.description}</td>
                            <td className="py-2 px-2 text-right tabular-nums font-medium">
                              {formatCurrency(t.signed_amount, t.currency || detail.run.currency || 'USD')}
                            </td>
                            <td className="py-2 px-3 text-right">
                              <StatusBadge value={t.match_status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {activeTab === 'agent_logs' && (
                <div className="divide-y divide-[#E2E8F0] max-h-[620px] overflow-y-auto">
                  {detail.agent_logs.map((log) => (
                    <div key={log.id} className="p-3.5 text-[12px] space-y-1">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <Bot className="w-3.5 h-3.5 text-[#2563EB]" />
                          <span className="font-mono font-semibold text-[#0F172A]">{log.tool_name}</span>
                          <span className="text-[#64748B]">({log.stage})</span>
                        </div>
                        <span className="font-mono text-[11px] text-[#64748B] tabular-nums">{log.duration_ms} ms</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {Object.entries(log.output_summary).map(([k, v]) => {
                          const label = k.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
                          const formatted =
                            typeof v === 'object' && v !== null
                              ? Array.isArray(v)
                                ? v.join(', ')
                                : Object.entries(v as Record<string, unknown>)
                                    .filter(([, val]) => Boolean(val))
                                    .map(([sk, sv]) => `${sk}: ${sv}`)
                                    .join(', ') || 'Configured'
                              : String(v);
                          return (
                            <span
                              key={k}
                              className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] bg-[#F8FAFC] border border-[#E2E8F0] rounded text-[#334155]"
                            >
                              <span className="text-[#64748B]">{label}:</span>
                              <span className="font-medium text-[#0F172A] tabular-nums">{formatted}</span>
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Right Pane: 410px Evidence Inspector */}
            <div className="xl:sticky xl:top-[72px] xl:h-[680px]">
              <EvidenceInspector
                exception={selectedException}
                onDecision={handleDecision}
                onConfirmTreatment={handleConfirmTreatment}
                onRevokeApproval={handleRevokeApproval}
                onApplyCorrection={handleApplyCorrection}
                onVerifyCorrection={handleVerifyCorrection}
                onReinvestigate={handleReinvestigate}
                submitting={submittingDecision}
                investigating={reinvestigating}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

// --- Subcomponents for Upload & Mapping ---

const UploadDropzone: React.FC<{
  title: string;
  subtitle: string;
  doc: UploadedDocument | null;
  progress: number | null;
  onFile: (f: File) => void;
  onRemove: () => void;
}> = ({ title, subtitle, doc, progress, onFile, onRemove }) => {
  const [dragging, setDragging] = useState(false);

  return (
    <div className="border border-[#E2E8F0] rounded-md p-4 bg-[#F8FAFC]/50 space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[14px] font-semibold text-[#0F172A]">{title}</div>
          <div className="text-[12px] text-[#64748B]">{subtitle}</div>
        </div>
        {doc && (
          <button
            type="button"
            onClick={onRemove}
            className="p-1.5 text-[#64748B] hover:text-[#B91C1C] hover:bg-[#FEF2F2] rounded"
            title="Remove file"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        )}
      </div>

      {doc ? (
        <div className="bg-white border border-[#BBF7D0] rounded p-3 space-y-2">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="w-4 h-4 text-[#15803D]" />
            <span className="text-[13px] font-medium text-[#0F172A] truncate">{doc.original_filename}</span>
          </div>
          <div className="text-[11.5px] text-[#64748B] tabular-nums">
            {doc.row_count} rows · {(doc.file_size_bytes / 1024).toFixed(1)} KB · SHA256: <span className="font-mono">{doc.file_hash.slice(0, 12)}</span>
          </div>
          <div className="flex flex-wrap gap-1">
            {doc.detected_columns.map((col) => (
              <span key={col} className="px-1.5 py-0.5 text-[10.5px] font-mono bg-[#F1F5F9] border border-[#E2E8F0] rounded text-[#334155]">
                {col}
              </span>
            ))}
          </div>
        </div>
      ) : (
        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) onFile(f);
          }}
          className={`block border-2 border-dashed rounded-md p-6 text-center cursor-pointer transition-colors ${
            dragging ? 'border-[#2563EB] bg-[#EFF6FF]' : 'border-[#CBD5E1] bg-white hover:border-[#2563EB]'
          }`}
        >
          <UploadCloud className="w-6 h-6 text-[#64748B] mx-auto mb-2" />
          <div className="text-[13px] font-medium text-[#0F172A]">Drag & drop CSV or XLSX here</div>
          <div className="text-[11.5px] text-[#64748B] mt-0.5">or click to browse local filesystem</div>
          <input
            type="file"
            accept=".csv,.xlsx"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) onFile(f);
            }}
          />
        </label>
      )}

      {progress !== null && (
        <div className="space-y-1">
          <div className="flex justify-between text-[11px] text-[#64748B] tabular-nums">
            <span>Uploading file...</span>
            <span>{progress}%</span>
          </div>
          <div className="h-1.5 bg-[#E2E8F0] rounded overflow-hidden">
            <div className="h-full bg-[#2563EB] transition-all duration-150" style={{ width: `${progress}%` }} />
          </div>
        </div>
      )}
    </div>
  );
};

const MappingCard: React.FC<{
  title: string;
  doc: UploadedDocument;
  mapping: Record<string, string | null>;
  onChange: (targetField: string, sourceCol: string) => void;
}> = ({ title, doc, mapping, onChange }) => {
  const confidence = doc.suggested_mapping?.confidence || {};

  return (
    <div className="bg-white border border-[#E2E8F0] rounded-md overflow-hidden flex flex-col">
      <div className="px-4 py-3 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between gap-2">
        <span className="text-[13px] font-semibold text-[#0F172A] truncate">{title}</span>
        <StatusBadge value="Auto-Detected" />
      </div>

      <div className="divide-y divide-[#E2E8F0]">
        {TARGET_FIELDS.map((tf) => {
          const currentVal = mapping[tf.key] || '';
          const isDetected = Boolean(confidence[tf.key]);
          return (
            <div key={tf.key} className="px-4 py-2 flex items-center justify-between gap-3 text-[12.5px]">
              <span className="font-medium text-[#0F172A] min-w-[140px]">{tf.label}</span>
              <select
                value={currentVal}
                onChange={(e) => onChange(tf.key, e.target.value)}
                className="flex-1 min-w-[170px] h-8 px-2.5 text-[12.5px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
              >
                <option value="">— Not Mapped —</option>
                {doc.detected_columns.map((col) => (
                  <option key={col} value={col}>
                    {col}
                  </option>
                ))}
              </select>
              <span className="w-24 text-right shrink-0">
                {currentVal ? (
                  <span
                    className={`inline-block px-2 py-0.5 text-[10.5px] font-medium rounded border ${
                      isDetected
                        ? 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]'
                        : 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]'
                    }`}
                  >
                    {isDetected ? 'Auto-Detected' : 'Manual'}
                  </span>
                ) : (
                  <span className="text-[11px] text-[#94A3B8]">Optional</span>
                )}
              </span>
            </div>
          );
        })}
      </div>

      <div className="border-t border-[#E2E8F0] bg-[#F8FAFC] p-3">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B] mb-2">
          Raw Data Preview (First {Math.min(4, doc.preview_rows.length)} Rows)
        </div>
        <div className="overflow-x-auto border border-[#E2E8F0] rounded bg-white">
          <table className="w-full text-left border-collapse text-[11.5px]">
            <thead>
              <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[#64748B]">
                {doc.detected_columns.map((c) => (
                  <th key={c} className="py-1.5 px-2.5 font-semibold whitespace-nowrap">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F1F5F9]">
              {doc.preview_rows.slice(0, 4).map((row, idx) => (
                <tr key={idx}>
                  {doc.detected_columns.map((c) => (
                    <td key={c} className="py-1.5 px-2.5 text-[#334155] whitespace-nowrap font-mono text-[11px]">
                      {row[c] || '—'}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
