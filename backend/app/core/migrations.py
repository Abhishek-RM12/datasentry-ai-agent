from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Engine, inspect

from app.core.database import Base
from app.core.rbac import normalize_role
from app.reconciliation.state_machine import LEGACY_STATUS_MAP

LEGACY_TABLES_ORDER = [
    "firms",
    "users",
    "firm_settings",
    "clients",
    "uploaded_documents",
    "reconciliation_runs",
    "transaction_records",
    "match_pairs",
    "discrepancy_exceptions",
    "approval_decisions",
    "ledger_adjustments",
    "agent_execution_logs",
    "audit_events",
    "account_heads",
    "journal_entries",
    "journal_lines",
]


def _schema_needs_upgrade(insp) -> tuple[bool, str]:
    existing_tables = set(insp.get_table_names())
    if "clients" not in existing_tables and "firms" not in existing_tables:
        return False, "fresh_database"
    if "firms" not in existing_tables:
        return True, "legacy_single_tenant_to_current"

    user_cols = {c["name"] for c in insp.get_columns("users")} if "users" in existing_tables else set()
    settings_cols = {c["name"] for c in insp.get_columns("firm_settings")} if "firm_settings" in existing_tables else set()
    run_cols = {c["name"] for c in insp.get_columns("reconciliation_runs")} if "reconciliation_runs" in existing_tables else set()
    exc_cols = {c["name"] for c in insp.get_columns("discrepancy_exceptions")} if "discrepancy_exceptions" in existing_tables else set()
    adj_cols = {c["name"] for c in insp.get_columns("ledger_adjustments")} if "ledger_adjustments" in existing_tables else set()

    if "is_active" not in user_cols or "enforce_segregation_of_duties" not in settings_cols:
        return True, "phase1_to_phase2_rbac"
    if "accounting_treatment_status" not in exc_cols or "journal_entries" not in existing_tables or "approved_by_user_id" not in adj_cols:
        return True, "upgrade_to_current_models"
    if "currency" not in run_cols:
        return True, "phase5_currency_and_numeric_precision"
    return False, "already_current"


