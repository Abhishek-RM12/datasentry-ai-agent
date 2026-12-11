import csv
from pathlib import Path
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.agents.orchestrator import execute_reconciliation_pipeline
from app.core.config import settings
from app.core.rbac import ROLE_ADMIN, ROLE_APPLIER, ROLE_APPROVER, ROLE_PREPARER, ROLE_VERIFIER
from app.core.security import hash_password
from app.reconciliation.accounting import ensure_firm_default_accounts
from app.file_processing.processor import detect_column_mappings, _read_dataframe
from app.models.entities import (
    Client,
    Firm,
    FirmSettings,
    ReconciliationRun,
    UploadedDocument,
    User,
)
from app.audit.service import record_audit_event
import hashlib


SAMPLE_DATA_DIR = Path(__file__).resolve().parents[3] / "sample_data"


def ensure_sample_files_exist() -> dict[str, Path]:
    """Generate realistic synthetic CSV and XLSX datasets in sample_data/."""
    SAMPLE_DATA_DIR.mkdir(parents=True, exist_ok=True)

    meridian_bank_csv = SAMPLE_DATA_DIR / "meridian_bank_statement_nov2026.csv"
    meridian_cb_xlsx = SAMPLE_DATA_DIR / "meridian_cashbook_nov2026.xlsx"
    kestrel_bank_csv = SAMPLE_DATA_DIR / "kestrel_bank_statement_oct2026.csv"
    kestrel_cb_xlsx = SAMPLE_DATA_DIR / "kestrel_cashbook_oct2026.xlsx"

    # Dataset 1: Meridian Logistics Pvt Ltd (Nov 2026) — 36 bank rows vs 35 cashbook rows
    bank_rows = [
        ("2026-11-01", "OPENING BALANCE BROUGHT FORWARD", "OB-202611", "", "125000.00", "125000.00"),
        ("2026-11-02", "ACH CREDIT - HARBOR RETAIL GROUP INV-4101", "ACH-88101", "", "18500.00", "143500.00"),
        ("2026-11-03", "WIRE OUT - PACIFIC CONTAINER LEASING", "WR-77210", "6400.00", "", "137100.00"),
        ("2026-11-04", "ACH DEBIT - METRO FLEET FUEL CARD", "ACH-88114", "2185.00", "", "134915.00"),
        ("2026-11-05", "NEFT RECEIPT - SUMMIT DISTRIBUTION INV-4109", "NF-55201", "", "9420.00", "144335.00"),
        ("2026-11-06", "POS MERCHANT SETTLEMENT BATCH 1106", "POS-33102", "", "4120.50", "148455.50"),
        ("2026-11-07", "ACH DEBIT - CLOUDOPS INFRASTRUCTURE", "ACH-88140", "1490.00", "", "146965.50"),
        ("2026-11-08", "SWIFT INTERNATIONAL WIRE FEE - REF 88412", "CHG-9901", "65.00", "", "146900.50"),  # Bank charge
        ("2026-11-09", "WIRE IN - APEX FREIGHT FORWARDERS", "WR-88412", "", "12450.00", "159350.50"),  # Amount mismatch vs 12595
        ("2026-11-10", "ACH DEBIT - CITY WAREHOUSE RENT NOV", "ACH-88190", "8200.00", "", "151150.50"),
        ("2026-11-11", "CHEQUE CLEARING #4091 - CUSTOMS BROKERAGE", "CHQ-4091", "890.00", "", "150260.50"),
        ("2026-11-12", "ACH CREDIT - BEACON APPAREL INV-4122", "ACH-88205", "", "7650.00", "157910.50"),
        ("2026-11-13", "ACH DEBIT - NORTHERN UTILITIES POWER", "ACH-88221", "1140.25", "", "156770.25"),
        ("2026-11-14", "WIRE OUT - TITAN INSURANCE PREMIUM", "WR-77295", "3450.00", "", "153320.25"),
        ("2026-11-15", "PAYROLL BATCH SETTLEMENT - NOV CYCLE 1", "PAY-1115", "24800.00", "", "128520.25"),
        ("2026-11-16", "ACH CREDIT - ORBIT LOGISTICS INV-4130", "ACH-88255", "", "11200.00", "139720.25"),
        ("2026-11-17", "PORT AUTHORITY TERMINAL ACCESS FEE", "PAT-6620", "412.50", "", "139307.75"),  # Missing in cashbook
        ("2026-11-18", "ACH DEBIT - GLOBAL TELECOM FIBER", "ACH-88280", "485.00", "", "138822.75"),
        ("2026-11-19", "WIRE IN - VANGUARD SUPPLY CHAIN", "WR-88490", "", "15800.00", "154622.75"),  # Date drift (CB 11-15)
        ("2026-11-20", "ACH DEBIT - APEX PACKAGING SUPPLIES", "ACH-88302", "1920.00", "", "152702.75"),
        ("2026-11-21", "MISC CLEARING ADJ #902", "ADJ-0902", "325.00", "", "152377.75"),  # Ambiguous description
        ("2026-11-22", "ACH CREDIT - CRESTLINE RETAIL INV-4144", "ACH-88330", "", "6340.00", "158717.75"),
        ("2026-11-23", "WIRE OUT - DELTA FREIGHT CARRIERS", "WR-77340", "4750.00", "", "153967.75"),
        ("2026-11-24", "ACH DEBIT - OFFICE DEPOT SUPPLIES", "ACH-88360", "618.40", "", "153349.35"),
        ("2026-11-25", "MONTHLY ACCOUNT MAINTENANCE FEE", "CHG-9940", "45.00", "", "153304.35"),  # Bank charge
        ("2026-11-26", "ACH CREDIT - HORIZON EXPORTS INV-4152", "ACH-88390", "", "14900.00", "168204.35"),
        ("2026-11-27", "ACH DEBIT - REGIONAL EXPRESS COURIER", "ACH-88410", "740.00", "", "167464.35"),
        ("2026-11-28", "WIRE IN - MERIDIAN PARTNER REBATE", "WR-88520", "", "2300.00", "169764.35"),
        ("2026-11-29", "ACH DEBIT - SECURITY MONITORING SVC", "ACH-88445", "295.00", "", "169469.35"),
        ("2026-11-30", "PAYROLL BATCH SETTLEMENT - NOV CYCLE 2", "PAY-1130", "24800.00", "", "144669.35"),
        ("2026-11-30", "POS MERCHANT SETTLEMENT BATCH 1130", "POS-33199", "", "3890.00", "148559.35"),
        ("2026-11-30", "ACH DEBIT - LEGAL RETAINER NOV", "ACH-88499", "2500.00", "", "146059.35"),
    ]

    with open(meridian_bank_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Txn Date", "Narration", "Chq / Ref No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"])
        for r in bank_rows:
            w.writerow(r)

    cb_rows = [
        ("01/11/2026", "Opening Balance Brought Forward", "OB-202611", "", "125000.00"),
        ("02/11/2026", "Harbor Retail Group Inv-4101 Receipt", "ACH-88101", "", "18500.00"),
        ("03/11/2026", "Pacific Container Leasing Wire", "WR-77210", "6400.00", ""),
        ("04/11/2026", "Metro Fleet Fuel Card Payment", "ACH-88114", "2185.00", ""),
        ("05/11/2026", "Summit Distribution Inv-4109 Receipt", "NF-55201", "", "9420.00"),
        ("06/11/2026", "POS Merchant Settlement Batch 1106", "POS-33102", "", "4120.50"),
        ("07/11/2026", "CloudOps Infrastructure Subscription", "ACH-88140", "1490.00", ""),
        ("09/11/2026", "Apex Freight Forwarders Wire Settlement", "WR-88412", "", "12595.00"),  # Amount mismatch (+145)
        ("10/11/2026", "City Warehouse Rent Nov", "ACH-88190", "8200.00", ""),
        ("11/11/2026", "Customs Brokerage Cheque #4091", "CHQ-4091", "890.00", ""),
        ("11/11/2026", "Customs Brokerage Cheque #4091", "CHQ-4091", "890.00", ""),  # Duplicate posting in cashbook
        ("12/11/2026", "Beacon Apparel Inv-4122 Receipt", "ACH-88205", "", "7650.00"),
        ("13/11/2026", "Northern Utilities Power Bill", "ACH-88221", "1140.25", ""),
        ("14/11/2026", "Titan Insurance Premium Wire", "WR-77295", "3450.00", ""),
        ("15/11/2026", "Payroll Batch Settlement Nov Cycle 1", "PAY-1115", "24800.00", ""),
        ("15/11/2026", "Vanguard Supply Chain Settlement", "WR-88490", "", "15800.00"),  # 4-day date drift
        ("16/11/2026", "Orbit Logistics Inv-4130 Receipt", "ACH-88255", "", "11200.00"),
        ("18/11/2026", "Global Telecom Fiber Service", "ACH-88280", "485.00", ""),
        ("20/11/2026", "Apex Packaging Supplies Vendor", "ACH-88302", "1920.00", ""),
        ("22/11/2026", "Crestline Retail Inv-4144 Receipt", "ACH-88330", "", "6340.00"),
        ("23/11/2026", "Delta Freight Carriers Wire", "WR-77340", "4750.00", ""),
        ("24/11/2026", "Office Depot Supplies", "ACH-88360", "618.40", ""),
        ("26/11/2026", "Horizon Exports Inv-4152 Receipt", "ACH-88390", "", "14900.00"),
        ("27/11/2026", "Regional Express Courier", "ACH-88410", "740.00", ""),
        ("28/11/2026", "Meridian Partner Rebate Credit", "WR-88520", "", "2300.00"),
        ("29/11/2026", "Security Monitoring Svc", "ACH-88445", "295.00", ""),
        ("29/11/2026", "Unpresented Cheque #4108 - Harbor Maintenance", "CHQ-4108", "1240.00", ""),  # Missing in bank
        ("30/11/2026", "Payroll Batch Settlement Nov Cycle 2", "PAY-1130", "24800.00", ""),
        ("30/11/2026", "POS Merchant Settlement Batch 1130", "POS-33199", "", "3890.00"),
        ("30/11/2026", "Legal Retainer Nov", "ACH-88499", "2500.00", ""),
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "Cashbook"
    ws.append(["Voucher Date", "Particulars", "Vch No.", "Debit (USD)", "Credit (USD)"])
    for r in cb_rows:
        ws.append(list(r))
    wb.save(meridian_cb_xlsx)

    # Dataset 2: Kestrel Manufacturing (Oct 2026) — Clean + Multi-Discrepancy upload test pack
    kestrel_bank = [
        ("2026-10-02", "WIRE IN - NORTHSTAR OEM INV-812", "WR-5011", "", "22400.00", "72400.00"),
        ("2026-10-04", "ACH DEBIT - STEELWORKS SUPPLY PO-992", "ACH-5018", "8400.00", "", "64000.00"),
        ("2026-10-04", "ACH DEBIT - STEELWORKS SUPPLY PO-992", "ACH-5018", "8400.00", "", "55600.00"),  # Bank duplicate
        ("2026-10-08", "WIRE OUT - PRECISION CNC TOOLING", "WR-5025", "5120.00", "", "50480.00"),
        ("2026-10-12", "BANK SERVICE FEE - FX CONVERSION", "FEE-1012", "95.00", "", "50385.00"),
        ("2026-10-15", "ACH CREDIT - VERDANT MOTORS INV-830", "ACH-5040", "", "14200.00", "64585.00"),
        ("2026-10-20", "ACH DEBIT - INDUSTRIAL POWER CO", "ACH-5055", "3180.00", "", "61405.00"),
        ("2026-10-25", "WIRE IN - ATLAS AEROSPACE INV-844", "WR-5070", "", "19500.00", "80905.00"),
    ]
    with open(kestrel_bank_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Description", "Reference", "Debit", "Credit", "Balance"])
        for r in kestrel_bank:
            w.writerow(r)

    kestrel_cb = [
        ("2026-10-02", "Northstar OEM Inv-812 Receipt", "WR-5011", "", "22400.00"),
        ("2026-10-04", "Steelworks Supply PO-992", "ACH-5018", "8400.00", ""),
        ("2026-10-08", "Precision CNC Tooling Payment", "WR-5025", "5000.00", ""),  # 120 mismatch
        ("2026-10-15", "Verdant Motors Inv-830", "ACH-5040", "", "14200.00"),
        ("2026-10-20", "Industrial Power Co", "ACH-5055", "3180.00", ""),
        ("2026-10-25", "Atlas Aerospace Inv-844", "WR-5070", "", "19500.00"),
        ("2026-10-29", "Deposit in Transit - Delta Parts", "DEP-1029", "", "3400.00"),  # Missing in bank
    ]
    wb_k = Workbook()
    ws_k = wb_k.active
    ws_k.title = "Ledger"
    ws_k.append(["Txn Date", "Particulars", "Ref No", "Outflow", "Inflow"])
    for r in kestrel_cb:
        ws_k.append(list(r))
    wb_k.save(kestrel_cb_xlsx)

    return {
        "meridian_bank": meridian_bank_csv,
        "meridian_cb": meridian_cb_xlsx,
        "kestrel_bank": kestrel_bank_csv,
        "kestrel_cb": kestrel_cb_xlsx,
    }


def _register_seed_doc(
    db: Session,
    firm_id: int,
    client_id: int,
    path: Path,
    source_type: str,
    uploaded_by: str,
) -> UploadedDocument:
    raw = path.read_bytes()
    ext = path.suffix.lower()
    df = _read_dataframe(path, ext)
    cols = list(df.columns)
    detection = detect_column_mappings(cols)
    doc = UploadedDocument(
        firm_id=firm_id,
        client_id=client_id,
        source_type=source_type,
        original_filename=path.name,
        file_ext=ext,
        file_size_bytes=len(raw),
        file_hash=hashlib.sha256(raw).hexdigest(),
        storage_path=str(path),
        row_count=int(len(df)),
        detected_columns_json=cols,
        suggested_mapping_json=detection,
        preview_rows_json=df.head(5).to_dict(orient="records"),
        uploaded_by=uploaded_by,
    )
    db.add(doc)
    db.flush()
    return doc


def seed_initial_workspace(db: Session) -> None:
    """Seed demo accountant user, firm settings, sample clients, and real reconciliation runs under the Demo Firm."""
    if settings.ENVIRONMENT == "production" or settings.AUTH_MODE != "demo":
        return
    files = ensure_sample_files_exist()

    demo_firm = db.query(Firm).filter(Firm.slug == "apex-co-chartered-accountants").first()
    if not demo_firm:
        demo_firm = Firm(
            name="Apex & Co. Chartered Accountants",
            slug="apex-co-chartered-accountants",
            is_demo=True,
        )
        db.add(demo_firm)
        db.flush()

    if not db.query(FirmSettings).filter(FirmSettings.firm_id == demo_firm.id).first():
        db.add(FirmSettings(firm_id=demo_firm.id, firm_name=demo_firm.name))
    ensure_firm_default_accounts(db, demo_firm.id)

    demo_user = db.query(User).filter(User.email == "arjun.mehta@apexca.demo").first()
    if not demo_user:
        demo_user = User(
            firm_id=demo_firm.id,
            email="arjun.mehta@apexca.demo",
            full_name="Arjun Mehta, CA",
            role=ROLE_PREPARER,
            firm_name=demo_firm.name,
            hashed_password=hash_password("DemoCA2026!"),
            is_active=True,
            is_demo=True,
        )
        db.add(demo_user)
        db.flush()

    # Seed additional canonical role personas for the Demo Firm so multi-role RBAC & SoD workflows are demonstrable.
    demo_personas = [
        ("priya.nair@apexca.demo", "Priya Nair, CA", ROLE_APPROVER),
        ("rohan.kapoor@apexca.demo", "Rohan Kapoor", ROLE_APPLIER),
        ("vikram.rao@apexca.demo", "Vikram Rao, Partner", ROLE_VERIFIER),
        ("admin@apexca.demo", "Meera Deshmukh", ROLE_ADMIN),
    ]
    for p_email, p_name, p_role in demo_personas:
        if not db.query(User).filter(User.email == p_email).first():
            db.add(
                User(
                    firm_id=demo_firm.id,
                    email=p_email,
                    full_name=p_name,
                    role=p_role,
                    firm_name=demo_firm.name,
                    hashed_password=hash_password("DemoCA2026!"),
                    is_active=True,
                    is_demo=True,
                )
            )
    db.flush()

    if db.query(Client).filter(Client.firm_id == demo_firm.id).count() > 0:
        db.commit()
        return

    clients_data = [
        {
            "firm_id": demo_firm.id,
            "client_code": "CL-101",
            "name": "Meridian Logistics Pvt Ltd",
            "business_name": "Meridian Logistics Pvt Ltd",
            "contact_name": "Rohan Kapoor",
            "contact_email": "finance@meridianlogistics.demo",
            "contact_phone": "+1 (415) 555-0182",
            "financial_year": "FY 2025-26",
            "currency": "USD",
            "is_demo_data": True,
        },
        {
            "firm_id": demo_firm.id,
            "client_code": "CL-102",
            "name": "Kestrel Manufacturing Inc.",
            "business_name": "Kestrel Manufacturing Inc.",
            "contact_name": "Elena Vance",
            "contact_email": "ap@kestrelmfg.demo",
            "contact_phone": "+1 (312) 555-0149",
            "financial_year": "FY 2025-26",
            "currency": "USD",
            "is_demo_data": True,
        },
        {
            "firm_id": demo_firm.id,
            "client_code": "CL-103",
            "name": "Solstice Pharma Pvt Ltd",
            "business_name": "Solstice Pharma Pvt Ltd",
            "contact_name": "Priya Nair",
            "contact_email": "accounts@solsticepharma.demo",
            "contact_phone": "+1 (646) 555-0194",
            "financial_year": "FY 2025-26",
            "currency": "USD",
            "is_demo_data": True,
        },
    ]

    created_clients: list[Client] = []
    for cdata in clients_data:
        c = Client(**cdata)
        db.add(c)
        created_clients.append(c)
    db.flush()

    # Execute REAL reconciliation pipeline on Meridian Logistics (Nov 2026)
    meridian = created_clients[0]
    m_bank = _register_seed_doc(db, demo_firm.id, meridian.id, files["meridian_bank"], "bank", demo_user.full_name)
    m_cb = _register_seed_doc(db, demo_firm.id, meridian.id, files["meridian_cb"], "cashbook", demo_user.full_name)
    m_run = ReconciliationRun(
        firm_id=demo_firm.id,
        run_code="REC-2026-1101",
        client_id=meridian.id,
        reconciliation_type="bank_vs_cashbook",
        period_label="Nov 2026",
        status="Mapping Ready",
        column_mappings_json={
            "bank_mapping": m_bank.suggested_mapping_json["mapping"],
            "cashbook_mapping": m_cb.suggested_mapping_json["mapping"],
        },
        bank_doc_id=m_bank.id,
        cashbook_doc_id=m_cb.id,
        is_demo_data=True,
        created_by_user_id=demo_user.id,
        created_by=demo_user.full_name,
    )
    db.add(m_run)
    db.flush()
    execute_reconciliation_pipeline(
        db,
        run=m_run,
        actor_name=demo_user.full_name,
        actor_email=demo_user.email,
        actor_user_id=demo_user.id,
        actor_role=demo_user.role,
    )

    # Execute REAL reconciliation pipeline on Kestrel Manufacturing (Oct 2026)
    kestrel = created_clients[1]
    k_bank = _register_seed_doc(db, demo_firm.id, kestrel.id, files["kestrel_bank"], "bank", demo_user.full_name)
    k_cb = _register_seed_doc(db, demo_firm.id, kestrel.id, files["kestrel_cb"], "cashbook", demo_user.full_name)
    k_run = ReconciliationRun(
        firm_id=demo_firm.id,
        run_code="REC-2026-1004",
        client_id=kestrel.id,
        reconciliation_type="bank_vs_cashbook",
        period_label="Oct 2026",
        status="Mapping Ready",
        column_mappings_json={
            "bank_mapping": k_bank.suggested_mapping_json["mapping"],
            "cashbook_mapping": k_cb.suggested_mapping_json["mapping"],
        },
        bank_doc_id=k_bank.id,
        cashbook_doc_id=k_cb.id,
        is_demo_data=True,
        created_by_user_id=demo_user.id,
        created_by=demo_user.full_name,
    )
    db.add(k_run)
    db.flush()
    execute_reconciliation_pipeline(
        db,
        run=k_run,
        actor_name=demo_user.full_name,
        actor_email=demo_user.email,
        actor_user_id=demo_user.id,
        actor_role=demo_user.role,
    )

    record_audit_event(
        db,
        firm_id=demo_firm.id,
        actor_name="System Seeder",
        actor_email="system@datasentry.local",
        action="DEMO_WORKSPACE_INITIALIZED",
        entity_type="workspace",
        entity_id="APEX-DEMO",
        details="Initialized synthetic CA firm demo clients and executed initial real reconciliation runs.",
    )
    db.commit()
