from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, clients, documents, operations, reconciliations, users
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.migrations import migrate_legacy_schema_to_multi_tenant
from app.file_processing.processor import migrate_legacy_storage_to_firm_hierarchy
from app.services.seed_data import seed_initial_workspace


@asynccontextmanager
async def lifespan(_app: FastAPI):
    migrate_legacy_schema_to_multi_tenant(engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        migrate_legacy_storage_to_firm_hierarchy(db)
        if settings.ENVIRONMENT != "production" and settings.AUTH_MODE == "demo":
            seed_initial_workspace(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="DataSentry API",
    description="Autonomous Financial Reconciliation Agent Workspace for Accounting Firms",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    # Prevent internal filesystem paths, SQL fragments, or stack traces leaking in production responses.
    if settings.ENVIRONMENT == "production":
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal server error occurred."},
        )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": f"Internal error ({type(exc).__name__})."},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(clients.router, prefix="/api")
app.include_router(reconciliations.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(operations.router, prefix="/api")


@app.get("/api/health")
def health():
    if settings.ENVIRONMENT == "production":
        return {"status": "ok", "service": "DataSentry"}
    return {
        "status": "ok",
        "service": "DataSentry",
        "auth_mode": settings.AUTH_MODE,
        "llm_configured": settings.is_llm_configured,
    }
