from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import re
from typing import Any, Optional

ROUNDING_POLICY = ROUND_HALF_UP

# ISO 4217 minor unit exponents for major world & accounting currencies.
# Supports 0-decimal (JPY/KRW), 2-decimal (USD/INR/EUR/GBP), and 3-decimal (KWD/BHD/OMR) scales.
ISO_4217_DECIMALS: dict[str, int] = {
    # 0 decimal places
    "BIF": 0,
    "CLP": 0,
    "DJF": 0,
    "GNF": 0,
    "ISK": 0,
    "JPY": 0,
    "KMF": 0,
    "KRW": 0,
    "PYG": 0,
    "RWF": 0,
    "UGX": 0,
    "VND": 0,
    "VUV": 0,
    "XAF": 0,
    "XOF": 0,
    "XPF": 0,
    # 3 decimal places
    "BHD": 3,
    "IQD": 3,
    "JOD": 3,
    "KWD": 3,
    "LYD": 3,
    "OMR": 3,
    "TND": 3,
    # 2 decimal places
    "AED": 2,
    "ARS": 2,
    "AUD": 2,
    "BDT": 2,
    "BGN": 2,
    "BRL": 2,
    "CAD": 2,
    "CHF": 2,
    "CNY": 2,
    "COP": 2,
    "CZK": 2,
    "DKK": 2,
    "DOP": 2,
    "EGP": 2,
    "EUR": 2,
    "GBP": 2,
    "GHS": 2,
    "HKD": 2,
    "HUF": 2,
    "IDR": 2,
    "ILS": 2,
    "INR": 2,
    "JMD": 2,
    "KES": 2,
    "LKR": 2,
    "MAD": 2,
    "MUR": 2,
    "MXN": 2,
    "MYR": 2,
    "NGN": 2,
    "NOK": 2,
    "NPR": 2,
    "NZD": 2,
    "PEN": 2,
    "PHP": 2,
    "PKR": 2,
    "PLN": 2,
    "QAR": 2,
    "RON": 2,
    "RUB": 2,
    "SAR": 2,
    "SEK": 2,
    "SGD": 2,
    "THB": 2,
    "TRY": 2,
    "TWD": 2,
    "UAH": 2,
    "USD": 2,
    "ZAR": 2,
}

CURRENCY_SYMBOLS: dict[str, str] = {
    "USD": "$",
    "INR": "₹",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "CNY": "¥",
    "AED": "AED ",
    "KWD": "KWD ",
    "SGD": "S$",
    "AUD": "A$",
    "CAD": "C$",
}

_UNAMBIGUOUS_INLINE_TOKENS: list[tuple[str, str]] = [
    ("€", "EUR"),
    ("£", "GBP"),
    ("₹", "INR"),
    ("¥", "JPY"),
]

_ISO_CODE_PREFIX_RE = re.compile(r"\b([A-Z]{3})\b")


def validate_currency_code(code: Optional[str], *, default: Optional[str] = None) -> str:
    """Validate and normalize an ISO 4217 currency code."""
    raw = (code or "").strip().upper()
    if not raw:
        if default is not None:
            return default
        raise ValueError("Currency code cannot be blank.")
    if raw not in ISO_4217_DECIMALS:
        raise ValueError(f"Unsupported or invalid ISO 4217 currency code '{code}'.")
    return raw


def currency_decimals(currency: Optional[str] = "USD") -> int:
    code = validate_currency_code(currency, default="USD")
    return ISO_4217_DECIMALS[code]


def currency_quantum(currency: Optional[str] = "USD") -> Decimal:
    dec_places = currency_decimals(currency)
    if dec_places == 0:
        return Decimal("1")
    return Decimal("1").scaleb(-dec_places)


def currency_symbol(currency: Optional[str] = "USD") -> str:
    code = validate_currency_code(currency, default="USD")
    return CURRENCY_SYMBOLS.get(code, f"{code} ")


