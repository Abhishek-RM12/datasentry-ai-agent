from pathlib import Path
from typing import Literal
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent

DEFAULT_DEV_SECRET_KEY = "dev-only-change-in-production-datasentry-secret-key"
SUPPORTED_LLM_PROVIDERS = {"none", "openai", "gemini"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Load root .env first, then backend/.env (process env vars always take highest precedence)
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "DataSentry"
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DATABASE_URL: str = "sqlite:///./datasentry.db"
    DIRECT_URL: str = ""
    SECRET_KEY: str = DEFAULT_DEV_SECRET_KEY
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
    AUTH_MODE: Literal["demo", "production"] = "demo"

    LLM_PROVIDER: str = "none"  # none | openai | gemini
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True

    UPLOAD_STORAGE_DIR: str = "./storage"
    MAX_UPLOAD_SIZE_MB: int = 15
    MAX_UPLOAD_ROWS: int = 25000
    MAX_UPLOAD_COLS: int = 64
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"

    @model_validator(mode="after")
    def validate_runtime_security(self) -> "Settings":
        provider = self.LLM_PROVIDER.strip().lower()
        if provider not in SUPPORTED_LLM_PROVIDERS:
            raise ValueError(
                f"Unsupported LLM_PROVIDER '{self.LLM_PROVIDER}'. Must be one of: none, gemini, openai."
            )

        if provider in {"gemini", "openai"} and self.ENVIRONMENT == "production":
            if not self.LLM_API_KEY.strip():
                raise ValueError("LLM_API_KEY must be set in production when LLM_PROVIDER is enabled.")
            if not self.effective_llm_model:
                raise ValueError("LLM_MODEL must resolve to a valid model in production.")

        origins = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        if any(o == "*" or "*" in o for o in origins):
            raise ValueError("Wildcard CORS_ORIGINS ('*') is prohibited when credentialed requests are enabled.")
        if self.ENVIRONMENT == "production":
            if not origins:
                raise ValueError("Production deployment requires explicit non-empty CORS_ORIGINS.")
            key = self.SECRET_KEY.strip()
            if key == DEFAULT_DEV_SECRET_KEY or len(key) < 32:
                raise ValueError(
                    "Production deployment requires a strong non-default SECRET_KEY (minimum 32 characters)."
                )
            if self.AUTH_MODE.strip().lower() == "demo":
                raise ValueError(
                    "AUTH_MODE='demo' is prohibited when ENVIRONMENT='production'."
                )
        return self

    @property
    def storage_path(self) -> Path:
        p = Path(self.UPLOAD_STORAGE_DIR)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def normalized_provider(self) -> str:
        return self.LLM_PROVIDER.strip().lower()

    @property
    def effective_llm_model(self) -> str:
        configured = self.LLM_MODEL.strip()
        if configured:
            return configured
        if self.normalized_provider == "gemini":
            return "gemini-3.5-flash-lite"
        if self.normalized_provider == "openai":
            return "gpt-4o-mini"
        return "none"

    @property
    def is_llm_configured(self) -> bool:
        return self.normalized_provider in {"openai", "gemini"} and bool(self.LLM_API_KEY.strip())


settings = Settings()
