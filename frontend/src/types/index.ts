export interface User {
  id: number;
  firm_id?: number;
  email: string;
  full_name: string;
  role: string;
  firm_name: string;
  is_active?: boolean;
  is_demo: boolean;
  permissions?: string[];
}

export interface Client {
  id: number;
  client_code: string;
  name: string;
  business_name: string;
  contact_name: string;
  contact_email: string;
  contact_phone: string;
  financial_year: string;
  currency: string;
  status: string;
  is_demo_data: boolean;
  created_at: string;
  run_count: number;
  open_exceptions: number;
}

export interface UploadedDocument {
  id: number;
  source_type: 'bank' | 'cashbook';
  original_filename: string;
  file_ext: string;
  file_size_bytes: number;
  file_hash: string;
  row_count: number;
  detected_columns: string[];
  suggested_mapping: {
    mapping: Record<string, string | null>;
    confidence: Record<string, string>;
  };
  preview_rows: Record<string, string>[];
  uploaded_at: string;
}

export interface TransactionRecord {
  id: number;
  run_id?: number;
  run_code?: string;
  client_id?: number;
  client_name?: string;
  source_type: 'bank' | 'cashbook';
  row_number: number;
  source_row_id: string;
  txn_date: string;
  description: string;
  reference: string;
  currency?: string;
  debit: string;
  credit: string;
  signed_amount: string;
  balance: string | null;
  match_status: string;
}

export interface ApprovalDecision {
  id: number;
  decision: string;
  comment: string;
  decided_by: string;
  before_status: string;
  after_status: string;
  created_at: string;
}

export interface DiscrepancyException {
  id: number;
  run_id: number;
  client_id: number;
  client_name?: string;
  run_code?: string;
  currency?: string;
  exception_code: string;
  category: string;
  severity: 'Critical' | 'High' | 'Medium' | 'Low';
  status: string;
  title: string;
  expected_amount: string;
  actual_amount: string;
  difference_amount: string;
  possible_explanation: string;
  evidence: string[];
  confidence_label: string;
  confidence_score: number;
  recommended_action: string;
  accounting_treatment_status?: string;
  proposed_treatment?: {
    discrepancy_category?: string;
    verified_direction?: string;
    verified_amount?: string;
    currency?: string;
    suggested_treatment_summary?: string;
    assumptions?: string[];
    requires_accountant_confirmation?: boolean;
    confirmed_spec?: Record<string, unknown> | null;
  };
  explanation_source: string;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
  bank_txn: TransactionRecord | null;
  cashbook_txn: TransactionRecord | null;
  decisions: ApprovalDecision[];
  adjustment?: {
    adjustment_code: string;
    account_head: string;
    direction: string;
    adjustment_amount: string;
    original_bank_amount: string;
    original_cashbook_amount: string;
    approved_by: string;
    applied_by: string;
    applied_at: string;
    verified_by: string | null;
    verified_at: string | null;
    notes: string;
  } | null;
  journal_entry?: {
    id: number;
    entry_code: string;
    currency: string;
    accounting_date: string;
    description: string;
    treatment_type: string;
    status: string;
    total_debits: string;
    total_credits: string;
    approved_by: string;
    applied_by: string;
    verified_by: string | null;
    lines: Array<{
      id: number;
      line_number: number;
      account_head_id: number;
      account_code: string;
      account_name: string;
      debit_amount: string;
      credit_amount: string;
      description: string;
    }>;
  } | null;
}

export interface AccountHead {
  id: number;
  firm_id: number;
  code: string;
  name: string;
  account_type: string;
  normal_balance: string;
  is_bank_cash: boolean;
  is_active: boolean;
  is_demo_default: boolean;
}

export interface AgentExecutionLog {
  id: number;
  tool_name: string;
  stage: string;
  status: string;
  input_summary: Record<string, unknown>;
  output_summary: Record<string, unknown>;
  duration_ms: number;
  created_at: string;
}