def detect_inline_currency_token(value: Any) -> Optional[str]:
    """Detect unambiguous ISO currency code or unique currency symbol inside a raw string."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    for sym, code in _UNAMBIGUOUS_INLINE_TOKENS:
        if sym in s:
            return code
    for match in _ISO_CODE_PREFIX_RE.findall(s.upper()):
        if match in ISO_4217_DECIMALS:
            return match
    return None


def to_money_decimal(
    value: Any,
    currency: Optional[str] = "USD",
    *,
    allow_blank: bool = True,
) -> Decimal:
    """
    Parse monetary input into an exact quantized Decimal using ROUND_HALF_UP.
    Rejects booleans, NaN, Infinity, malformed numeric strings, and scientific overflow.
    """
    quantum = currency_quantum(currency)

    if isinstance(value, bool):
        raise ValueError(f"Boolean value is not a valid monetary amount: {value!r}")

    if value is None:
        if allow_blank:
            return Decimal("0").quantize(quantum, rounding=ROUNDING_POLICY)
        raise ValueError("Monetary amount cannot be null.")

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError(f"Non-finite monetary value rejected: {value!r}")
        raw_dec = Decimal(str(value))
        return raw_dec.quantize(quantum, rounding=ROUNDING_POLICY)

    if isinstance(value, int):
        return Decimal(value).quantize(quantum, rounding=ROUNDING_POLICY)

    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal monetary value rejected: {value!r}")
        return value.quantize(quantum, rounding=ROUNDING_POLICY)

    s = str(value).strip()
    if not s or s in {"-", "--", "N/A", "n/a", "null", "None"}:
        if allow_blank:
            return Decimal("0").quantize(quantum, rounding=ROUNDING_POLICY)
        raise ValueError(f"Blank monetary value rejected: {value!r}")

    lowered = s.lower()
    if any(bad in lowered for bad in ("nan", "inf", "infinity")):
        raise ValueError(f"Non-finite monetary string rejected: {value!r}")

    # Reject scientific notation with huge exponents or non-numeric garbage
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    upper_s = s.upper()
    if upper_s.endswith("DR"):
        negative = True
        s = s[:-2].strip()
    elif upper_s.endswith("CR"):
        s = s[:-2].strip()

    # Strip known currency symbols, ISO prefixes, spaces, and thousands commas
    stripped = re.sub(r"[$€£₹¥,]", "", s).strip()
    for code in ISO_4217_DECIMALS:
        if stripped.upper().startswith(code):
            stripped = stripped[len(code):].strip()
        elif stripped.upper().endswith(code):
            stripped = stripped[:-len(code)].strip()

    if not re.fullmatch(r"[+\-]?(?:\d+(?:\.\d+)?|\.\d+)", stripped):
        raise ValueError(f"Malformed monetary amount rejected: {value!r}")

    try:
        dec = Decimal(stripped)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid Decimal monetary input {value!r}") from exc

    if not dec.is_finite():
        raise ValueError(f"Non-finite Decimal monetary value rejected: {value!r}")

    quantized = dec.quantize(quantum, rounding=ROUNDING_POLICY)
    return -abs(quantized) if negative else quantized


def format_money(value: Any, currency: Optional[str] = "USD") -> str:
    """Format monetary value as exact fixed-point decimal string according to ISO 4217 decimals."""
    code = validate_currency_code(currency, default="USD")
    dec_places = ISO_4217_DECIMALS[code]
    dec = to_money_decimal(value, code, allow_blank=True)
    return f"{dec:.{dec_places}f}"


SUMMARY_MONEY_KEYS: tuple[str, ...] = (
    "unresolved_variance",
    "bank_total_debits",
    "bank_total_credits",
    "bank_net_movement",
    "cashbook_total_debits",
    "cashbook_total_credits",
    "cashbook_net_movement",
    "net_difference",
)


def normalize_summary_money(summary: Optional[dict[str, Any]], currency: Optional[str] = "USD") -> dict[str, Any]:
    """Ensure every monetary field in a reconciliation summary dict is serialized as an exact decimal string."""
    out = dict(summary or {})
    code = validate_currency_code(out.get("currency") or currency, default="USD")
    if out:
        out["currency"] = code
        out.setdefault("rounding_policy", "ROUND_HALF_UP")
    for k in SUMMARY_MONEY_KEYS:
        if k in out and out[k] is not None:
            out[k] = format_money(out[k], code)
    return out
