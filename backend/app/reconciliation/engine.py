from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any, Optional


from app.reconciliation.currency import (
    ROUNDING_POLICY,
    currency_quantum,
    detect_inline_currency_token,
    format_money,
    to_money_decimal,
    validate_currency_code,
)

BANK_FEE_KEYWORDS = (
    "bank charge", "service charge", "swift", "wire fee", "maintenance fee",
    "account maint", "sms alert", "commission", "ledger fee", "fx fee",
    "handling fee", "bank fee", "gst on charge", "ach fee",
)

AMBIGUOUS_KEYWORDS = (
    "misc", "miscellaneous", "unknown", "unidentified", "sundry",
    "adjustment", "adj", "transfer", "clearing", "temp", "general",
)


def parse_decimal(value: Any, currency: str = "USD") -> Decimal:
    """Parse formatted financial string into exact Decimal rounded via ROUND_HALF_UP for currency."""
    return to_money_decimal(value, currency, allow_blank=True)


def parse_optional_decimal(value: Any, currency: str = "USD") -> Optional[Decimal]:
    if value is None or str(value).strip() in {"", "-", "--", "N/A", "n/a", "null", "None"}:
        return None
    return to_money_decimal(value, currency, allow_blank=False)


def normalize_date(value: Any) -> str:
    """Normalize common accounting date representations to ISO YYYY-MM-DD."""
    if value is None:
        raise ValueError("Missing transaction date")
    raw = str(value).strip()
    if not raw:
        raise ValueError("Blank transaction date")

    # Strip time component if present (e.g. 2026-11-01 00:00:00)
    raw_date = raw.split(" ")[0].strip()

    formats = [
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%m/%d/%Y",
        "%Y/%m/%d",
        "%d %b %Y",
        "%d-%b-%Y",
        "%d %B %Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(raw_date, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    try:
        return datetime.fromisoformat(raw).strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Unrecognized date format: '{raw}'") from exc


def tokenize_text(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    stop = {"the", "and", "for", "with", "from", "to", "pvt", "ltd", "inc", "llc", "payment", "transfer", "neft", "rtgs", "imps", "ach", "wire", "inv", "ref"}
    return {tok for tok in cleaned.split() if len(tok) >= 2 and tok not in stop}


def text_similarity(a: str, b: str) -> float:
    ta, tb = tokenize_text(a), tokenize_text(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def extract_reference_tokens(text: str, ref: str) -> set[str]:
    combined = f"{ref or ''} {text or ''}".upper()
    return set(re.findall(r"[A-Z]{1,6}[-/]?\d{3,10}|\d{5,12}", combined))


@dataclass
class NormalizedTxn:
    source_type: str  # bank | cashbook
    row_number: int
    source_row_id: str
    txn_date: str
    description: str
    reference: str
    debit: Decimal
    credit: Decimal
    signed_amount: Decimal
    balance: Optional[Decimal]
    raw_json: dict[str, Any]


@dataclass
class MatchCandidate:
    bank_idx: int
    cashbook_idx: int
    match_type: str  # exact | date_drift | amount_mismatch
    confidence: float
    amount_diff: Decimal
    date_diff_days: int
    notes: str


@dataclass
class EngineResult:
    bank_txns: list[NormalizedTxn]
    cashbook_txns: list[NormalizedTxn]
    matches: list[MatchCandidate]
    duplicate_items: list[dict[str, Any]]
    unmatched_bank: list[int]
    unmatched_cashbook: list[int]
    bank_charges: list[int]
    discrepancies: list[dict[str, Any]]
    summary: dict[str, Any]
    validation_errors: list[str] = field(default_factory=list)


def _assert_compatible_currency(raw_val: Any, expected_currency: str, context: str) -> None:
    if raw_val is None or str(raw_val).strip() == "":
        return
    token = detect_inline_currency_token(raw_val)
    if token and token != expected_currency:
        raise ValueError(
            f"Currency mismatch in {context}: found '{token}', expected '{expected_currency}'. "
            "Cross-currency reconciliation requires an explicit FX rate and conversion policy."
        )


def normalize_records(
    raw_rows: list[dict[str, Any]],
    mapping: dict[str, Optional[str]],
    source_type: str,
    *,
    currency: str = "USD",
) -> tuple[list[NormalizedTxn], list[str]]:
    expected_currency = validate_currency_code(currency, default="USD")
    quantum = currency_quantum(expected_currency)
    zero_money = Decimal("0").quantize(quantum, rounding=ROUNDING_POLICY)
    prefix = "BNK" if source_type == "bank" else "CB"
    normalized: list[NormalizedTxn] = []
    errors: list[str] = []

    date_col = mapping.get("transaction_date")
    desc_col = mapping.get("description")
    debit_col = mapping.get("debit")
    credit_col = mapping.get("credit")
    amount_col = mapping.get("amount")
    ref_col = mapping.get("reference")
    bal_col = mapping.get("balance")
    currency_col = mapping.get("currency")

    if not date_col or not desc_col:
        raise ValueError(f"Column mapping for {source_type} must include transaction_date and description.")
    if not amount_col and not (debit_col or credit_col):
        raise ValueError(f"Column mapping for {source_type} must include amount or debit/credit columns.")

    for col_name in (debit_col, credit_col, amount_col, bal_col):
        if col_name:
            _assert_compatible_currency(col_name, expected_currency, f"{source_type} column '{col_name}'")

    for idx, row in enumerate(raw_rows, start=1):
        # Detect explicit currency column mismatch (mapped or obvious CCY header)
        if currency_col and currency_col in row:
            raw_ccy = str(row.get(currency_col) or "").strip()
            if raw_ccy:
                row_ccy = validate_currency_code(raw_ccy)
                if row_ccy != expected_currency:
                    raise ValueError(
                        f"Currency mismatch on {source_type} row {idx}: row currency '{row_ccy}' != expected '{expected_currency}'. "
                        "Cross-currency reconciliation is disabled without an explicit FX conversion policy."
                    )
        else:
            for k, v in row.items():
                if str(k).strip().lower() in {"currency", "ccy", "curr", "currency code"} and str(v or "").strip():
                    row_ccy = validate_currency_code(str(v))
                    if row_ccy != expected_currency:
                        raise ValueError(
                            f"Currency mismatch on {source_type} row {idx}: row currency '{row_ccy}' != expected '{expected_currency}'. "
                            "Cross-currency reconciliation is disabled without an explicit FX conversion policy."
                        )

        try:
            iso_date = normalize_date(row.get(date_col))
        except ValueError as exc:
            errors.append(f"{source_type} row {idx}: {exc}")
            continue

        desc = str(row.get(desc_col, "")).strip() or "Unspecified transaction"
        ref = str(row.get(ref_col, "")).strip() if ref_col else ""

        if debit_col:
            _assert_compatible_currency(row.get(debit_col), expected_currency, f"{source_type} row {idx} debit")
        if credit_col:
            _assert_compatible_currency(row.get(credit_col), expected_currency, f"{source_type} row {idx} credit")
        if amount_col:
            _assert_compatible_currency(row.get(amount_col), expected_currency, f"{source_type} row {idx} amount")
        if bal_col:
            _assert_compatible_currency(row.get(bal_col), expected_currency, f"{source_type} row {idx} balance")

        debit = parse_decimal(row.get(debit_col), expected_currency) if debit_col else zero_money
        credit = parse_decimal(row.get(credit_col), expected_currency) if credit_col else zero_money

        # Handle signed single amount column if debit & credit are both zero or unmapped
        if amount_col and (not debit_col and not credit_col or (debit == zero_money and credit == zero_money)):
            amt = parse_decimal(row.get(amount_col), expected_currency)
            if amt < zero_money:
                debit = abs(amt)
                credit = zero_money
            else:
                credit = amt
                debit = zero_money
        else:
            if debit < zero_money:
                debit = abs(debit)
            if credit < zero_money:
                credit = abs(credit)

        signed_amount = (credit - debit).quantize(quantum, rounding=ROUNDING_POLICY)
        balance = parse_optional_decimal(row.get(bal_col), expected_currency) if bal_col else None

        normalized.append(
            NormalizedTxn(
                source_type=source_type,
                row_number=idx,
                source_row_id=f"{prefix}-{idx:04d}",
                txn_date=iso_date,
                description=desc,
                reference=ref,
                debit=debit,
                credit=credit,
                signed_amount=signed_amount,
                balance=balance,
                raw_json=row,
            )
        )

    return normalized, errors


def _days_between(d1: str, d2: str) -> int:
    dt1 = datetime.strptime(d1, "%Y-%m-%d")
    dt2 = datetime.strptime(d2, "%Y-%m-%d")
    return abs((dt1 - dt2).days)


def _is_bank_charge(txn: NormalizedTxn) -> bool:
    text = f"{txn.description} {txn.reference}".lower()
    return txn.signed_amount < Decimal("0.00") and any(kw in text for kw in BANK_FEE_KEYWORDS)


def _is_ambiguous(txn: NormalizedTxn) -> bool:
    text = txn.description.lower().strip()
    if len(tokenize_text(text)) <= 1:
        return True
    return any(kw in text for kw in AMBIGUOUS_KEYWORDS)


def run_deterministic_reconciliation(
    bank_txns: list[NormalizedTxn],
    cashbook_txns: list[NormalizedTxn],
    *,
    date_drift_window_days: int = 5,
    validation_errors: Optional[list[str]] = None,
    currency: str = "USD",
) -> EngineResult:
    """Execute deterministic matching, duplicate detection, and discrepancy classification using Decimal."""
    run_currency = validate_currency_code(currency, default="USD")
    quantum = currency_quantum(run_currency)
    zero_money = Decimal("0").quantize(quantum, rounding=ROUNDING_POLICY)
    errors = list(validation_errors or [])
    duplicate_items: list[dict[str, Any]] = []
    duplicate_bank_indices: set[int] = set()
    duplicate_cb_indices: set[int] = set()

    # 1. Intra-file Duplicate Detection (preserving first occurrence, flagging subsequent duplicates)
    def _scan_duplicates(txns: list[NormalizedTxn], source: str, dup_indices: set[int]) -> None:
        seen: dict[tuple[str, Decimal], list[int]] = {}
        for i, t in enumerate(txns):
            key = (t.txn_date, t.signed_amount)
            for prev_i in seen.get(key, []):
                prev = txns[prev_i]
                sim = text_similarity(t.description, prev.description)
                same_ref = bool(t.reference and prev.reference and t.reference.upper() == prev.reference.upper())
                if same_ref or sim >= 0.70 or t.description.lower() == prev.description.lower():
                    dup_indices.add(i)
                    duplicate_items.append(
                        {
                            "source_type": source,
                            "duplicate_idx": i,
                            "original_idx": prev_i,
                            "amount": abs(t.signed_amount),
                            "txn_date": t.txn_date,
                            "description": t.description,
                            "reason": (
                                f"Identical date ({t.txn_date}), amount ({format_money(abs(t.signed_amount), run_currency)}), "
                                f"and matching description/reference with {prev.source_row_id}."
                            ),
                        }
                    )
                    break
            seen.setdefault(key, []).append(i)

    _scan_duplicates(bank_txns, "bank", duplicate_bank_indices)
    _scan_duplicates(cashbook_txns, "cashbook", duplicate_cb_indices)

    matched_bank: set[int] = set()
    matched_cb: set[int] = set()
    matches: list[MatchCandidate] = []

    def _ref_overlap(b: NormalizedTxn, c: NormalizedTxn) -> bool:
        if b.reference and c.reference and b.reference.strip().upper() == c.reference.strip().upper():
            return True
        b_toks = extract_reference_tokens(b.description, b.reference)
        c_toks = extract_reference_tokens(c.description, c.reference)
        return bool(b_toks & c_toks)

    # 2. Pass 1: Exact Match (Same Date + Exact Signed Amount + Ref/Description match)
    for bi, b in enumerate(bank_txns):
        if bi in matched_bank or bi in duplicate_bank_indices:
            continue
        best_ci = None
        best_score = -1.0
        for ci, c in enumerate(cashbook_txns):
            if ci in matched_cb or ci in duplicate_cb_indices:
                continue
            if b.txn_date == c.txn_date and b.signed_amount == c.signed_amount:
                ref_hit = _ref_overlap(b, c)
                sim = text_similarity(b.description, c.description)
                score = (1.0 if ref_hit else 0.0) + sim
                if ref_hit or sim >= 0.30:
                    if score > best_score:
                        best_score = score
                        best_ci = ci
        if best_ci is not None:
            matched_bank.add(bi)
            matched_cb.add(best_ci)
            matches.append(
                MatchCandidate(
                    bank_idx=bi,
                    cashbook_idx=best_ci,
                    match_type="exact",
                    confidence=0.99,
                    amount_diff=zero_money,
                    date_diff_days=0,
                    notes="Exact match on date, signed amount, and counterparty/reference.",
                )
            )

    # 3. Pass 2: Date Drift Match (Exact Signed Amount + within window + Ref/Description match)
    for bi, b in enumerate(bank_txns):
        if bi in matched_bank or bi in duplicate_bank_indices:
            continue
        best_ci = None
        best_score = -1.0
        best_days = 999
        for ci, c in enumerate(cashbook_txns):
            if ci in matched_cb or ci in duplicate_cb_indices:
                continue
            if b.signed_amount != c.signed_amount:
                continue
            days = _days_between(b.txn_date, c.txn_date)
            if 1 <= days <= date_drift_window_days:
                ref_hit = _ref_overlap(b, c)
                sim = text_similarity(b.description, c.description)
                if ref_hit or sim >= 0.45:
                    score = (1.0 if ref_hit else 0.0) + sim - (days * 0.02)
                    if score > best_score:
                        best_score = score
                        best_ci = ci
                        best_days = days
        if best_ci is not None:
            matched_bank.add(bi)
            matched_cb.add(best_ci)
            matches.append(
                MatchCandidate(
                    bank_idx=bi,
                    cashbook_idx=best_ci,
                    match_type="date_drift",
                    confidence=round(max(0.75, 0.94 - best_days * 0.03), 2),
                    amount_diff=zero_money,
                    date_diff_days=best_days,
                    notes=f"Exact amount match with {best_days}-day clearing/posting date variance.",
                )
            )

    # 4. Pass 3: Amount Mismatch Pair (Same/near date + matching ref or strong description + same sign)
    for bi, b in enumerate(bank_txns):
        if bi in matched_bank or bi in duplicate_bank_indices:
            continue
        best_ci = None
        best_score = -1.0
        best_days = 0
        for ci, c in enumerate(cashbook_txns):
            if ci in matched_cb or ci in duplicate_cb_indices:
                continue
            if (b.signed_amount >= 0) != (c.signed_amount >= 0):
                continue
            days = _days_between(b.txn_date, c.txn_date)
            if days > 3:
                continue
            ref_hit = _ref_overlap(b, c)
            sim = text_similarity(b.description, c.description)
            if ref_hit or sim >= 0.50:
                score = (1.5 if ref_hit else 0.0) + sim
                if score > best_score:
                    best_score = score
                    best_ci = ci
                    best_days = days
        if best_ci is not None:
            c = cashbook_txns[best_ci]
            matched_bank.add(bi)
            matched_cb.add(best_ci)
            diff = (b.signed_amount - c.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY)
            matches.append(
                MatchCandidate(
                    bank_idx=bi,
                    cashbook_idx=best_ci,
                    match_type="amount_mismatch",
                    confidence=0.86,
                    amount_diff=diff,
                    date_diff_days=best_days,
                    notes=f"Counterparty/reference match with monetary difference of {format_money(abs(diff), run_currency)} ({run_currency}).",
                )
            )

    # 5. Collect Unmatched & Bank Charges
    unmatched_bank: list[int] = []
    bank_charges: list[int] = []
    for bi, b in enumerate(bank_txns):
        if bi in matched_bank or bi in duplicate_bank_indices:
            continue
        if _is_bank_charge(b):
            bank_charges.append(bi)
        else:
            unmatched_bank.append(bi)

    unmatched_cashbook = [
        ci for ci in range(len(cashbook_txns))
        if ci not in matched_cb and ci not in duplicate_cb_indices
    ]

    # 6. Build Structured Deterministic Discrepancies
    discrepancies: list[dict[str, Any]] = []
    exp_seq = 1

    def _next_code() -> str:
        nonlocal exp_seq
        code = f"EXP-{exp_seq:03d}"
        exp_seq += 1
        return code

    # Date drifts & amount mismatches from match pairs
    for m in matches:
        b = bank_txns[m.bank_idx]
        c = cashbook_txns[m.cashbook_idx]
        if m.match_type == "amount_mismatch":
            diff = abs(b.signed_amount - c.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY)
            discrepancies.append({
                "exception_code": _next_code(),
                "category": "amount_mismatch",
                "severity": "Critical" if diff >= Decimal("500") else "High",
                "title": f"Amount mismatch: {c.description[:80]}",
                "bank_idx": m.bank_idx,
                "cashbook_idx": m.cashbook_idx,
                "expected_amount": abs(c.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY),
                "actual_amount": abs(b.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY),
                "difference_amount": diff,
                "date_diff_days": m.date_diff_days,
            })
        elif m.match_type == "date_drift" and m.date_diff_days >= 3:
            discrepancies.append({
                "exception_code": _next_code(),
                "category": "date_drift",
                "severity": "Low",
                "title": f"Clearing date variance ({m.date_diff_days}d): {b.description[:72]}",
                "bank_idx": m.bank_idx,
                "cashbook_idx": m.cashbook_idx,
                "expected_amount": abs(c.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY),
                "actual_amount": abs(b.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY),
                "difference_amount": zero_money,
                "date_diff_days": m.date_diff_days,
            })

    # Duplicates
    for d in duplicate_items:
        amt = to_money_decimal(d["amount"], run_currency, allow_blank=False)
        is_bank = d["source_type"] == "bank"
        discrepancies.append({
            "exception_code": _next_code(),
            "category": "duplicate",
            "severity": "Critical" if amt >= Decimal("500") else "High",
            "title": f"Duplicate {d['source_type']} posting: {d['description'][:72]}",
            "bank_idx": d["duplicate_idx"] if is_bank else None,
            "cashbook_idx": None if is_bank else d["duplicate_idx"],
            "expected_amount": zero_money,
            "actual_amount": amt,
            "difference_amount": amt,
            "duplicate_original_idx": d["original_idx"],
            "duplicate_source": d["source_type"],
            "reason": d["reason"],
        })

    # Bank charges
    for bi in bank_charges:
        b = bank_txns[bi]
        amt = abs(b.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY)
        discrepancies.append({
            "exception_code": _next_code(),
            "category": "bank_charge",
            "severity": "Medium" if amt >= Decimal("50") else "Low",
            "title": f"Unrecorded bank service charge: {b.description[:72]}",
            "bank_idx": bi,
            "cashbook_idx": None,
            "expected_amount": zero_money,
            "actual_amount": amt,
            "difference_amount": amt,
        })

    # Missing cashbook entries (or ambiguous description on bank statement)
    for bi in unmatched_bank:
        b = bank_txns[bi]
        amt = abs(b.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY)
        ambiguous = _is_ambiguous(b)
        discrepancies.append({
            "exception_code": _next_code(),
            "category": "ambiguous_description" if ambiguous else "missing_cashbook",
            "severity": "High" if amt >= Decimal("250") else "Medium",
            "title": (
                f"Ambiguous bank entry missing in cashbook: {b.description[:68]}"
                if ambiguous
                else f"Missing cashbook entry: {b.description[:72]}"
            ),
            "bank_idx": bi,
            "cashbook_idx": None,
            "expected_amount": zero_money,
            "actual_amount": amt,
            "difference_amount": amt,
        })

    # Missing bank entries (in cashbook, not cleared in bank)
    for ci in unmatched_cashbook:
        c = cashbook_txns[ci]
        amt = abs(c.signed_amount).quantize(quantum, rounding=ROUNDING_POLICY)
        discrepancies.append({
            "exception_code": _next_code(),
            "category": "missing_bank",
            "severity": "High" if amt >= Decimal("500") else "Medium",
            "title": f"Uncleared cashbook entry (missing in bank): {c.description[:68]}",
            "bank_idx": None,
            "cashbook_idx": ci,
            "expected_amount": amt,
            "actual_amount": zero_money,
            "difference_amount": amt,
        })

    # 7. Exact Financial Totals (strict Decimal arithmetic; string serialized)
    exact_matches_count = sum(1 for m in matches if m.match_type == "exact")
    date_drift_count = sum(1 for m in matches if m.match_type == "date_drift")
    amount_mismatch_count = sum(1 for m in matches if m.match_type == "amount_mismatch")

    bank_total_debits = sum((t.debit for t in bank_txns), zero_money).quantize(quantum, rounding=ROUNDING_POLICY)
    bank_total_credits = sum((t.credit for t in bank_txns), zero_money).quantize(quantum, rounding=ROUNDING_POLICY)
    bank_net_movement = (bank_total_credits - bank_total_debits).quantize(quantum, rounding=ROUNDING_POLICY)

    cb_total_debits = sum((t.debit for t in cashbook_txns), zero_money).quantize(quantum, rounding=ROUNDING_POLICY)
    cb_total_credits = sum((t.credit for t in cashbook_txns), zero_money).quantize(quantum, rounding=ROUNDING_POLICY)
    cb_net_movement = (cb_total_credits - cb_total_debits).quantize(quantum, rounding=ROUNDING_POLICY)

    unresolved_variance = sum(
        (to_money_decimal(d["difference_amount"], run_currency) for d in discrepancies), zero_money
    ).quantize(quantum, rounding=ROUNDING_POLICY)

    total_bank = len(bank_txns)
    total_cb = len(cashbook_txns)
    matched_total = exact_matches_count + date_drift_count
    denom = max(total_bank, total_cb, 1)
    match_rate_pct = float(
        ((Decimal(matched_total) / Decimal(denom)) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUNDING_POLICY)
    )

    summary = {
        "currency": run_currency,
        "rounding_policy": "ROUND_HALF_UP",
        "total_bank_transactions": total_bank,
        "total_cashbook_transactions": total_cb,
        "matched_transactions": matched_total,
        "exact_matches": exact_matches_count,
        "date_drift_matches": date_drift_count,
        "unmatched_bank_transactions": len(unmatched_bank),
        "unmatched_cashbook_transactions": len(unmatched_cashbook),
        "duplicate_records": len(duplicate_items),
        "amount_discrepancies": amount_mismatch_count,
        "potential_bank_charges": len(bank_charges),
        "unresolved_exceptions": len(discrepancies),
        "unresolved_variance": format_money(unresolved_variance, run_currency),
        "bank_total_debits": format_money(bank_total_debits, run_currency),
        "bank_total_credits": format_money(bank_total_credits, run_currency),
        "bank_net_movement": format_money(bank_net_movement, run_currency),
        "cashbook_total_debits": format_money(cb_total_debits, run_currency),
        "cashbook_total_credits": format_money(cb_total_credits, run_currency),
        "cashbook_net_movement": format_money(cb_net_movement, run_currency),
        "net_difference": format_money(abs(bank_net_movement - cb_net_movement), run_currency),
        "match_rate_pct": match_rate_pct,
        "validation_error_count": len(errors),
    }

    return EngineResult(
        bank_txns=bank_txns,
        cashbook_txns=cashbook_txns,
        matches=matches,
        duplicate_items=duplicate_items,
        unmatched_bank=unmatched_bank,
        unmatched_cashbook=unmatched_cashbook,
        bank_charges=bank_charges,
        discrepancies=discrepancies,
        summary=summary,
        validation_errors=errors,
    )
