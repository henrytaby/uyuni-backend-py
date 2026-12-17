import os

from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # App
    PROJECT_NAME: str = "Uyuni-BackEnd"
    VERSION: str = "v1"
    PORT: int = 8000
    ENVIRONMENT: str = "local"

    # CORS
    BACKEND_CORS_ORIGINS: list[AnyHttpUrl] = []

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str] | str:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # Database
    DATABASE_URL: str
    # Optional privileged DDL URL for Alembic (falls back to DATABASE_URL).
    MIGRATION_DATABASE_URL: str | None = None
    SYNC_DATABASE_URL: str | None = None

    # Auth
    SECRET_KEY: str
    ALGORITHM: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int
    REFRESH_TOKEN_EXPIRE_DAYS: int

    # Security Lockout
    SECURITY_LOGIN_MAX_ATTEMPTS: int = 5
    SECURITY_LOCKOUT_MINUTES: int = 15

    # Utils
    TIME_ZONE: int
    PROJECT_ROOT: str = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )

    # Audit
    ENABLE_ACCESS_AUDIT: bool = False
    ENABLE_DATA_AUDIT: bool = True

    # Log Controls
    ENABLE_ACCESS_LOGS: bool = True  # Master switch for access logging
    ACCESS_LOGS_ONLY_ERRORS: bool = False  # If True, only log 4xx/5xx responses

    AUDIT_EXCLUDED_PATHS: list[str] = [
        "/docs",
        "/redoc",
        "/openapi.json",
        "GET:/health",
        "/",  # Landing page
        "/api/catalogs",
    ]

    AUDIT_LOG_EXCLUDE_STATUS_CODES: list[int] = [404]

    # Methods to audit (Default includes GET for safety, but can be restricted in .env)
    AUDIT_LOG_INCLUDED_METHODS: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE"]

    # Cloudinary Media Storage
    CLOUDINARY_CLOUD_NAME: str | None = None
    CLOUDINARY_API_KEY: str | None = None
    CLOUDINARY_API_SECRET: str | None = None

    # AI Commercial Assistant (Multi-Provider: Groq, Mistral, Gemini, OrcaRouter)
    AI_DEFAULT_PROVIDER: str = "groq"
    AI_ENABLE_FALLBACK: bool = True

    # 1. Groq (OpenAI GPT OSS 120B / 20B)
    GROQ_API_KEY: str | None = None
    GROQ_MODEL: str = "openai/gpt-oss-120b"

    # 2. Mistral AI (Ministral 8B)
    MISTRAL_API_KEY: str | None = None
    MISTRAL_MODEL: str = "ministral-8b-latest"

    # 3. Google Gemini (Gemini 3.5 Flash)
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash"

    # 4. OrcaRouter (DeepSeek V4.1 Flash Free, etc.)
    ORCAROUTER_API_KEY: str | None = None
    ORCAROUTER_MODEL: str = "deepseek/deepseek-v4.1-flash-free"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
