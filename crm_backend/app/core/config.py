# app/core/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    """
    Centralized application configuration.
    Validates environment variables on startup using Pydantic.
    """

    # --- Database Configuration ---
    # Primary database connection string (PostgreSQL)
    DATABASE_URL: str
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10

    # --- Security & Encryption ---
    # Used for AES-GCM encryption of sensitive database fields.
    ENCRYPTION_KEY: str

    # --- Celery Configuration ---
    # Points to the 'redis' service defined in docker-compose
    CELERY_BROKER_URL: str = "redis://redis:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/0"
    
    # --- Redis ---
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379

    # --- Authentication (JWT) ---
    # Used to sign and verify JWT tokens for user login.
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # --- Multi-Tenancy ---
    # Default tenant ID for webhook processing and system-level operations.
    # In production, this should be resolved per-phone-number mapping.
    DEFAULT_TENANT_ID: int = 1

    # --- WhatsApp Integration ---
    # Credentials for the Meta Graph API.
    WHATSAPP_APP_SECRET: str
    WHATSAPP_TOKEN: str
    WHATSAPP_PHONE_NUMBER_ID: str
    # SECURITY: Required token for webhook verification. No default allowed.
    WHATSAPP_VERIFY_TOKEN: str
    # Where the Cloud API lives. Left at Meta's host in production; a test or a
    # local harness points it at a stub so the send path can be exercised
    # without a real number.
    WHATSAPP_GRAPH_BASE_URL: str = "https://graph.facebook.com"

    # Where the Resend API lives. Left at Resend's host in production; a test
    # points it at a stub so the send path runs for real without the network.
    RESEND_API_BASE_URL: str = "https://api.resend.com"

    # --- Email Integration (Resend) ---
    # Optional: If not provided, email features will be disabled or log-only.
    RESEND_API_KEY: Optional[str] = None
    DEFAULT_SENDER_EMAIL: str = "onboarding@resend.dev"

    # --- AI Services (OpenAI) ---
    # Required for RAG (Embeddings). Replaces Cohere.
    OPENAI_API_KEY: Optional[str] = None
    # One attempt, and a short one. The SDK's default is a 600 second read
    # timeout with two retries, which can hold a worker for half an hour.
    AI_REQUEST_TIMEOUT_SECONDS: float = 30.0
    AI_MAX_RETRIES: int = 1
    # That key is the platform's, shared by every workspace. This is how many AI
    # calls one workspace may make in a UTC day before it gets a 429, so a single
    # workspace cannot drain the key for everyone. Raise it per deployment with
    # AI_DAILY_REQUEST_QUOTA; 0 disables the limiter.
    AI_DAILY_REQUEST_QUOTA: int = 200
    # The model every AI path uses. gpt-4o-mini was the pinned choice until
    # OpenAI marked it deprecated; this is a current small model with function
    # calling and a lower per-token price. One setting, so a model change is a
    # deployment change rather than a hunt through the code.
    AI_MODEL: str = "gpt-6-luna"
    # Where the model API lives. Left unset in production so the SDK uses its
    # own host; a local harness or a test points it at a stub, which is how the
    # whole ask path can be exercised without spending tokens or needing a key.
    AI_BASE_URL: Optional[str] = None
    # The domain a mail provider forwards to. The local part of the address is
    # the workspace's ingest key, so the address is a credential.
    INGEST_EMAIL_DOMAIN: str = "inbound.example.com"

    # --- Observability ---
    SENTRY_DSN: Optional[str] = None
    # Sentry tags events with this. main.py read settings.ENVIRONMENT, which was
    # not a field here, so enabling Sentry raised AttributeError at startup.
    ENVIRONMENT: str = "development"

    # --- CORS Configuration ---
    # SECURITY: Whitelist of allowed origins. Defaults to empty list (fail-closed).
    # Example: ["https://app.example.com", "https://admin.example.com"]
    BACKEND_CORS_ORIGINS: list[str] = []

    # --- Config Loading ---
    # Load settings from the .env file if available.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore"
    )

# Instantiate the settings object to be imported by other modules
settings = Settings()