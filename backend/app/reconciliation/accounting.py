from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import AccountHead, DiscrepancyException, TransactionRecord
from app.reconciliation.currency import format_money, to_money_decimal, validate_currency_code

TREATMENT_PENDING_INPUT = "Pending Accountant Input"
TREATMENT_CONFIRMED = "Confirmed"
TREATMENT_NO_GL = "No GL Posting"

DEFAULT_COA_TEMPLATE: tuple[dict[str, Any], ...] = (
    {
        "code": "1010",
        "name": "Operating Bank Account",
        "account_type": "Asset",
        "normal_balance": "debit",
        "is_bank_cash": True,
    },
    {
        "code": "1020",
        "name": "Cashbook Clearing / Cash Control",
        "account_type": "Asset",
        "normal_balance": "debit",
        "is_bank_cash": True,
    },
    {
        "code": "1200",
        "name": "Accounts Receivable / Customer Receipts Clearing",
        "account_type": "Asset",
        "normal_balance": "debit",
        "is_bank_cash": False,
    },
    {
        "code": "2000",
        "name": "Accounts Payable / Vendor Settlement Clearing",
        "account_type": "Liability",
        "normal_balance": "credit",
        "is_bank_cash": False,
    },
    {
        "code": "2990",
        "name": "Reconciliation Suspense (Temporary Review)",
        "account_type": "Suspense",
        "normal_balance": "debit",
        "is_bank_cash": False,
    },
    {
        "code": "4000",
        "name": "Unallocated Customer / Miscellaneous Income",
        "account_type": "Revenue",
        "normal_balance": "credit",
        "is_bank_cash": False,
    },
    {
        "code": "6410",
        "name": "Bank Service Charges & Wire Fees",
        "account_type": "Expense",
        "normal_balance": "debit",
        "is_bank_cash": False,
    },
    {
        "code": "6415",
        "name": "Settlement & Wire Fee Variance",
        "account_type": "Expense",
        "normal_balance": "debit",
        "is_bank_cash": False,
    },
)


def _dec_money(val: Any, currency: str = "USD") -> Decimal:
    return to_money_decimal(val, currency, allow_blank=True)


def ensure_firm_default_accounts(db: Session, firm_id: int) -> list[AccountHead]:
    """Ensure a starter Chart of Accounts reference catalog exists for the given firm."""
    existing = db.query(AccountHead).filter(AccountHead.firm_id == firm_id).order_by(AccountHead.code.asc()).all()
    if existing:
        return existing

    created: list[AccountHead] = []
    for item in DEFAULT_COA_TEMPLATE:
        head = AccountHead(
            firm_id=firm_id,
            code=item["code"],
            name=item["name"],
            account_type=item["account_type"],
            normal_balance=item["normal_balance"],
            is_bank_cash=item["is_bank_cash"],
            is_active=True,
            is_demo_default=True,
        )
        db.add(head)
        created.append(head)
    db.flush()
    return created


def infer_verified_direction(
    category: str,
    bank_txn: TransactionRecord | None,
    cashbook_txn: TransactionRecord | None,
    currency: str = "USD",
) -> str:
    """Derive strictly factual cash-movement direction from persisted TransactionRecord rows."""
    if category in {"date_drift", "missing_bank"}:
        if cashbook_txn:
            amt = _dec_money(cashbook_txn.signed_amount, currency)
            return "cashbook_outflow_unpresented" if amt < 0 else "cashbook_inflow_in_transit"
        return "timing_difference"

    if category == "bank_charge":
        if bank_txn:
            amt = _dec_money(bank_txn.signed_amount, currency)
            return "bank_outflow" if amt < 0 else "bank_inflow_reversal"
        return "indeterminate"

    if category == "missing_cashbook" and bank_txn:
        amt = _dec_money(bank_txn.signed_amount, currency)
        if amt > 0:
            return "unrecorded_bank_inflow"
        if amt < 0:
            return "unrecorded_bank_outflow"
        return "indeterminate"

    if category == "duplicate":
        if cashbook_txn and not bank_txn:
            amt = _dec_money(cashbook_txn.signed_amount, currency)
            return "duplicate_cashbook_outflow" if amt < 0 else "duplicate_cashbook_inflow"
        if bank_txn and not cashbook_txn:
            amt = _dec_money(bank_txn.signed_amount, currency)
            return "duplicate_bank_outflow" if amt < 0 else "duplicate_bank_inflow"
        return "indeterminate"

    if category == "amount_mismatch" and bank_txn and cashbook_txn:
        b_amt = _dec_money(bank_txn.signed_amount, currency)
        c_amt = _dec_money(cashbook_txn.signed_amount, currency)
        if b_amt > c_amt:
            return "bank_higher_than_cashbook"
        if b_amt < c_amt:
            return "bank_lower_than_cashbook"
        return "equal_signed_amount"

    return "indeterminate"


