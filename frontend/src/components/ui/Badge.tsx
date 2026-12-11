import React from 'react';

const STATUS_STYLES: Record<string, string> = {
  Completed: 'bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]',
  Approved: 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  Applied: 'bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]',
  Verified: 'bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]',
  Resolved: 'bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]',
  matched: 'bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]',
  'Auto-Detected': 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  'Pending Approval': 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  'Pending Correction': 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  'Pending Verification': 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  'Pending Accountant Input': 'bg-[#FFF7ED] text-[#C2410C] border-[#FED7AA]',
  Confirmed: 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  'No GL Posting': 'bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]',
  Open: 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  'Awaiting Approval': 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  'Correction Suggested': 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  'Needs Investigation': 'bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]',
  date_drift: 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  Flagged: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  Rejected: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  Critical: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  High: 'bg-[#FFF7ED] text-[#C2410C] border-[#FED7AA]',
  Medium: 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  Low: 'bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]',
  amount_mismatch: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  duplicate: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  bank_charge: 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  missing_cashbook: 'bg-[#F1F5F9] text-[#334155] border-[#CBD5E1]',
  missing_bank: 'bg-[#F1F5F9] text-[#334155] border-[#CBD5E1]',
  unmatched: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
  Processing: 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  'Mapping Ready': 'bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]',
  Draft: 'bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]',
};

const LABELS: Record<string, string> = {
  amount_mismatch: 'Amount Mismatch',
  duplicate: 'Duplicate',
  bank_charge: 'Bank Charge',
  missing_cashbook: 'Missing Cashbook',
  missing_bank: 'Missing Bank',
  date_drift: 'Date Drift',
  ambiguous_description: 'Ambiguous Entry',
  matched: 'Matched',
  unmatched: 'Unmatched',
};

export const StatusBadge: React.FC<{ value: string; className?: string }> = ({ value, className = '' }) => {
  const style = STATUS_STYLES[value] || 'bg-[#F1F5F9] text-[#475569] border-[#E2E8F0]';
  const label = LABELS[value] || value;
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 text-[11px] font-medium rounded border whitespace-nowrap ${style} ${className}`}
    >
      {label}
    </span>
  );
};