def migrate_legacy_schema_to_multi_tenant(engine: Engine) -> dict[str, Any]:
    """
    Non-destructive schema migration preserving all existing rows and relationships across phases.
    - Legacy single-tenant DB -> creates Demo Firm id=1 and assigns all existing rows to firm_id=1.
    - Phase 1 / Phase 2 / Phase 3 DB -> preserves existing firms & rows, normalizes legacy roles,
      adds new RBAC / SoD / state / accounting columns cleanly, and checks PRAGMA foreign_key_check.
    """
    insp = inspect(engine)
    needs_upgrade, reason = _schema_needs_upgrade(insp)
    if not needs_upgrade:
        return {"migrated": False, "reason": reason}

    # Ensure all ORM models are registered on Base.metadata before create_all
    import app.models.entities  # noqa: F401

    if engine.dialect.name != "sqlite":
        raise RuntimeError(
            f"Automatic non-destructive schema rebuild is implemented for SQLite; found '{engine.dialect.name}'. "
            "Use an explicit Alembic/SQL migration preserving Demo Firm ownership."
        )

    existing_tables = set(insp.get_table_names())
    present_tables = [t for t in LEGACY_TABLES_ORDER if t in existing_tables]
    had_firms = "firms" in existing_tables
    before_counts: dict[str, int] = {}
    after_counts: dict[str, int] = {}

    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("BEGIN IMMEDIATE")

        for t in present_tables:
            before_counts[t] = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            cur.execute(f'ALTER TABLE "{t}" RENAME TO "legacy_{t}"')
            idx_rows = cur.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? AND name NOT LIKE 'sqlite_autoindex_%'",
                (f"legacy_{t}",),
            ).fetchall()
            for (idx_name,) in idx_rows:
                cur.execute(f'DROP INDEX IF EXISTS "{idx_name}"')

        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()

    Base.metadata.create_all(bind=engine)

    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("BEGIN IMMEDIATE")

        demo_firm_name = "Apex & Co. Chartered Accountants"
        if not had_firms:
            if "firm_settings" in present_tables:
                row = cur.execute('SELECT firm_name FROM "legacy_firm_settings" ORDER BY id LIMIT 1').fetchone()
                if row and row[0]:
                    demo_firm_name = str(row[0])
            now_iso = datetime.now(timezone.utc).isoformat()
            cur.execute(
                'INSERT INTO "firms" (id, name, slug, is_demo, created_at) VALUES (?, ?, ?, ?, ?)',
                (1, demo_firm_name, "apex-co-chartered-accountants", 1, now_iso),
            )

        for t in present_tables:
            legacy_cols = [r[1] for r in cur.execute(f'PRAGMA table_info("legacy_{t}")').fetchall()]
            target_info = cur.execute(f'PRAGMA table_info("{t}")').fetchall()
            target_cols = [r[1] for r in target_info]
            shared_cols = [c for c in legacy_cols if c in target_cols]

            insert_cols = list(shared_cols)
            select_expr = [f'"{c}"' for c in shared_cols]

            if "firm_id" in target_cols and "firm_id" not in shared_cols:
                insert_cols.append("firm_id")
                select_expr.append("1")

            # Defaults for newly introduced Phase 2+ NOT NULL columns when missing from older table
            col_defaults: dict[str, str] = {
                "is_active": "1",
                "enforce_segregation_of_duties": "1",
                "prevent_self_approval": "1",
                "prevent_same_user_apply_verify": "1",
                "decided_by_role": "''",
                "actor_role": "''",
                "accounting_treatment_status": "'Pending Accountant Input'",
                "proposed_treatment_json": "'{}'",
                "currency": "'USD'",
            }
            for col_name, sql_default in col_defaults.items():
                if col_name in target_cols and col_name not in shared_cols:
                    insert_cols.append(col_name)
                    select_expr.append(sql_default)

            cols_sql = ", ".join(f'"{c}"' for c in insert_cols)
            sel_sql = ", ".join(select_expr)
            cur.execute(f'INSERT INTO "{t}" ({cols_sql}) SELECT {sel_sql} FROM "legacy_{t}"')
            after_counts[t] = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]

            if after_counts[t] != before_counts[t]:
                raise RuntimeError(
                    f"Row count mismatch while migrating '{t}': before={before_counts[t]}, after={after_counts[t]}"
                )

        # Normalize legacy role strings to canonical roles
        if "users" in present_tables:
            user_rows = cur.execute('SELECT id, role, email FROM "users"').fetchall()
            for uid, raw_role, _email in user_rows:
                canon = normalize_role(raw_role)
                if canon != raw_role:
                    cur.execute('UPDATE "users" SET role = ? WHERE id = ?', (canon, uid))

        # Backfill user attribution IDs where matching firm user exists
        if "users" in present_tables and "audit_events" in present_tables:
            cur.execute(
                'UPDATE "audit_events" SET actor_user_id = ('
                '  SELECT u.id FROM "users" u WHERE u.email = "audit_events".actor_email AND u.firm_id = "audit_events".firm_id LIMIT 1'
                '), actor_role = COALESCE(('
                '  SELECT u.role FROM "users" u WHERE u.email = "audit_events".actor_email AND u.firm_id = "audit_events".firm_id LIMIT 1'
                '), actor_role) WHERE actor_user_id IS NULL'
            )

        # Normalize legacy exception statuses to canonical Phase 3 states
        if "discrepancy_exceptions" in present_tables:
            exc_rows = cur.execute('SELECT id, status FROM "discrepancy_exceptions"').fetchall()
            for eid, st in exc_rows:
                mapped = LEGACY_STATUS_MAP.get(st, st)
                if mapped != st:
                    cur.execute('UPDATE "discrepancy_exceptions" SET status = ? WHERE id = ?', (mapped, eid))

        # Backfill reconciliation_runs.currency from owning client currency on Phase 5 upgrade
        if "reconciliation_runs" in present_tables and "clients" in present_tables:
            cur.execute(
                'UPDATE "reconciliation_runs" SET currency = COALESCE(('
                '  SELECT c.currency FROM "clients" c '
                '  WHERE c.id = "reconciliation_runs".client_id AND c.firm_id = "reconciliation_runs".firm_id LIMIT 1'
                "), 'USD')"
            )

        for t in present_tables:
            cur.execute(f'DROP TABLE "legacy_{t}"')

        raw_conn.commit()
        cur.execute("PRAGMA foreign_keys=ON")
        fk_errors = cur.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(f"Foreign key check failed after migration: {fk_errors}")
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()

    return {
        "migrated": True,
        "reason": reason,
        "before_counts": before_counts,
        "after_counts": after_counts,
        "fk_violations": 0,
    }
