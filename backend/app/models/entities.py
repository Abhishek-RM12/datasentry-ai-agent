from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Firm(Base):
    __tablename__ = "firms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("id", "firm_id", name="uq_users_id_firm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(60), default="Associate / Preparer", nullable=False)
    firm_name: Mapped[str] = mapped_column(String(180), default="Apex & Co. Chartered Accountants", nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    firm: Mapped["Firm"] = relationship()


class FirmSettings(Base):
    __tablename__ = "firm_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    firm_id: Mapped[int] = mapped_column(
        ForeignKey("firms.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    firm_name: Mapped[str] = mapped_column(String(180), default="Apex & Co. Chartered Accountants", nullable=False)
    default_currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    date_drift_window_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    materiality_threshold: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("50.00"), nullable=False)
    require_partner_approval_above: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("1000.00"), nullable=False)
    enforce_segregation_of_duties: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    prevent_self_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    prevent_same_user_apply_verify: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("firm_id", "client_code", name="uq_clients_firm_code"),
        UniqueConstraint("id", "firm_id", name="uq_clients_id_firm"),
        Index("ix_clients_firm_created", "firm_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    financial_year: Mapped[str] = mapped_column(String(32), default="FY 2025-26", nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Active", nullable=False)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    documents: Mapped[list["UploadedDocument"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        primaryjoin="and_(Client.id==UploadedDocument.client_id, Client.firm_id==UploadedDocument.firm_id)",
        foreign_keys="[UploadedDocument.client_id, UploadedDocument.firm_id]",
    )
    runs: Mapped[list["ReconciliationRun"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
        primaryjoin="and_(Client.id==ReconciliationRun.client_id, Client.firm_id==ReconciliationRun.firm_id)",
        foreign_keys="[ReconciliationRun.client_id, ReconciliationRun.firm_id]",
    )


class UploadedDocument(Base):
    __tablename__ = "uploaded_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["client_id", "firm_id"],
            ["clients.id", "clients.firm_id"],
            ondelete="CASCADE",
            name="fk_uploaded_docs_client_firm",
        ),
        UniqueConstraint("id", "firm_id", name="uq_uploaded_docs_id_firm"),
        UniqueConstraint("id", "client_id", "firm_id", name="uq_uploaded_docs_id_client_firm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # bank | cashbook
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detected_columns_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    suggested_mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    preview_rows_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    client: Mapped["Client"] = relationship(
        back_populates="documents",
        primaryjoin="and_(UploadedDocument.client_id==Client.id, UploadedDocument.firm_id==Client.firm_id)",
        foreign_keys="[UploadedDocument.client_id, UploadedDocument.firm_id]",
    )


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        UniqueConstraint("firm_id", "run_code", name="uq_runs_firm_code"),
        UniqueConstraint("id", "firm_id", name="uq_runs_id_firm"),
        UniqueConstraint("id", "client_id", "firm_id", name="uq_runs_id_client_firm"),
        ForeignKeyConstraint(
            ["client_id", "firm_id"],
            ["clients.id", "clients.firm_id"],
            ondelete="CASCADE",
            name="fk_runs_client_firm",
        ),
        ForeignKeyConstraint(
            ["bank_doc_id", "client_id", "firm_id"],
            ["uploaded_documents.id", "uploaded_documents.client_id", "uploaded_documents.firm_id"],
            name="fk_runs_bank_doc_client_firm",
        ),
        ForeignKeyConstraint(
            ["cashbook_doc_id", "client_id", "firm_id"],
            ["uploaded_documents.id", "uploaded_documents.client_id", "uploaded_documents.firm_id"],
            name="fk_runs_cb_doc_client_firm",
        ),
        ForeignKeyConstraint(
            ["created_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_runs_creator_user_firm",
        ),
        Index("ix_runs_firm_created", "firm_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    run_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    reconciliation_type: Mapped[str] = mapped_column(String(64), default="bank_vs_cashbook", nullable=False)
    period_label: Mapped[str] = mapped_column(String(80), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="Draft", nullable=False)
    # Draft | Mapping Ready | Processing | Pending Correction | Pending Verification | Flagged | Completed | Failed
    processing_stage: Mapped[str] = mapped_column(String(80), default="Created", nullable=False)
    stages_log_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    bank_doc_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cashbook_doc_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    column_mappings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_demo_data: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    client: Mapped["Client"] = relationship(
        back_populates="runs",
        primaryjoin="and_(ReconciliationRun.client_id==Client.id, ReconciliationRun.firm_id==Client.firm_id)",
        foreign_keys="[ReconciliationRun.client_id, ReconciliationRun.firm_id]",
    )
    bank_doc: Mapped[Optional["UploadedDocument"]] = relationship(
        primaryjoin="and_(ReconciliationRun.bank_doc_id==UploadedDocument.id, ReconciliationRun.client_id==UploadedDocument.client_id, ReconciliationRun.firm_id==UploadedDocument.firm_id)",
        foreign_keys="[ReconciliationRun.bank_doc_id, ReconciliationRun.client_id, ReconciliationRun.firm_id]",
        overlaps="client,runs",
    )
    cashbook_doc: Mapped[Optional["UploadedDocument"]] = relationship(
        primaryjoin="and_(ReconciliationRun.cashbook_doc_id==UploadedDocument.id, ReconciliationRun.client_id==UploadedDocument.client_id, ReconciliationRun.firm_id==UploadedDocument.firm_id)",
        foreign_keys="[ReconciliationRun.cashbook_doc_id, ReconciliationRun.client_id, ReconciliationRun.firm_id]",
        overlaps="bank_doc,client,runs",
    )
    transactions: Mapped[list["TransactionRecord"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        primaryjoin="and_(ReconciliationRun.id==TransactionRecord.run_id, ReconciliationRun.client_id==TransactionRecord.client_id, ReconciliationRun.firm_id==TransactionRecord.firm_id)",
        foreign_keys="[TransactionRecord.run_id, TransactionRecord.client_id, TransactionRecord.firm_id]",
    )
    exceptions: Mapped[list["DiscrepancyException"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        primaryjoin="and_(ReconciliationRun.id==DiscrepancyException.run_id, ReconciliationRun.client_id==DiscrepancyException.client_id, ReconciliationRun.firm_id==DiscrepancyException.firm_id)",
        foreign_keys="[DiscrepancyException.run_id, DiscrepancyException.client_id, DiscrepancyException.firm_id]",
    )
    agent_logs: Mapped[list["AgentExecutionLog"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        primaryjoin="and_(ReconciliationRun.id==AgentExecutionLog.run_id, ReconciliationRun.client_id==AgentExecutionLog.client_id, ReconciliationRun.firm_id==AgentExecutionLog.firm_id)",
        foreign_keys="[AgentExecutionLog.run_id, AgentExecutionLog.client_id, AgentExecutionLog.firm_id]",
    )


class TransactionRecord(Base):
    __tablename__ = "transaction_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "client_id", "firm_id"],
            ["reconciliation_runs.id", "reconciliation_runs.client_id", "reconciliation_runs.firm_id"],
            ondelete="CASCADE",
            name="fk_txns_run_client_firm",
        ),
        UniqueConstraint("id", "run_id", "firm_id", name="uq_txns_id_run_firm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)  # bank | cashbook
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    source_row_id: Mapped[str] = mapped_column(String(40), nullable=False)  # BNK-0001 / CB-0001
    txn_date: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # YYYY-MM-DD
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    debit: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    credit: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    signed_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)  # credit - debit
    balance: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    match_status: Mapped[str] = mapped_column(String(40), default="unmatched", nullable=False, index=True)
    # matched | date_drift | amount_mismatch | duplicate | bank_charge | unmatched
    raw_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    run: Mapped["ReconciliationRun"] = relationship(
        back_populates="transactions",
        primaryjoin="and_(TransactionRecord.run_id==ReconciliationRun.id, TransactionRecord.client_id==ReconciliationRun.client_id, TransactionRecord.firm_id==ReconciliationRun.firm_id)",
        foreign_keys="[TransactionRecord.run_id, TransactionRecord.client_id, TransactionRecord.firm_id]",
    )


class MatchPair(Base):
    __tablename__ = "match_pairs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "client_id", "firm_id"],
            ["reconciliation_runs.id", "reconciliation_runs.client_id", "reconciliation_runs.firm_id"],
            ondelete="CASCADE",
            name="fk_pairs_run_client_firm",
        ),
        ForeignKeyConstraint(
            ["bank_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            ondelete="CASCADE",
            name="fk_pairs_bank_txn_run_firm",
        ),
        ForeignKeyConstraint(
            ["cashbook_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            ondelete="CASCADE",
            name="fk_pairs_cb_txn_run_firm",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    bank_txn_id: Mapped[int] = mapped_column(Integer, nullable=False)
    cashbook_txn_id: Mapped[int] = mapped_column(Integer, nullable=False)
    match_type: Mapped[str] = mapped_column(String(40), nullable=False)  # exact | date_drift | amount_mismatch
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    amount_diff: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    date_diff_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class DiscrepancyException(Base):
    __tablename__ = "discrepancy_exceptions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "client_id", "firm_id"],
            ["reconciliation_runs.id", "reconciliation_runs.client_id", "reconciliation_runs.firm_id"],
            ondelete="CASCADE",
            name="fk_exceptions_run_client_firm",
        ),
        ForeignKeyConstraint(
            ["bank_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            name="fk_exceptions_bank_txn_run_firm",
        ),
        ForeignKeyConstraint(
            ["cashbook_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            name="fk_exceptions_cb_txn_run_firm",
        ),
        UniqueConstraint("id", "run_id", "client_id", "firm_id", name="uq_exceptions_id_run_client_firm"),
        Index("ix_exceptions_firm_status", "firm_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    exception_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # EXP-001
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    # amount_mismatch | duplicate | bank_charge | missing_cashbook | missing_bank | date_drift | ambiguous_description
    severity: Mapped[str] = mapped_column(String(24), nullable=False)  # Critical | High | Medium | Low
    status: Mapped[str] = mapped_column(String(40), default="Open", nullable=False, index=True)
    # Open | Approved | Applied | Pending Verification | Verified | Resolved | Rejected
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    bank_txn_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cashbook_txn_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    actual_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    difference_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    possible_explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    confidence_label: Mapped[str] = mapped_column(String(24), default="Medium", nullable=False)
    confidence_score: Mapped[int] = mapped_column(Integer, default=75, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    correction_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    accounting_treatment_status: Mapped[str] = mapped_column(
        String(40), default="Pending Accountant Input", nullable=False, index=True
    )
    # Pending Accountant Input | Confirmed | No GL Posting
    proposed_treatment_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    explanation_source: Mapped[str] = mapped_column(String(64), default="deterministic_demo", nullable=False)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    run: Mapped["ReconciliationRun"] = relationship(
        back_populates="exceptions",
        primaryjoin="and_(DiscrepancyException.run_id==ReconciliationRun.id, DiscrepancyException.client_id==ReconciliationRun.client_id, DiscrepancyException.firm_id==ReconciliationRun.firm_id)",
        foreign_keys="[DiscrepancyException.run_id, DiscrepancyException.client_id, DiscrepancyException.firm_id]",
    )
    bank_txn: Mapped[Optional["TransactionRecord"]] = relationship(
        primaryjoin="and_(DiscrepancyException.bank_txn_id==TransactionRecord.id, DiscrepancyException.run_id==TransactionRecord.run_id, DiscrepancyException.firm_id==TransactionRecord.firm_id)",
        foreign_keys="[DiscrepancyException.bank_txn_id, DiscrepancyException.run_id, DiscrepancyException.firm_id]",
        overlaps="exceptions,run",
    )
    cashbook_txn: Mapped[Optional["TransactionRecord"]] = relationship(
        primaryjoin="and_(DiscrepancyException.cashbook_txn_id==TransactionRecord.id, DiscrepancyException.run_id==TransactionRecord.run_id, DiscrepancyException.firm_id==TransactionRecord.firm_id)",
        foreign_keys="[DiscrepancyException.cashbook_txn_id, DiscrepancyException.run_id, DiscrepancyException.firm_id]",
        overlaps="bank_txn,exceptions,run",
    )
    decisions: Mapped[list["ApprovalDecision"]] = relationship(
        back_populates="exception",
        cascade="all, delete-orphan",
        primaryjoin="and_(DiscrepancyException.id==ApprovalDecision.exception_id, DiscrepancyException.run_id==ApprovalDecision.run_id, DiscrepancyException.client_id==ApprovalDecision.client_id, DiscrepancyException.firm_id==ApprovalDecision.firm_id)",
        foreign_keys="[ApprovalDecision.exception_id, ApprovalDecision.run_id, ApprovalDecision.client_id, ApprovalDecision.firm_id]",
    )
    adjustment: Mapped[Optional["LedgerAdjustment"]] = relationship(
        back_populates="exception",
        uselist=False,
        cascade="all, delete-orphan",
        primaryjoin="and_(DiscrepancyException.id==LedgerAdjustment.exception_id, DiscrepancyException.run_id==LedgerAdjustment.run_id, DiscrepancyException.client_id==LedgerAdjustment.client_id, DiscrepancyException.firm_id==LedgerAdjustment.firm_id)",
        foreign_keys="[LedgerAdjustment.exception_id, LedgerAdjustment.run_id, LedgerAdjustment.client_id, LedgerAdjustment.firm_id]",
    )
    journal_entry: Mapped[Optional["JournalEntry"]] = relationship(
        back_populates="exception",
        uselist=False,
        cascade="all, delete-orphan",
        primaryjoin="and_(DiscrepancyException.id==JournalEntry.exception_id, DiscrepancyException.run_id==JournalEntry.run_id, DiscrepancyException.client_id==JournalEntry.client_id, DiscrepancyException.firm_id==JournalEntry.firm_id)",
        foreign_keys="[JournalEntry.exception_id, JournalEntry.run_id, JournalEntry.client_id, JournalEntry.firm_id]",
    )


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["exception_id", "run_id", "client_id", "firm_id"],
            [
                "discrepancy_exceptions.id",
                "discrepancy_exceptions.run_id",
                "discrepancy_exceptions.client_id",
                "discrepancy_exceptions.firm_id",
            ],
            ondelete="CASCADE",
            name="fk_decisions_exc_run_client_firm",
        ),
        ForeignKeyConstraint(
            ["decided_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_decisions_user_firm",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    exception_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String(40), nullable=False)  # approved | rejected | manual_resolved | revoked
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    decided_by: Mapped[str] = mapped_column(String(120), nullable=False)
    decided_by_role: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    before_status: Mapped[str] = mapped_column(String(40), nullable=False)
    after_status: Mapped[str] = mapped_column(String(40), nullable=False)
    adjustment_applied_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    exception: Mapped["DiscrepancyException"] = relationship(
        back_populates="decisions",
        primaryjoin="and_(ApprovalDecision.exception_id==DiscrepancyException.id, ApprovalDecision.run_id==DiscrepancyException.run_id, ApprovalDecision.client_id==DiscrepancyException.client_id, ApprovalDecision.firm_id==DiscrepancyException.firm_id)",
        foreign_keys="[ApprovalDecision.exception_id, ApprovalDecision.run_id, ApprovalDecision.client_id, ApprovalDecision.firm_id]",
    )


class LedgerAdjustment(Base):
    """Immutable accounting adjustment posted ONLY after explicit accountant confirmation & approval."""

    __tablename__ = "ledger_adjustments"
    __table_args__ = (
        UniqueConstraint("firm_id", "adjustment_code", name="uq_adjustments_firm_code"),
        UniqueConstraint("id", "firm_id", name="uq_adjustments_id_firm"),
        ForeignKeyConstraint(
            ["exception_id", "run_id", "client_id", "firm_id"],
            [
                "discrepancy_exceptions.id",
                "discrepancy_exceptions.run_id",
                "discrepancy_exceptions.client_id",
                "discrepancy_exceptions.firm_id",
            ],
            ondelete="CASCADE",
            name="fk_adjustments_exc_run_client_firm",
        ),
        ForeignKeyConstraint(
            ["approved_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_adjustments_approver_user_firm",
        ),
        ForeignKeyConstraint(
            ["applied_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_adjustments_applier_user_firm",
        ),
        ForeignKeyConstraint(
            ["verified_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_adjustments_verifier_user_firm",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    adjustment_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    exception_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    account_head: Mapped[str] = mapped_column(String(160), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)  # balanced_journal | timing_note | debit | credit | reversal
    adjustment_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    original_bank_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    original_cashbook_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    approved_by: Mapped[str] = mapped_column(String(120), nullable=False)
    applied_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    applied_by: Mapped[str] = mapped_column(String(120), nullable=False)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    verified_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    verified_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    exception: Mapped["DiscrepancyException"] = relationship(
        back_populates="adjustment",
        primaryjoin="and_(LedgerAdjustment.exception_id==DiscrepancyException.id, LedgerAdjustment.run_id==DiscrepancyException.run_id, LedgerAdjustment.client_id==DiscrepancyException.client_id, LedgerAdjustment.firm_id==DiscrepancyException.firm_id)",
        foreign_keys="[LedgerAdjustment.exception_id, LedgerAdjustment.run_id, LedgerAdjustment.client_id, LedgerAdjustment.firm_id]",
    )


class AccountHead(Base):
    """Firm-scoped Chart of Accounts head selectable by authorized accountants."""

    __tablename__ = "account_heads"
    __table_args__ = (
        UniqueConstraint("firm_id", "code", name="uq_account_heads_firm_code"),
        UniqueConstraint("id", "firm_id", name="uq_account_heads_id_firm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    normal_balance: Mapped[str] = mapped_column(String(16), nullable=False)
    is_bank_cash: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class JournalEntry(Base):
    """Balanced double-entry accounting adjustment header traceable to exception and source txns."""

    __tablename__ = "journal_entries"
    __table_args__ = (
        UniqueConstraint("firm_id", "entry_code", name="uq_journal_entries_firm_code"),
        UniqueConstraint("id", "firm_id", name="uq_journal_entries_id_firm"),
        ForeignKeyConstraint(
            ["exception_id", "run_id", "client_id", "firm_id"],
            [
                "discrepancy_exceptions.id",
                "discrepancy_exceptions.run_id",
                "discrepancy_exceptions.client_id",
                "discrepancy_exceptions.firm_id",
            ],
            ondelete="CASCADE",
            name="fk_je_exc_run_client_firm",
        ),
        ForeignKeyConstraint(
            ["adjustment_id", "firm_id"],
            ["ledger_adjustments.id", "ledger_adjustments.firm_id"],
            ondelete="CASCADE",
            name="fk_je_adjustment_firm",
        ),
        ForeignKeyConstraint(
            ["bank_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            name="fk_je_bank_txn_run_firm",
        ),
        ForeignKeyConstraint(
            ["cashbook_txn_id", "run_id", "firm_id"],
            ["transaction_records.id", "transaction_records.run_id", "transaction_records.firm_id"],
            name="fk_je_cb_txn_run_firm",
        ),
        ForeignKeyConstraint(
            ["created_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_je_creator_user_firm",
        ),
        ForeignKeyConstraint(
            ["approved_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_je_approver_user_firm",
        ),
        ForeignKeyConstraint(
            ["applied_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_je_applier_user_firm",
        ),
        ForeignKeyConstraint(
            ["verified_by_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_je_verifier_user_firm",
        ),
        CheckConstraint("total_debits = total_credits", name="ck_je_balanced_totals"),
        CheckConstraint("total_debits > 0", name="ck_je_positive_total"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    exception_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    adjustment_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    entry_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    accounting_date: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    treatment_type: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="Posted", nullable=False)  # Posted | Verified
    total_debits: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    total_credits: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    bank_txn_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cashbook_txn_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_expected_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    source_actual_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    source_difference_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    approval_decision_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    applied_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    verified_by_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    approved_by: Mapped[str] = mapped_column(String(120), nullable=False)
    applied_by: Mapped[str] = mapped_column(String(120), nullable=False)
    verified_by: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    audit_ref: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    exception: Mapped["DiscrepancyException"] = relationship(
        back_populates="journal_entry",
        primaryjoin="and_(JournalEntry.exception_id==DiscrepancyException.id, JournalEntry.run_id==DiscrepancyException.run_id, JournalEntry.client_id==DiscrepancyException.client_id, JournalEntry.firm_id==DiscrepancyException.firm_id)",
        foreign_keys="[JournalEntry.exception_id, JournalEntry.run_id, JournalEntry.client_id, JournalEntry.firm_id]",
    )
    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry",
        cascade="all, delete-orphan",
        primaryjoin="and_(JournalEntry.id==JournalLine.journal_entry_id, JournalEntry.firm_id==JournalLine.firm_id)",
        foreign_keys="[JournalLine.journal_entry_id, JournalLine.firm_id]",
    )


class JournalLine(Base):
    """Single-sided debit or credit journal line scoped strictly to the firm's Chart of Accounts."""

    __tablename__ = "journal_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["journal_entry_id", "firm_id"],
            ["journal_entries.id", "journal_entries.firm_id"],
            ondelete="CASCADE",
            name="fk_jl_entry_firm",
        ),
        ForeignKeyConstraint(
            ["account_head_id", "firm_id"],
            ["account_heads.id", "account_heads.firm_id"],
            ondelete="RESTRICT",
            name="fk_jl_account_firm",
        ),
        CheckConstraint("debit_amount >= 0", name="ck_jl_nonneg_debit"),
        CheckConstraint("credit_amount >= 0", name="ck_jl_nonneg_credit"),
        CheckConstraint(
            "(debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0)",
            name="ck_jl_single_sided_positive",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    journal_entry_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    account_head_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    account_code: Mapped[str] = mapped_column(String(40), nullable=False)
    account_name: Mapped[str] = mapped_column(String(160), nullable=False)
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0.00"), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)

    entry: Mapped["JournalEntry"] = relationship(
        back_populates="lines",
        primaryjoin="and_(JournalLine.journal_entry_id==JournalEntry.id, JournalLine.firm_id==JournalEntry.firm_id)",
        foreign_keys="[JournalLine.journal_entry_id, JournalLine.firm_id]",
    )


class AgentExecutionLog(Base):
    __tablename__ = "agent_execution_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "client_id", "firm_id"],
            ["reconciliation_runs.id", "reconciliation_runs.client_id", "reconciliation_runs.firm_id"],
            ondelete="CASCADE",
            name="fk_agent_logs_run_client_firm",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    stage: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # success | warning | error
    input_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    output_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    run: Mapped["ReconciliationRun"] = relationship(
        back_populates="agent_logs",
        primaryjoin="and_(AgentExecutionLog.run_id==ReconciliationRun.id, AgentExecutionLog.client_id==ReconciliationRun.client_id, AgentExecutionLog.firm_id==ReconciliationRun.firm_id)",
        foreign_keys="[AgentExecutionLog.run_id, AgentExecutionLog.client_id, AgentExecutionLog.firm_id]",
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["client_id", "firm_id"],
            ["clients.id", "clients.firm_id"],
            name="fk_audit_client_firm",
        ),
        ForeignKeyConstraint(
            ["run_id", "firm_id"],
            ["reconciliation_runs.id", "reconciliation_runs.firm_id"],
            name="fk_audit_run_firm",
        ),
        ForeignKeyConstraint(
            ["actor_user_id", "firm_id"],
            ["users.id", "users.firm_id"],
            name="fk_audit_user_firm",
        ),
        Index("ix_audit_firm_created", "firm_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    firm_id: Mapped[int] = mapped_column(ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    actor_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    actor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_email: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), nullable=False)
    before_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    after_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    details: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