def build_discrepancy_accounting_proposal(
    *,
    category: str,
    bank_txn: TransactionRecord | None,
    cashbook_txn: TransactionRecord | None,
    difference_amount: Decimal,
    currency: str,
) -> dict[str, Any]:
    """
    Build a non-authoritative structured accounting proposal explaining verified direction
    and assumptions. Does NOT invent or post GL entries; always marks Pending Accountant Input.
    """
    norm_ccy = validate_currency_code(currency, default="USD")
    direction = infer_verified_direction(category, bank_txn, cashbook_txn, norm_ccy)
    amt_str = format_money(difference_amount, norm_ccy)
    assumptions: list[str] = [
        "No GL journal entry will be generated or posted until an authorized Approver confirms account heads and treatment.",
    ]
    proposed_summary = "Accountant review required to establish debit/credit account heads."

    if category == "bank_charge":
        proposed_summary = (
            "If confirmed as an unrecorded bank fee deduction: Debit Bank Service Charges (Expense), "
            "Credit Operating Bank Account (Asset)."
        )
        assumptions.append(
            "Assumes bank debit represents an authorized non-reversed bank service charge rather than an erroneous bank debit."
        )
    elif category == "missing_cashbook":
        if direction == "unrecorded_bank_inflow":
            proposed_summary = (
                "Unrecorded bank receipt: typically Debit Operating Bank Account (Asset), "
                "Credit customer receivable / revenue / clearing head confirmed by accountant."
            )
            assumptions.append(
                "Counterparty source (customer settlement, refund, loan, or owner deposit) cannot be inferred safely without accountant confirmation."
            )
        else:
            proposed_summary = (
                "Unrecorded bank payment/withdrawal: typically Debit vendor/expense/clearing head confirmed by accountant, "
                "Credit Operating Bank Account (Asset)."
            )
            assumptions.append(
                "Payee purpose (expense, vendor AP settlement, or tax remittance) requires accountant confirmation."
            )
    elif category == "duplicate":
        proposed_summary = (
            "Duplicate ledger entry requires confirmation whether to post a reversing journal entry in Cashbook or dispute duplicate bank settlement."
        )
        assumptions.append(
            "Assumes one occurrence was entered in error rather than two distinct legitimate same-day settlements."
        )
    elif category == "amount_mismatch":
        proposed_summary = (
            "Settlement variance: confirm whether difference reflects bank deduction/charge, FX spread, short-payment, or cashbook posting error."
        )
        assumptions.append(
            "Accounting treatment depends on whether cashbook or bank holds the contractual settlement figure."
        )
    elif category in {"missing_bank", "date_drift"}:
        proposed_summary = (
            "Reconciling timing item (deposit in transit, unpresented cheque, or clearing lag): confirm 'No GL Posting' if timing item will clear next period."
        )
        assumptions.append(
            "Assumes cheque/deposit has not gone stale or dishonored; otherwise an explicit reversal journal entry is needed."
        )
    else:
        proposed_summary = "Ambiguous transaction requires manual source inspection and explicit GL account head confirmation."
        assumptions.append("Insufficient structured evidence in narration/reference to propose a specific GL contra head.")

    return {
        "discrepancy_category": category,
        "verified_direction": direction,
        "verified_amount": amt_str,
        "currency": norm_ccy,
        "suggested_treatment_summary": proposed_summary,
        "assumptions": assumptions,
        "requires_accountant_confirmation": True,
        "accounting_treatment_status": TREATMENT_PENDING_INPUT,
        "confirmed_spec": None,
    }


