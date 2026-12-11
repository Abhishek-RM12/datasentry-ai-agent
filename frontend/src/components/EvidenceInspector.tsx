import React, { useEffect, useState } from 'react';
import { Check, X, CheckCircle, Bot, ShieldAlert, FileText, RefreshCw } from 'lucide-react';
import { AccountHead, DiscrepancyException } from '../types';
import { api, getStoredUser } from '../services/api';
import { StatusBadge } from './ui/Badge';
import { formatCurrency, formatDecimalPlain, isPositiveMoney } from '../utils/money';

export interface TreatmentConfirmPayload {
  treatment_mode: 'journal_entry' | 'no_gl_posting';
  description: string;
  assumptions_acknowledged: boolean;
  lines: Array<{
    account_head_id: number;
    debit_amount: string;
    credit_amount: string;
    description: string;
  }>;
}

interface EvidenceInspectorProps {
  exception: DiscrepancyException | null;
  onDecision: (exceptionId: number, decision: 'approved' | 'rejected' | 'manual_resolved', comment: string) => Promise<void>;
  onConfirmTreatment?: (exceptionId: number, payload: TreatmentConfirmPayload) => Promise<void>;
  onRevokeApproval?: (exceptionId: number, comment: string) => Promise<void>;
  onApplyCorrection?: (exceptionId: number, comment: string) => Promise<void>;
  onVerifyCorrection?: (exceptionId: number, comment: string) => Promise<void>;
  onReinvestigate?: (exceptionId: number) => Promise<void>;
  submitting?: boolean;
  investigating?: boolean;
}

