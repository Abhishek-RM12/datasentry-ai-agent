from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, EmailStr, Field, field_validator

from app.reconciliation.currency import validate_currency_code


# --- Auth ---
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=4)


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    firm_name: str = Field(default="Apex & Co. Chartered Accountants", max_length=180)
    role: str = Field(default="Staff Accountant", max_length=60)
    password: str = Field(min_length=6)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class UserOut(BaseModel):
    id: int
    firm_id: int
    email: str
    full_name: str
    role: str
    firm_name: str
    is_active: bool = True
    is_demo: bool
    permissions: list[str] = Field(default_factory=list)


class FirmUserCreateRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    role: Literal[
        "Associate / Preparer",
        "Approver",
        "Correction Applier",
        "Verifier",
        "Firm Administrator",
    ]
    password: str = Field(min_length=6)


class FirmUserRoleUpdateRequest(BaseModel):
    role: Literal[
        "Associate / Preparer",
        "Approver",
        "Correction Applier",
        "Verifier",
        "Firm Administrator",
    ]


class FirmUserStatusUpdateRequest(BaseModel):
    is_active: bool


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    auth_mode: str
    user: UserOut


# --- Clients ---
class ClientCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    business_name: str = Field(min_length=2, max_length=200)
    contact_name: str = Field(default="", max_length=120)
    contact_email: EmailStr
    contact_phone: str = Field(default="", max_length=40)
    financial_year: str = Field(default="FY 2025-26", max_length=32)
    currency: str = Field(default="USD", max_length=10)

    @field_validator("currency")
    @classmethod
    def _validate_client_currency(cls, v: str) -> str:
        return validate_currency_code(v)


class ClientUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    business_name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    contact_name: Optional[str] = Field(default=None, max_length=120)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=40)
    financial_year: Optional[str] = Field(default=None, max_length=32)
    currency: Optional[str] = Field(default=None, max_length=10)
    status: Optional[str] = Field(default=None, max_length=32)

    @field_validator("currency")
    @classmethod
    def _validate_opt_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return validate_currency_code(v)


class ClientOut(BaseModel):
    id: int
    client_code: str
    name: str
    business_name: str
    contact_name: str
    contact_email: str
    contact_phone: str
    financial_year: str
    currency: str
    status: str
    is_demo_data: bool
    created_at: datetime
    run_count: int = 0
    open_exceptions: int = 0


# --- Reconciliation & Mappings ---
class ReconciliationCreate(BaseModel):
    client_id: int
    reconciliation_type: str = "bank_vs_cashbook"
    period_label: str = Field(min_length=2, max_length=80)
    currency: Optional[str] = Field(default=None, max_length=10)

    @field_validator("currency")
    @classmethod
    def _validate_run_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        return validate_currency_code(v)


class FileColumnMapping(BaseModel):
    transaction_date: str
    description: str
    debit: Optional[str] = None
    credit: Optional[str] = None
    amount: Optional[str] = None
    reference: Optional[str] = None
    balance: Optional[str] = None
    currency: Optional[str] = None


class MappingUpdateRequest(BaseModel):
    bank_mapping: FileColumnMapping
    cashbook_mapping: FileColumnMapping


class JournalLineInput(BaseModel):
    account_head_id: int
    debit_amount: Union[Decimal, str, float, int] = Decimal("0.00")
    credit_amount: Union[Decimal, str, float, int] = Decimal("0.00")
    description: str = Field(default="", max_length=240)


class AccountingTreatmentConfirmRequest(BaseModel):
    treatment_mode: Literal["journal_entry", "no_gl_posting"]
    accounting_date: Optional[str] = Field(default=None, max_length=16)
    description: str = Field(min_length=3, max_length=300)
    assumptions_acknowledged: bool = False
    lines: list[JournalLineInput] = Field(default_factory=list)


class AccountHeadCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=2, max_length=160)
    account_type: Literal["Asset", "Liability", "Equity", "Revenue", "Expense", "Suspense"]
    normal_balance: Literal["debit", "credit"]
    is_bank_cash: bool = False


class ExceptionDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected", "manual_resolved"]
    comment: str = Field(default="", max_length=1000)
    accounting_treatment: Optional[AccountingTreatmentConfirmRequest] = None


class ExceptionRevokeRequest(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class SettingsUpdateRequest(BaseModel):
    firm_name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    default_currency: Optional[str] = Field(default=None, max_length=10)
    date_drift_window_days: Optional[int] = Field(default=None, ge=0, le=30)
    materiality_threshold: Optional[Union[Decimal, str, float, int]] = None
    require_partner_approval_above: Optional[Union[Decimal, str, float, int]] = None
    enforce_segregation_of_duties: Optional[bool] = None
    prevent_self_approval: Optional[bool] = None
    prevent_same_user_apply_verify: Optional[bool] = None

    @field_validator("default_currency")
    @classmethod
    def _validate_default_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return validate_currency_code(v)

    @field_validator("materiality_threshold", "require_partner_approval_above")
    @classmethod
    def _validate_threshold(cls, v: Any) -> Optional[Decimal]:
        if v is None:
            return None
        from app.reconciliation.currency import to_money_decimal
        dec = to_money_decimal(v, "USD", allow_blank=False)
        if dec < Decimal("0"):
            raise ValueError("Monetary threshold cannot be negative.")
        return dec


# --- Controlled Agent Tool Schemas ---
class AgentToolInput(BaseModel):
    run_id: int
    client_id: int
    params: dict[str, Any] = Field(default_factory=dict)


class AgentToolOutput(BaseModel):
    tool_name: str
    status: Literal["success", "warning", "error"]
    summary: dict[str, Any]
    duration_ms: int