def validate_and_resolve_journal_lines(
    db: Session,
    *,
    firm_id: int,
    exception: DiscrepancyException,
    raw_lines: list[dict[str, Any]],
    currency: str = "USD",
) -> tuple[list[dict[str, Any]], Decimal]:
    """
    Validate balanced Decimal journal lines strictly against active firm AccountHead rows
    and deterministic verified exception variance & direction invariants using exact currency precision.
    """
    norm_ccy = validate_currency_code(currency, default="USD")
    if len(raw_lines) < 2:
        raise ValueError("A balanced journal entry requires at least two lines (debit and credit).")

    zero_money = _dec_money("0", norm_ccy)
    expected_diff = _dec_money(exception.difference_amount, norm_ccy)
    if expected_diff <= zero_money:
        raise ValueError(
            "Exceptions with zero monetary variance cannot generate a GL journal entry; confirm 'No GL Posting' instead."
        )

    total_debits = zero_money
    total_credits = zero_money
    resolved_lines: list[dict[str, Any]] = []

    bank_txn = exception.bank_txn
    verified_dir = infer_verified_direction(exception.category, bank_txn, exception.cashbook_txn, norm_ccy)

    for idx, line in enumerate(raw_lines, start=1):
        acct_id = line.get("account_head_id")
        if not acct_id:
            raise ValueError(f"Journal line {idx} is missing account_head_id.")

        head = (
            db.query(AccountHead)
            .filter(AccountHead.id == int(acct_id), AccountHead.firm_id == firm_id)
            .first()
        )
        if not head:
            raise ValueError(f"Account head {acct_id} does not exist within the authenticated firm.")
        if not head.is_active:
            raise ValueError(f"Account head '{head.code} {head.name}' is inactive and cannot be posted.")

        debit = _dec_money(line.get("debit_amount", "0"), norm_ccy)
        credit = _dec_money(line.get("credit_amount", "0"), norm_ccy)
        if debit < zero_money or credit < zero_money:
            raise ValueError(f"Journal line {idx} cannot contain negative debit or credit amounts.")
        if debit > zero_money and credit > zero_money:
            raise ValueError(f"Journal line {idx} cannot contain both non-zero debit and credit amounts.")
        if debit == zero_money and credit == zero_money:
            raise ValueError(f"Journal line {idx} must have a strictly positive debit or credit amount.")

        # Enforce directional consistency for verified bank outflows (e.g., bank charges cannot debit a bank asset account)
        if verified_dir == "bank_outflow" and exception.category == "bank_charge":
            if head.is_bank_cash and debit > zero_money:
                raise ValueError(
                    f"Incorrect debit/credit direction: verified bank fee outflow cannot DEBIT bank/cash asset '{head.code} {head.name}'."
                )
            if head.account_type == "Expense" and credit > zero_money:
                raise ValueError(
                    f"Incorrect debit/credit direction: bank fee expense '{head.code} {head.name}' must be DEBITED, not credited."
                )

        desc = str(line.get("description") or "").strip() or f"{head.code} {head.name}"
        total_debits = _dec_money(total_debits + debit, norm_ccy)
        total_credits = _dec_money(total_credits + credit, norm_ccy)
        resolved_lines.append({
            "line_number": idx,
            "account_head_id": head.id,
            "account_code": head.code,
            "account_name": head.name,
            "debit_amount": format_money(debit, norm_ccy),
            "credit_amount": format_money(credit, norm_ccy),
            "description": desc,
        })

    if total_debits != total_credits:
        raise ValueError(
            f"Unbalanced journal entry rejected: Total Debits ({format_money(total_debits, norm_ccy)}) != Total Credits ({format_money(total_credits, norm_ccy)})."
        )

    if total_debits != expected_diff:
        raise ValueError(
            f"Journal entry total ({format_money(total_debits, norm_ccy)}) must match verified exception difference ({format_money(expected_diff, norm_ccy)})."
        )

    return resolved_lines, total_debits