export const EvidenceInspector: React.FC<EvidenceInspectorProps> = ({
  exception,
  onDecision,
  onConfirmTreatment,
  onRevokeApproval,
  onApplyCorrection,
  onVerifyCorrection,
  onReinvestigate,
  submitting = false,
  investigating = false,
}) => {
  const [comment, setComment] = useState('');
  const [accounts, setAccounts] = useState<AccountHead[]>([]);
  const [tMode, setTMode] = useState<'journal_entry' | 'no_gl_posting'>('journal_entry');
  const [debitAccountId, setDebitAccountId] = useState<string>('');
  const [creditAccountId, setCreditAccountId] = useState<string>('');
  const [treatmentDesc, setTreatmentDesc] = useState('');
  const [ackAssumptions, setAckAssumptions] = useState(false);

  const storedUser = getStoredUser();
  const perms = storedUser?.permissions || [];
  const canInvestigate = perms.includes('investigate_exception');
  const canApprove = perms.includes('approve_correction');
  const canConfirm = perms.includes('confirm_treatment');
  const canRevoke = perms.includes('revoke_approval');
  const canApply = perms.includes('apply_correction');
  const canVerify = perms.includes('verify_correction');

  useEffect(() => {
    setComment('');
    setAckAssumptions(false);
    setDebitAccountId('');
    setCreditAccountId('');
    if (exception) {
      setTreatmentDesc(exception.recommended_action || exception.title);
      const excCcy = exception.currency || exception.proposed_treatment?.currency || 'USD';
      setTMode(isPositiveMoney(exception.difference_amount, excCcy) ? 'journal_entry' : 'no_gl_posting');
    }
  }, [exception?.id]);

  useEffect(() => {
    if (canConfirm && accounts.length === 0) {
      api
        .get('/accounts')
        .then((res) => setAccounts(res.data || []))
        .catch(() => {});
    }
  }, [canConfirm]);

  if (!exception) {
    return (
      <div className="bg-white border border-[#E2E8F0] rounded-md p-6 h-full flex flex-col items-center justify-center text-center">
        <FileText className="w-8 h-8 text-[#94A3B8] mb-2" />
        <div className="text-[14px] font-medium text-[#0F172A]">Select an exception to inspect</div>
        <p className="text-[12px] text-[#64748B] mt-1 max-w-xs">
          Click any discrepancy row to review verified source records, deterministic variance math, and AI evidence hypotheses.
        </p>
      </div>
    );
  }

  const isOpen = exception.status === 'Open';
  const excCurrency = exception.currency || exception.proposed_treatment?.currency || 'USD';
  const treatmentStatus = exception.accounting_treatment_status || 'Pending Accountant Input';
  const isTreatmentPending = treatmentStatus === 'Pending Accountant Input';
  const sourceLabel =
    exception.explanation_source === 'deterministic_demo'
      ? 'Deterministic Demo Mode (No LLM Key Configured)'
      : exception.explanation_source === 'deterministic_fallback'
        ? 'Deterministic Fallback (LLM Request Failed)'
        : `LLM Investigation (${exception.explanation_source})`;

  const handleAction = async (decision: 'approved' | 'rejected' | 'manual_resolved') => {
    await onDecision(exception.id, decision, comment);
    setComment('');
  };

  return (
    <div className="bg-white border border-[#E2E8F0] rounded-md flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 border-b border-[#E2E8F0] flex items-center justify-between gap-2 bg-[#F8FAFC]">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-mono text-[13px] font-semibold text-[#0F172A]">{exception.exception_code}</span>
          <StatusBadge value={exception.status} />
        </div>
        <div className="flex items-center gap-1.5">
          <StatusBadge value={exception.severity} />
          <StatusBadge value={exception.category} />
        </div>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        <div>
          <h3 className="text-[14px] font-semibold text-[#0F172A] leading-snug">{exception.title}</h3>
        </div>

        {/* Section 1: Verified Deterministic Facts */}
        <div className="border border-[#E2E8F0] rounded-md overflow-hidden">
          <div className="px-3 py-2 bg-[#F8FAFC] border-b border-[#E2E8F0] flex items-center justify-between">
            <span className="text-[12px] font-semibold text-[#0F172A] flex items-center gap-1.5">
              <ShieldAlert className="w-3.5 h-3.5 text-[#2563EB]" />
              1. Verified Deterministic Facts
            </span>
            <span className="text-[12px] font-mono font-semibold text-[#B91C1C] tabular-nums">
              Diff: {formatCurrency(exception.difference_amount, excCurrency)}
            </span>
          </div>

          <div className="grid grid-cols-2 divide-x divide-[#E2E8F0] bg-white">
            <div className="p-3">
              <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-[#64748B] mb-1">
                <span>Bank Statement</span>
                <span className="font-mono">{exception.bank_txn?.source_row_id || 'MISSING'}</span>
              </div>
              {exception.bank_txn ? (
                <>
                  <div className="text-[15px] font-semibold text-[#0F172A] tabular-nums">
                    {formatCurrency(exception.bank_txn.signed_amount, excCurrency, true)}
                  </div>
                  <div className="text-[12px] text-[#334155] mt-1 leading-snug break-words">
                    {exception.bank_txn.description}
                  </div>
                  <div className="text-[11px] font-mono text-[#64748B] mt-1.5">
                    {exception.bank_txn.txn_date} · {exception.bank_txn.reference || 'No ref'}
                  </div>
                </>
              ) : (
                <div className="text-[12px] text-[#64748B] italic mt-2">Not recorded on bank statement</div>
              )}
            </div>

            <div className="p-3">
              <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-[#64748B] mb-1">
                <span>Cashbook Ledger</span>
                <span className="font-mono">{exception.cashbook_txn?.source_row_id || 'MISSING'}</span>
              </div>
              {exception.cashbook_txn ? (
                <>
                  <div className="text-[15px] font-semibold text-[#0F172A] tabular-nums">
                    {formatCurrency(exception.cashbook_txn.signed_amount, excCurrency, true)}
                  </div>
                  <div className="text-[12px] text-[#334155] mt-1 leading-snug break-words">
                    {exception.cashbook_txn.description}
                  </div>
                  <div className="text-[11px] font-mono text-[#64748B] mt-1.5">
                    {exception.cashbook_txn.txn_date} · {exception.cashbook_txn.reference || 'No ref'}
                  </div>
                </>
              ) : (
                <div className="text-[12px] text-[#64748B] italic mt-2">Not recorded in client cashbook</div>
              )}
            </div>
          </div>

          <div className="px-3 py-2 bg-[#F8FAFC] border-t border-[#E2E8F0] grid grid-cols-3 gap-2 text-[11px] tabular-nums">
            <div>
              <span className="text-[#64748B] block">Expected (Ledger)</span>
              <span className="font-semibold text-[#0F172A]">
                {formatCurrency(exception.expected_amount, excCurrency)}
              </span>
            </div>
            <div>
              <span className="text-[#64748B] block">Actual (Bank)</span>
              <span className="font-semibold text-[#0F172A]">
                {formatCurrency(exception.actual_amount, excCurrency)}
              </span>
            </div>
            <div>
              <span className="text-[#64748B] block">Variance</span>
              <span className="font-semibold text-[#B91C1C]">
                {formatCurrency(exception.difference_amount, excCurrency)}
              </span>
            </div>
          </div>
        </div>

        {/* Section 2: Agent Investigation Hypothesis */}
        <div className="border border-[#DBEAFE] bg-[#F8FAFC] rounded-md p-3.5 space-y-2.5">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-[12px] font-semibold text-[#0F172A] flex items-center gap-1.5">
                <Bot className="w-3.5 h-3.5 text-[#2563EB]" />
                2. Investigation Hypothesis
              </div>
              <div
                className={`text-[10.5px] mt-0.5 font-medium ${
                  exception.explanation_source === 'deterministic_fallback'
                    ? 'text-[#B45309]'
                    : exception.explanation_source.startsWith('llm_')
                      ? 'text-[#15803D]'
                      : 'text-[#64748B]'
                }`}
              >
                {sourceLabel}
              </div>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {onReinvestigate && canInvestigate && (
                <button
                  type="button"
                  disabled={investigating || submitting}
                  onClick={() => onReinvestigate(exception.id)}
                  title="Run agent investigation on this discrepancy"
                  className="px-2 py-0.5 text-[11px] font-medium rounded border bg-white text-[#475569] hover:text-[#2563EB] hover:border-[#2563EB] border-[#CBD5E1] inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <RefreshCw className={`w-3 h-3 ${investigating ? 'animate-spin' : ''}`} />
                  <span>{investigating ? 'Running...' : 'Re-investigate'}</span>
                </button>
              )}
              <span className="px-2 py-0.5 text-[11px] font-medium rounded border bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE] tabular-nums">
                {exception.confidence_label} ({exception.confidence_score}%)
              </span>
            </div>
          </div>

          <div>
            <div className="text-[11px] font-semibold text-[#475569] uppercase tracking-wider">Possible Explanation</div>
            <p className="text-[12.5px] text-[#0F172A] leading-relaxed mt-0.5">{exception.possible_explanation}</p>
          </div>

          <div>
            <div className="text-[11px] font-semibold text-[#475569] uppercase tracking-wider">Evidence Cited</div>
            <ul className="mt-1 space-y-1">
              {exception.evidence.map((ev, i) => (
                <li key={i} className="text-[12px] text-[#334155] flex items-start gap-1.5">
                  <CheckCircle className="w-3.5 h-3.5 text-[#2563EB] shrink-0 mt-0.5" />
                  <span>{ev}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="pt-2 border-t border-[#E2E8F0]">
            <div className="text-[11px] font-semibold text-[#475569] uppercase tracking-wider">Recommended Action</div>
            <p className="text-[12.5px] font-medium text-[#1D4ED8] mt-0.5">{exception.recommended_action}</p>
          </div>
        </div>

        {/* Accounting Treatment Confirmation Panel (Never auto-invented) */}
        <div className="border border-[#E2E8F0] rounded-md p-3 space-y-2 text-[12px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#0F172A]">
              Accounting Treatment Safeguard
            </span>
            <StatusBadge value={treatmentStatus} />
          </div>
          {exception.proposed_treatment?.verified_direction && (
            <div className="text-[11.5px] text-[#475569]">
              Verified Direction:{' '}
              <span className="font-mono font-medium text-[#0F172A]">
                {exception.proposed_treatment.verified_direction}
              </span>
            </div>
          )}
          {exception.proposed_treatment?.assumptions && exception.proposed_treatment.assumptions.length > 0 && (
            <ul className="text-[11px] text-[#64748B] list-disc pl-4 space-y-0.5">
              {exception.proposed_treatment.assumptions.map((a, idx) => (
                <li key={idx}>{a}</li>
              ))}
            </ul>
          )}

          {isOpen && isTreatmentPending && canConfirm && onConfirmTreatment && (
            <div className="pt-2 border-t border-[#F1F5F9] space-y-2">
              <div className="flex items-center gap-2 text-[11.5px]">
                <select
                  value={tMode}
                  onChange={(e) => setTMode(e.target.value as 'journal_entry' | 'no_gl_posting')}
                  className="h-7 px-2 border border-[#CBD5E1] rounded bg-white text-[11.5px]"
                >
                  {isPositiveMoney(exception.difference_amount, excCurrency) && (
                    <option value="journal_entry">Balanced GL Journal Entry</option>
                  )}
                  <option value="no_gl_posting">Timing / Reconciling (No GL Posting)</option>
                </select>
                {tMode === 'journal_entry' && (
                  <span className="font-mono text-[11px] text-[#0F172A] tabular-nums">
                    Amount: {formatCurrency(exception.difference_amount, excCurrency)}
                  </span>
                )}
              </div>

              {tMode === 'journal_entry' && (
                <div className="grid grid-cols-1 gap-1.5">
                  <select
                    value={debitAccountId}
                    onChange={(e) => setDebitAccountId(e.target.value)}
                    className="h-7 px-2 border border-[#CBD5E1] rounded bg-white text-[11.5px]"
                  >
                    <option value="">Select DEBIT Account Head...</option>
                    {accounts
                      .filter((a) => a.is_active)
                      .map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name} ({a.account_type})
                        </option>
                      ))}
                  </select>
                  <select
                    value={creditAccountId}
                    onChange={(e) => setCreditAccountId(e.target.value)}
                    className="h-7 px-2 border border-[#CBD5E1] rounded bg-white text-[11.5px]"
                  >
                    <option value="">Select CREDIT Account Head...</option>
                    {accounts
                      .filter((a) => a.is_active)
                      .map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} — {a.name} ({a.account_type})
                        </option>
                      ))}
                  </select>
                </div>
              )}

              <input
                type="text"
                value={treatmentDesc}
                onChange={(e) => setTreatmentDesc(e.target.value)}
                placeholder="Confirmed accounting narration..."
                className="w-full h-7 px-2 text-[11.5px] border border-[#CBD5E1] rounded"
              />

              {tMode === 'journal_entry' && (
                <label className="flex items-start gap-1.5 text-[11px] text-[#334155]">
                  <input
                    type="checkbox"
                    checked={ackAssumptions}
                    onChange={(e) => setAckAssumptions(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>I confirm account heads, debit/credit direction, and assumptions above.</span>
                </label>
              )}

              <button
                type="button"
                disabled={
                  submitting ||
                  treatmentDesc.trim().length < 3 ||
                  (tMode === 'journal_entry' && (!debitAccountId || !creditAccountId || !ackAssumptions))
                }
                onClick={async () => {
                  const amt = formatDecimalPlain(exception.difference_amount, excCurrency);
                  const zero = formatDecimalPlain('0', excCurrency);
                  await onConfirmTreatment(exception.id, {
                    treatment_mode: tMode,
                    description: treatmentDesc.trim(),
                    assumptions_acknowledged: tMode === 'journal_entry' ? ackAssumptions : true,
                    lines:
                      tMode === 'journal_entry'
                        ? [
                            {
                              account_head_id: Number(debitAccountId),
                              debit_amount: amt,
                              credit_amount: zero,
                              description: `Debit per ${exception.exception_code}`,
                            },
                            {
                              account_head_id: Number(creditAccountId),
                              debit_amount: zero,
                              credit_amount: amt,
                              description: `Credit per ${exception.exception_code}`,
                            },
                          ]
                        : [],
                  });
                }}
                className="w-full h-7 bg-[#0F172A] hover:bg-[#1E293B] disabled:opacity-50 text-white text-[11.5px] font-medium rounded"
              >
                Confirm Accounting Treatment
              </button>
            </div>
          )}
        </div>

        {/* Section 3: Posted Ledger Adjustment & Balanced Journal Entry */}
        {(exception.adjustment || exception.journal_entry) && (
          <div className="border border-[#BBF7D0] bg-[#F0FDF4]/60 rounded-md p-3 space-y-2 text-[12px]">
            {exception.adjustment && (
              <>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-[#15803D]">
                    Posted Adjustment ({exception.adjustment.adjustment_code})
                  </span>
                  <span className="font-mono font-semibold text-[#0F172A] tabular-nums">
                    {formatCurrency(exception.adjustment.adjustment_amount, excCurrency)}
                  </span>
                </div>
                <div className="text-[#334155]">
                  {exception.adjustment.account_head} ({exception.adjustment.direction})
                </div>
                <div className="text-[11px] text-[#64748B]">
                  Approved by {exception.adjustment.approved_by} · Applied by {exception.adjustment.applied_by}
                  {exception.adjustment.verified_by ? ` · Verified by ${exception.adjustment.verified_by}` : ''}
                </div>
              </>
            )}
            {exception.journal_entry && (
              <div className="pt-2 border-t border-[#BBF7D0] space-y-1">
                <div className="flex items-center justify-between text-[11px] font-semibold text-[#0F172A]">
                  <span className="font-mono">{exception.journal_entry.entry_code} ({exception.journal_entry.accounting_date})</span>
                  <span>
                    Dr {formatCurrency(exception.journal_entry.total_debits, exception.journal_entry.currency)} = Cr{' '}
                    {formatCurrency(exception.journal_entry.total_credits, exception.journal_entry.currency)}
                  </span>
                </div>
                <div className="space-y-0.5 text-[11px] font-mono text-[#334155]">
                  {exception.journal_entry.lines.map((ln) => (
                    <div key={ln.id} className="flex items-center justify-between">
                      <span className="truncate max-w-[230px]">{ln.account_code} {ln.account_name}</span>
                      <span className="tabular-nums">
                        {isPositiveMoney(ln.debit_amount, exception.journal_entry?.currency || excCurrency)
                          ? `Dr ${formatCurrency(ln.debit_amount, exception.journal_entry?.currency || excCurrency)}`
                          : `Cr ${formatCurrency(ln.credit_amount, exception.journal_entry?.currency || excCurrency)}`}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Section 4: Decision History */}
        {exception.decisions.length > 0 && (
          <div className="border border-[#E2E8F0] rounded-md p-3 space-y-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">Approval History</div>
            {exception.decisions.map((d) => (
              <div key={d.id} className="text-[12px] border-t border-[#F1F5F9] pt-2 first:border-t-0 first:pt-0">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#0F172A]">{d.decided_by}</span>
                  <StatusBadge value={d.after_status} />
                </div>
                {d.comment && <p className="text-[#475569] mt-0.5">“{d.comment}”</p>}
                <div className="text-[11px] text-[#94A3B8] mt-0.5">{d.created_at.slice(0, 19).replace('T', ' ')}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Bottom Sticky Action Bar */}
      <div className="p-3.5 border-t border-[#E2E8F0] bg-[#F8FAFC] space-y-2.5">
        <input
          type="text"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Add audit comment or adjustment note..."
          disabled={submitting}
          className="w-full h-8 px-2.5 text-[12.5px] bg-white border border-[#CBD5E1] rounded focus:outline-none focus:border-[#2563EB]"
        />
        <div className="flex flex-wrap items-center gap-2">
          {exception.status === 'Approved' ? (
            <>
              {onApplyCorrection && canApply ? (
                <button
                  type="button"
                  disabled={submitting}
                  onClick={async () => {
                    await onApplyCorrection(exception.id, comment);
                    setComment('');
                  }}
                  className="flex-1 h-8 px-3 bg-[#15803D] hover:bg-[#166534] disabled:opacity-50 text-white text-[12px] font-medium rounded inline-flex items-center justify-center gap-1.5 transition-colors"
                >
                  <Check className="w-3.5 h-3.5" />
                  Apply Approved Correction
                </button>
              ) : (
                <div className="text-[11.5px] text-[#64748B]">
                  Requires <span className="font-medium text-[#0F172A]">Correction Applier</span> role to apply.
                </div>
              )}
              {onRevokeApproval && canRevoke && (
                <button
                  type="button"
                  disabled={submitting || comment.trim().length < 3}
                  title="Enter a reason in the comment box (min 3 chars) to revoke approval"
                  onClick={async () => {
                    await onRevokeApproval(exception.id, comment);
                    setComment('');
                  }}
                  className="h-8 px-2.5 bg-white hover:bg-[#FEF2F2] text-[#B91C1C] border border-[#E2E8F0] hover:border-[#FECACA] disabled:opacity-50 text-[12px] font-medium rounded inline-flex items-center justify-center gap-1 transition-colors"
                >
                  <X className="w-3.5 h-3.5" />
                  Revoke Approval
                </button>
              )}
            </>
          ) : (exception.status === 'Applied' || exception.status === 'Pending Verification') && onVerifyCorrection ? (
            canVerify ? (
              <button
                type="button"
                disabled={submitting}
                onClick={async () => {
                  await onVerifyCorrection(exception.id, comment);
                  setComment('');
                }}
                className="flex-1 h-8 px-3 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-[12px] font-medium rounded inline-flex items-center justify-center gap-1.5 transition-colors"
              >
                <CheckCircle className="w-3.5 h-3.5" />
                Verify Applied Correction
              </button>
            ) : (
              <div className="text-[11.5px] text-[#64748B]">
                Requires <span className="font-medium text-[#0F172A]">Verifier</span> role to verify.
              </div>
            )
          ) : isOpen && canApprove ? (
            <>
              <button
                type="button"
                disabled={submitting || isTreatmentPending}
                title={isTreatmentPending ? 'Confirm accounting treatment above before approving' : undefined}
                onClick={() => handleAction('approved')}
                className="flex-1 h-8 px-3 bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-[12px] font-medium rounded inline-flex items-center justify-center gap-1.5 transition-colors"
              >
                <Check className="w-3.5 h-3.5" />
                Approve Correction
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => handleAction('rejected')}
                className="h-8 px-3 bg-white hover:bg-[#FEF2F2] text-[#B91C1C] border border-[#E2E8F0] hover:border-[#FECACA] disabled:opacity-50 text-[12px] font-medium rounded inline-flex items-center justify-center gap-1 transition-colors"
              >
                <X className="w-3.5 h-3.5" />
                Reject
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => handleAction('manual_resolved')}
                className="h-8 px-2.5 text-[#475569] hover:text-[#0F172A] hover:bg-[#E2E8F0]/50 disabled:opacity-50 text-[12px] font-medium rounded transition-colors"
              >
                Mark Resolved
              </button>
            </>
          ) : isOpen ? (
            <div className="text-[11.5px] text-[#64748B]">
              Signed in as <span className="font-medium text-[#0F172A]">{storedUser?.role || 'Viewer'}</span> · Approval requires <span className="font-medium text-[#0F172A]">Approver</span> role.
            </div>
          ) : (
            <div className="text-[11.5px] text-[#64748B]">
              Terminal state (<span className="font-medium text-[#0F172A]">{exception.status}</span>) — locked against modification.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
