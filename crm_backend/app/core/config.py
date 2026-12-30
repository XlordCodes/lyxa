"""
Every setting the backend reads from the environment, and the rules attached to some.

One ``Settings`` class, validated by Pydantic when the process starts, so a
missing or malformed variable stops the start rather than failing the first
request that needed it. The helpers at the bottom read a setting with a rule
attached (``is_production``); they live here because a rule spelled in two
places is how the two places come to disagree.
"""

# app/core/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    # The versions of the terms and privacy notice this deployment publishes.
    # "unpublished" is the honest default: a fresh deployment has not dropped in
    # a legal pack, and a signup that records it says so rather than inventing a
    # version number. Set both when the text is in place.
    #: How many inbound WhatsApp messages one sender may put into one workspace
    #: in an hour before the rest are dropped. Zero disables the ceiling.
    INBOUND_HOURLY_QUOTA: int = 120

    LEGAL_TERMS_VERSION: str = "unpublished"
    LEGAL_PRIVACY_VERSION: str = "unpublished"

    """
    Centralized application configuration.
    Validates environment variables on startup using Pydantic.
    """

    # --- Database Configuration ---
    # Primary database connection string (PostgreSQL)
    DATABASE_URL: str
    #: The console's own connection. Owner routes read through this and the app's
    #: normal session never does; leaving it unset means the console reuses the
    #: database under a separate engine, which is the smallest honest default.
    OWNER_DATABASE_URL: Optional[str] = None
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10

    # The database's own connection ceiling, and how many processes will open a
    # pool. Every API worker and every Celery process holds up to
    # DB_POOL_SIZE + DB_MAX_OVERFLOW connections, so the product of the two has
    # to stay under DB_MAX_CONNECTIONS. Exceeding it looks like a slow app and
    # reports as "too many clients already", which is a hard outage rather than
    # a degradation; tests/integration/test_connection_budget.py does the
    # arithmetic and fails when a deployment's numbers do not fit.
    # Transport for the database connection. Unset leaves whatever the URL says,
    # which for a libpq URL means "prefer": encrypted if the server offers it,
    # with no verification of the certificate or the hostname. That is not
    # protection against a machine in the middle, so a deployment sets this to
    # verify-full and supplies the CA in DATABASE_SSLROOTCERT.
    DATABASE_SSLMODE: Optional[str] = None
    # Refuse to start when the connection's role can bypass row level security
    # (a superuser, or any role with BYPASSRLS). Off only where the suite has to
    # connect as the owner role to seed data; the check itself is tested.
    ENFORCE_DB_ROLE_SAFETY: bool = True

    DATABASE_SSLROOTCERT: Optional[str] = None
    DB_MAX_CONNECTIONS: int = 100
    API_WORKER_PROCESSES: int = 2
    WORKER_PROCESSES: int = 1

    # A request slower than this is logged as a warning instead of an ordinary
    # line, so the one request worth looking at is findable in a log stream that
    # otherwise records every request at the same level. One second is the point
    # where a person notices the wait; a query that needs a different threshold
    # sets it here rather than editing the middleware.
    SLOW_REQUEST_MS: int = 1000

    # --- Security & Encryption ---
    # Used for AES-GCM encryption of sensitive database fields.
    ENCRYPTION_KEY: str

    # --- Redis ---
    #: Whether this deployment has a broker and a worker behind it.
    #:
    #: Off by default, because a broker is not needed for correctness: a
    #: single-instance product writes its audit row and its activity row in the
    #: same request that produced them. On, it is an option for scale - and a
    #: deployment that turns it on is expected to run a worker.
    #:
    #: This used to be implicit: every publish went to Celery, and with no broker
    #: it retried until it gave up, dropped the event, and left the request
    #: waiting nineteen seconds for the privilege.
    #:
    #: Export jobs read it for the same reason: a job row nothing picks up is a
    #: promise to the person who asked for the file.
    EVENT_BUS_BROKER_ENABLED: bool = False

    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    # Seconds to wait on a Redis socket before giving up. Small: a cache that
    # cannot answer in a second is not worth holding a request for.
    REDIS_SOCKET_TIMEOUT_SECONDS: float = 1.0
    # Redis holds queue payloads, rate-limit counters and cached rows, so a Redis
    # with no password on a host anything else can reach is a way to read the
    # workspace without going through the API. Both are off by default because a
    # local development Redis has neither; a deployment sets them.
    REDIS_PASSWORD: Optional[str] = None
    REDIS_SSL: bool = False

    # --- Authentication (JWT) ---
    # Used to sign and verify JWT tokens for user login.
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # How long a password-reset link works for, and how many a single network or
    # account may ask for in an hour. Short and few, because both the link and
    # the email are things an attacker would like to use.
    PASSWORD_RESET_TTL_MINUTES: int = 30
    # A week: long enough that an invitation is not missed over a weekend, short
    # enough that a link in an old mailbox is not a way in next year.
    INVITE_TTL_HOURS: int = 168
    PUBLIC_HOURLY_QUOTA: int = 10
    # Guesses at a reset link, per network per hour. A token is 256 random
    # bits, so this is not what makes guessing hopeless; it is what stops one
    # caller turning the confirm route into a load test, and it is counted
    # separately from the request quota because they cost different things.
    RESET_ATTEMPT_QUOTA: int = 5

    # The header token a scraper presents for /metrics. A tenant never has it,
    # and a deployment without one refuses the scrape rather than publishing the
    # service's route inventory and traffic to anyone who asks.
    OPS_METRICS_TOKEN: Optional[str] = None

    # --- WhatsApp Integration ---
    # Credentials for the Meta Graph API.
    WHATSAPP_APP_SECRET: str
    # SECURITY: Required token for webhook verification. No default allowed.
    WHATSAPP_VERIFY_TOKEN: str
    # Where the Cloud API lives. Left at Meta's host in production; a test or a
    # local harness points it at a stub so the send path can be exercised
    # without a real number.
    WHATSAPP_GRAPH_BASE_URL: str = "https://graph.facebook.com"

    # The address the outside world reaches this product on, used to build links
    # that leave it: an unsubscribe link in an email has to work for somebody who
    # is not signed in. A local default so nothing breaks in development; a
    # deployment sets it.
    PUBLIC_BASE_URL: str = "http://localhost:8000"

    # Where the Resend API lives. Left at Resend's host in production; a test
    # points it at a stub so the send path runs for real without the network.
    RESEND_API_BASE_URL: str = "https://api.resend.com"

    # --- Email Integration (Resend) ---
    # Optional: If not provided, email features will be disabled or log-only.
    RESEND_API_KEY: Optional[str] = None
    # The fallback From address for callers that pass no workspace (a health
    # check, a script). Product email never uses it: app/services/sender_identity.py
    # resolves the workspace's own identity.
    DEFAULT_SENDER_EMAIL: str = "onboarding@resend.dev"
    # The domain platform-key email sends from. Must be a subdomain dedicated to
    # sending and verified in the platform Resend account - never an apex, whose
    # reputation and SPF/DKIM records also carry the real mail. Checked at startup.
    PLATFORM_SENDING_DOMAIN: str = "send.lyxa.app"
    # Whether that domain is actually verified in the platform Resend account.
    # Off by default: a placeholder domain that nobody verified sends into a
    # void, so a platform-key send refuses until an operator says the domain is
    # real. Workspaces with their own key are unaffected either way.
    PLATFORM_SENDING_DOMAIN_VERIFIED: bool = False

    # --- AI Services (OpenAI) ---
    # Required for RAG (Embeddings). Replaces Cohere.
    # --- Mailbox connection (Microsoft Graph) ---
    # The app registration in Entra. Empty means no mailbox can be connected
    # here yet: the sign-in needs a client id, a secret and a redirect URI that
    # the registration knows about.
    MS_GRAPH_CLIENT_ID: Optional[str] = None
    MS_GRAPH_CLIENT_SECRET: Optional[str] = None
    MS_GRAPH_REDIRECT_URI: Optional[str] = None
    # "common" accepts work and personal accounts. An organisation that wants to
    # keep it to its own tenant sets its tenant id here.
    MS_GRAPH_TENANT: str = "common"
    MS_GRAPH_AUTHORITY: str = "https://login.microsoftonline.com"
    MS_GRAPH_BASE_URL: str = "https://graph.microsoft.com/v1.0"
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

    # How many CSV exports one workspace may take per clock hour. An export is
    # the read that leaves the product as a file, so it is both a support task
    # and what taking a customer list looks like; 0 disables the limit.
    EXPORT_HOURLY_QUOTA: int = 30
    # Messages a workspace may send in a UTC day, across every campaign. 0
    # disables the cap. WhatsApp restricts a number that suddenly sends far
    # more than it usually does, and that number is not replaceable.
    SEND_DAILY_QUOTA: int = 1000

    # How many WhatsApp messages one workspace may send to one number in a
    # minute. Protects the customer and the workspace's own number reputation;
    # 0 disables the throttle.
    WHATSAPP_PER_CONTACT_PER_MINUTE: int = 10

    # Where attached documents live. Outside the web root on purpose: a file is
    # only ever served through a route that checks the workspace first.
    #
    # This is a deploy setting, not a default to rely on: on a container host the
    # image's own disk is thrown away on the next deploy, taking every uploaded
    # invoice with it while the row that points at it stays in the database. The
    # deployment mounts a volume here and points this at it; startup refuses to
    # serve when the path is not a mount, unless FILE_STORAGE_ALLOW_UNMOUNTED is
    # set for a development machine or a test run.
    FILE_STORAGE_DIR: str = "/tmp/lyxa-files"
    FILE_STORAGE_ALLOW_UNMOUNTED: bool = False
    FILE_MAX_BYTES: int = 10 * 1024 * 1024

    # What a token costs, in whole paise per thousand, so a call's cost is an
    # integer and a month's spend is the sum of integers. Zero means the
    # deployment has not priced its model yet and nothing is charged against a
    # budget.
    AI_PRICE_PAISE_PER_1K_INPUT: int = 0
    AI_PRICE_PAISE_PER_1K_OUTPUT: int = 0

    # The monthly ceiling per workspace, in paise. 0 disables the cap.
    AI_MONTHLY_BUDGET_PAISE: int = 0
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
    #
    # Production is the default, and development is what a deployment opts into.
    # It was the other way round, so a deployment that never set this - which is
    # what the Dockerfile and docker-compose.prod.yml shipped - served the docs,
    # the schema and the metrics scrape anonymously, and allowed a development
    # CORS origin, on a live address. A default that opens the route map is the
    # wrong default: the safe posture has to be the one you get by not deciding.
    ENVIRONMENT: str = "production"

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


def is_production() -> bool:
    """
    Whether this process is a production deployment.

    One resolver, because the rule is one rule: it was spelled four different
    ways across main.py, the metrics module and the CORS block, and each spelling
    treated an unset value differently. Unset now means production, so the door
    that is closed by accident is the one that should be closed.
    """
    value = (settings.ENVIRONMENT or "").strip().lower()
    # Unset, empty and whitespace all read as production: a variable somebody
    # meant to set and did not is the case this default exists for.
    return value in {"", "production", "prod"}