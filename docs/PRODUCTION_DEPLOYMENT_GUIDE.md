# DataSentry Production Deployment & Configuration Guide

## 1. System Requirements
- **Backend Runtime:** Python `3.11+` (`3.13` verified in development), FastAPI + Uvicorn (managed behind Gunicorn/systemd or container orchestrator).
- **Frontend Build:** Node.js `20+`, npm, Vite React TypeScript bundle served statically behind Nginx/Caddy/CDN.
- **Database:** PostgreSQL `15+` with `psycopg[binary]>=3.1.18` (mandatory for production concurrency and `SELECT ... FOR UPDATE` row locking). SQLite (`datasentry.db`) is supported **only** for local development/demo.
- **Storage:** Persistent, encrypted-at-rest local or network block volume mounted for `UPLOAD_STORAGE_DIR` (`storage/{firm_id}/{client_id}/{document_id}/`), never exposed as a public web root.

## 2. Demo Mode vs. Production Mode

| Behavior | Demo Mode (`ENVIRONMENT=development`, `AUTH_MODE=demo`) | Production Mode (`ENVIRONMENT=production`, `AUTH_MODE=production`) |
| --- | --- | --- |
| Default `SECRET_KEY` | Allowed locally | **Rejected at startup** (`ValueError`, requires `>= 32` chars) |
| `AUTH_MODE=demo` | Permitted | **Rejected at startup** (`ValueError`) |
| Auto-seeding Demo Firm & `DemoCA2026!` personas | Enabled on startup | **Disabled** at startup and inside `seed_initial_workspace` |
| Seeded `is_demo=True` login / JWT / `/load-sample` | Permitted | **Blocked (`HTTP 403`)** |
| `/api/health` details | Includes `auth_mode`, `llm_configured` | Returns `{"status": "ok", "service": "DataSentry"}` only |
| `/api/diagnostics/llm-test` & dev diagnostics | Enabled for authorized users | **Disabled (`HTTP 403`)**; `/api/settings` omits `llm_diagnostics` and DB backend |
| Exception error details | Exception type name returned | Generic `"An unexpected internal server error occurred."` |

## 3. Environment Variables Reference
See [`../.env.example`](../.env.example) for a safe placeholder template (never commit `.env`, API keys, or `*.db` backups).

- `ENVIRONMENT`: `development` | `staging` | `production` (must be `production` in prod).
- `AUTH_MODE`: `demo` | `production` (must be `production` when `ENVIRONMENT=production`).
- `SECRET_KEY`: High-entropy random secret (`>= 32` characters; generate via `python -c "import secrets; print(secrets.token_urlsafe(48))"`).
- `ACCESS_TOKEN_EXPIRE_MINUTES`: JWT lifetime in minutes (recommended `60`–`480` in production).
- `DATABASE_URL`: PostgreSQL SQLAlchemy DSN (`postgresql+psycopg://user:password@db-host:5432/datasentry?sslmode=require`).
- `DIRECT_URL`: Optional direct (non-pooled) PostgreSQL connection string used for schema setup/migrations when `DATABASE_URL` points to a PgBouncer pooler.
- `LLM_PROVIDER`: `none` | `gemini` | `openai`.
- `LLM_MODEL`: Provider model identifier (e.g. `gemini-3.5-flash-lite`); required when provider is enabled in production.
- `LLM_API_KEY`: Provider credential stored solely in environment/secret manager; never embedded in Vite build variables (`VITE_*`).
- `SMTP_HOST`, `SMTP_PORT` (`587`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS` (`true`): Outbound mail server parameters for password-reset/invite transport once enabled.
- `UPLOAD_STORAGE_DIR`: Base directory for isolated uploads (e.g. `/var/lib/datasentry/storage`).
- `MAX_UPLOAD_SIZE_MB` (`15`), `MAX_UPLOAD_ROWS` (`25000`), `MAX_UPLOAD_COLS` (`64`).
- `CORS_ORIGINS`: Comma-separated explicit HTTPS origins (`https://app.yourfirm.com`). Wildcards (`*`) are rejected at startup.
- `VITE_API_BASE_URL`: Frontend API prefix (`/api` when reverse-proxied on same origin, or `https://api.yourfirm.com/api`).

## 4. Build, Setup & Startup Sequence

### Backend Setup
```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### PostgreSQL Setup & Verification
```bash
# Create role & database using least-privilege credentials
createdb datasentry
DATABASE_URL="postgresql+psycopg://datasentry:STRONG_PASSWORD@127.0.0.1:5432/datasentry" \
  python -c "import app.models.entities; from app.core.database import Base, engine; Base.metadata.create_all(bind=engine)"
```
*(Note: Initial PostgreSQL tables are created via `Base.metadata.create_all`; automatic table-rebuild helpers in `backend/app/core/migrations.py` apply to SQLite only. Manage future incremental PostgreSQL schema changes through an explicit migration tool such as Alembic before starting app workers. Refer to [`SYSTEM_LIMITATIONS.md`](./SYSTEM_LIMITATIONS.md) and [`../SECURITY.md`](../SECURITY.md) for production constraints.)*

### Frontend Production Build
```bash
cd frontend
npm ci
npm run build
# Output artifacts written to frontend/dist/
```

### Production Startup Command
```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4
```

## 5. HTTPS, Reverse Proxy & Storage Recommendations
- Terminate TLS 1.2/1.3 at Nginx, Caddy, or a cloud load balancer and forward `X-Forwarded-Proto` / `X-Forwarded-For`; bind Uvicorn strictly to `127.0.0.1:8000`.
- Enforce client body limit slightly above `MAX_UPLOAD_SIZE_MB` (e.g., `client_max_body_size 18M;` in Nginx).
- Mount `UPLOAD_STORAGE_DIR` outside the application code directory with restrictive permissions (`0700` owned by the service account). Never configure Nginx/static locations pointing to `UPLOAD_STORAGE_DIR`.

## 6. Backup, Restore & Health Checks
- **Database Backups:** Run daily `pg_dump --format=custom --no-owner` snapshots alongside encrypted WAL archiving and test restores to a disposable PostgreSQL instance regularly.
- **Uploaded File Backups:** Back up `UPLOAD_STORAGE_DIR` synchronously/snapshotted with DB backups so `uploaded_documents.storage_path` pointers and stored files stay consistent.
- **Health Check:** Poll `GET /api/health` (`HTTP 200`, `{"status": "ok", "service": "DataSentry"}` in production).