export interface ReconciliationSummary {
  total_bank_transactions: number;
  total_cashbook_transactions: number;
  matched_transactions: number;
  exact_matches: number;
  date_drift_matches: number;
  unmatched_bank_transactions: number;
  unmatched_cashbook_transactions: number;
  duplicate_records: number;
  amount_discrepancies: number;
  potential_bank_charges: number;
  unresolved_exceptions: number;
  unresolved_variance: string;
  bank_total_debits: string;
  bank_total_credits: string;
  bank_net_movement: string;
  cashbook_total_debits: string;
  cashbook_total_credits: string;
  cashbook_net_movement: string;
  net_difference: string;
  match_rate_pct: number;
  currency?: string;
}

export interface ReconciliationRun {
  id: number;
  run_code: string;
  client_id: number;
  client_name: string;
  client_code: string;
  financial_year?: string;
  currency?: string;
  reconciliation_type: string;
  period_label: string;
  status: string;
  processing_stage: string;
  stages_log?: Array<{ stage: string; detail: string; status: string; timestamp: string }>;
  column_mappings?: {
    bank_mapping: Record<string, string | null>;
    cashbook_mapping: Record<string, string | null>;
  };
  summary: Partial<ReconciliationSummary>;
  is_demo_data: boolean;
  created_by: string;
  created_at: string;
  completed_at: string | null;
}

export interface ReconciliationDetail {
  run: ReconciliationRun;
  bank_doc: UploadedDocument | null;
  cashbook_doc: UploadedDocument | null;
  transactions: TransactionRecord[];
  match_pairs: Array<{
    id: number;
    bank_txn_id: number;
    cashbook_txn_id: number;
    match_type: string;
    confidence: number;
    amount_diff: string;
    date_diff_days: number;
    notes: string;
  }>;
  exceptions: DiscrepancyException[];
  agent_logs: AgentExecutionLog[];
}

export interface DashboardOverview {
  kpis: {
    total_clients: number;
    reconciliations_completed: number;
    total_runs: number;
    transactions_processed: number;
    unresolved_discrepancies: number;
    pending_approvals: number;
    average_match_rate: number;
  };
  status_overview: Record<string, number>;
  monthly_activity: Array<{ period: string; reconciled: number; exceptions: number }>;
  recent_runs: Array<{
    id: number;
    run_code: string;
    client_id: number;
    client_name: string;
    currency?: string;
    period_label: string;
    status: string;
    match_rate_pct: number;
    unresolved_exceptions: number;
    is_demo_data: boolean;
    created_at: string;
  }>;
  recent_exceptions: Array<{
    id: number;
    run_id: number;
    client_id: number;
    client_name: string;
    currency?: string;
    exception_code: string;
    category: string;
    severity: 'Critical' | 'High' | 'Medium' | 'Low';
    status: string;
    title: string;
    difference_amount: string;
  }>;
  has_demo_data: boolean;
  llm_mode: string;
}

export interface AuditEvent {
  id: number;
  firm_id?: number;
  client_id: number | null;
  client_name: string;
  run_id: number | null;
  actor_user_id?: number | null;
  actor_name: string;
  actor_email: string;
  actor_role?: string;
  action: string;
  entity_type: string;
  entity_id: string;
  before_json: Record<string, unknown>;
  after_json: Record<string, unknown>;
  details: string;
  created_at: string;
}

export interface LLMDiagnostics {
  configured_provider: string;
  configured_model: string;
  api_key_configured: boolean;
  status: 'not_configured' | 'not_tested' | 'connected' | 'failed' | 'unknown';
  provider_contacted: boolean;
  valid_response_received: boolean;
  last_latency_ms: number | null;
  last_success_at: string | null;
  last_tested_at: string | null;
  last_error_category: string | null;
  safe_error_message: string | null;
}

export interface FirmSettings {
  firm_id?: number;
  firm_name: string;
  default_currency: string;
  date_drift_window_days: number;
  materiality_threshold: string;
  require_partner_approval_above: string;
  enforce_segregation_of_duties?: boolean;
  prevent_self_approval?: boolean;
  prevent_same_user_apply_verify?: boolean;
  llm_provider: string;
  llm_model?: string;
  llm_configured: boolean;
  llm_diagnostics?: LLMDiagnostics;
  auth_mode: string;
  database_backend: string;
}
