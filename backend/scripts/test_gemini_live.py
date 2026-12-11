"""
Manually executable real connectivity & single-discrepancy probe script.
Reads LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY from environment or .env.
NEVER prints or exposes the API key.
"""
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.llm_service import investigate_with_llm_or_demo, llm_diagnostics, test_llm_connectivity
from app.core.config import settings


def main() -> int:
    print("=== DataSentry Real LLM Connectivity & Agent Probe ===")
    print(f"Configured provider : {settings.normalized_provider}")
    print(f"Configured model    : {settings.effective_llm_model}")
    print(f"API key configured  : {bool(settings.LLM_API_KEY.strip())}")

    conn = test_llm_connectivity()
    print("\n--- 1. Connectivity Probe ---")
    print(json.dumps(conn, indent=2))

    sample_discrepancy = {
        "category": "amount_mismatch",
        "expected_amount": 12595.00,
        "actual_amount": 12450.00,
        "difference_amount": 145.00,
        "date_diff_days": 0,
        "bank_row_id": "BNK-0009",
        "bank_date": "2026-11-09",
        "bank_description": "WIRE IN - APEX FREIGHT FORWARDERS",
        "bank_reference": "WR-88412",
        "cashbook_row_id": "CB-0008",
        "cashbook_date": "2026-11-09",
        "cashbook_description": "Apex Freight Forwarders Wire Settlement",
        "cashbook_reference": "WR-88412",
    }

    inv = investigate_with_llm_or_demo(sample_discrepancy, correlation_id="manual-live-probe")
    print("\n--- 2. Agent Investigation Probe ---")
    print(json.dumps(inv, indent=2))

    print("\n--- 3. Observable Diagnostic State ---")
    print(json.dumps(llm_diagnostics.snapshot(), indent=2))
    return 0 if conn.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
