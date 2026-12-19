# app/main.py
"""
Module: Main Application Entry Point
Context: Root

Initializes the FastAPI application, middleware, and core systems.
Wires up the Event Bus for asynchronous workflows (Module 7).
"""

import logging
from contextlib import asynccontextmanager
import sentry_sdk
from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware

# --- CORE IMPORTS ---
from app.core.logging import configure_logging
from app.metrics.prometheus import init_metrics
from app.core.config import settings
from app.core.middleware import RequestContextMiddleware
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.errors import install_error_handlers

# --- DATABASE IMPORTS (CRITICAL FIX) ---
from app.database import Base, engine

# --- EVENT BUS IMPORTS (Module 7) ---
from app.core.event_bus import event_bus
from app.subscribers import registry

# --- ROUTER IMPORTS ---
# Importing this ensures all Models are loaded into Base.metadata via side-effects
from app.api.router import api_router

# --- CONFIGURATION ---
configure_logging()
logger = logging.getLogger(__name__)

if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        traces_sample_rate=1.0,
        profiles_sample_rate=1.0,
        environment=settings.ENVIRONMENT or "development"
    )

# --- LIFESPAN (Startup/Shutdown Logic) ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Handles application startup and shutdown events.
    """
    logger.info("🚀 Application startup: Initializing resources.")
    
    # 1. The schema belongs to Alembic.
    # Creating tables here let a database drift from the migrations and hid a
    # broken revision until deploy time. `alembic upgrade head` is the only way
    # a schema gets created or changed now.
    logger.info("Schema is managed by Alembic; run `alembic upgrade head` to apply migrations.")

    # 2. Initialize Event Bus Subscribers
    # The same module the worker imports, so the API and the worker register the
    # same handlers from one place. Idempotent: importing it already registered.
    registry.register_all(event_bus)
    logger.info("📡 Event Bus: Subscribers registered.")

    # 3. Say out loud when a production deployment is running its connections
    # unprotected. This is a warning, not a refusal: whether a host needs TLS to
    # its database depends on the network it sits in, and that is the operator's
    # call. But it should never be a surprise after the fact.
    if (settings.ENVIRONMENT or "").lower() in {"production", "prod"}:
        if settings.DATABASE_SSLMODE not in {"verify-full", "verify-ca", "require"}:
            logger.warning(
                "Database transport is not verified: DATABASE_SSLMODE is %r. Set it to "
                "verify-full with DATABASE_SSLROOTCERT, or the connection is encrypted "
                "at best and interceptable at worst.",
                settings.DATABASE_SSLMODE,
            )
        if not settings.REDIS_PASSWORD:
            logger.warning(
                "Redis has no password. It holds queue payloads and rate-limit counters, "
                "so anything that can reach the host can read them. Set REDIS_PASSWORD "
                "(and REDIS_SSL when the connection crosses a network)."
            )

    # 4. Refuse to serve when the connection's role can walk past row level
    # security. A superuser, or a role with BYPASSRLS, is let past every tenant
    # policy silently, which would make all 33 of them decorative.
    if settings.ENFORCE_DB_ROLE_SAFETY:
        from app.core.db_role import assert_safe_db_role
        from app.database import engine

        with engine.connect() as connection:
            assert_safe_db_role(connection)
        logger.info("Database role checked: it cannot bypass row level security.")
    else:
        logger.warning(
            "ENFORCE_DB_ROLE_SAFETY is off: the database role was not checked for "
            "superuser or BYPASSRLS, so tenant row level security is unverified."
        )

    # 5. Documents must not be written to the container's own disk, where the
    # next deploy throws them away. Same shape as the database role check: a
    # wrong setting stops the service rather than quietly losing customer files.
    from app.services.file_store import storage_problem

    storage_problem_text = storage_problem()
    if storage_problem_text:
        raise RuntimeError(storage_problem_text)
    logger.info("Document storage checked: %s", settings.FILE_STORAGE_DIR)

    # 6. The platform's sending domain has to be a subdomain dedicated to
    # sending. A bare domain here would put every workspace on the platform key
    # in the recipient's inbox as the apex, sharing its reputation and its SPF
    # and DKIM records with the real mail.
    from app.services.sender_identity import platform_domain_problem

    sending_problem = platform_domain_problem(settings.PLATFORM_SENDING_DOMAIN)
    if sending_problem:
        raise RuntimeError(sending_problem)
    if not settings.PLATFORM_SENDING_DOMAIN_VERIFIED:
        # Not fatal: workspaces that brought their own Resend key send as
        # themselves and are unaffected. But every workspace on the platform key
        # cannot send until this is real, so say it at startup rather than at the
        # first campaign.
        logger.warning(
            "Platform email is disabled: %s is not confirmed as a verified sending "
            "domain (PLATFORM_SENDING_DOMAIN_VERIFIED=false). Workspaces on the platform "
            "key will refuse to send; workspaces with their own key are unaffected.",
            settings.PLATFORM_SENDING_DOMAIN,
        )

    yield

    logger.info("🛑 Application shutdown: Cleaning up resources.")
    # The cache's client belongs to the loop that served requests; closing it
    # here is the one place that can await, and a client left open holds a
    # socket the process never gets back.
    try:
        from app.core.cache import redis_client

        await redis_client.aclose()
    except Exception as exc:  # shutdown must not fail on the cache
        logger.warning("Cache close on shutdown failed: %s", exc)

# --- APP INIT ---
# The interactive docs are a map of every route, parameter and schema, served
# without authentication. Useful while building, a gift to anyone probing a live
# deployment, so production turns them off and everything else keeps them.
def docs_enabled() -> bool:
    """Whether the interactive docs and the schema are served."""
    return (settings.ENVIRONMENT or "development").lower() not in {"production", "prod"}


_DOCS_ENABLED = docs_enabled()

app = FastAPI(
    title="AI-Native Business OS/CRM",
    description="Unified Backend (Pods A, B, C)",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)

# --- MIDDLEWARE ---
# SECURITY FIX: Strict CORS configuration - no wildcard origins allowed
def cors_origins() -> list:
    """
    The origins allowed to call this API, decided from settings.

    A function rather than a block at import time, so the rule can be tested
    without reloading the application.
    """
    origins = settings.BACKEND_CORS_ORIGINS

    if not origins:
        # The development fallback is for development only. Applying it in
        # production turned a missing setting into a fail-open default: the
        # deployed API answered http://localhost:5173 with credentials, which is
        # an origin any program on an employee's machine can claim. An unset list
        # in production now means no cross-origin caller is allowed, which is the
        # closed direction, and it is logged as an error because the frontend will
        # not work until somebody sets it.
        if (settings.ENVIRONMENT or "").lower() in {"production", "prod"}:
            logger.error(
                "BACKEND_CORS_ORIGINS is empty in production. No cross-origin caller "
                "will be allowed, including this product's own frontend. Set it to the "
                "origins that serve the app."
            )
            return []
        logger.warning(
            "⚠️ SECURITY WARNING: BACKEND_CORS_ORIGINS is empty. "
            "Adding development origin http://localhost:5173 for local development."
        )
        return ["http://localhost:5173"]

    if "*" in origins:
        logger.error(
            "❌ SECURITY ERROR: Wildcard '*' detected in BACKEND_CORS_ORIGINS. "
            "This is a critical security risk in production."
        )
        raise RuntimeError(
            "CORS misconfiguration: Wildcard origins are not allowed. "
            "Please specify explicit domain names."
        )
    return list(origins)


origins = cors_origins()

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    # X-Confirm-Password is the password a destructive route asks for again. A
    # header the browser is not allowed to send fails at the preflight, which
    # reads as a network error on the screen rather than as a refusal.
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Confirm-Password", "Idempotency-Key"],
    # The list endpoints report their total in a header; without this the
    # browser cannot read it across origins and pagination silently breaks.
    # Exports carry their filename and their truncation flag the same way, and
    # this list is what the browser is allowed to read: a header set by the
    # endpoint alone is replaced by this middleware.
    expose_headers=[
        "X-Total-Count",
        "X-Total-Value-Cents",
        "X-Unreadable-Count",
        "Content-Disposition",
        "X-Export-Truncated",
    ],
)
@app.middleware("http")
async def security_headers(request, call_next):
    """
    Headers the API can set without knowing what serves it.

    These are the ones that mean something on a JSON response: the browser must
    not guess a type from the body, must not frame the response, and must not
    send the URL on as a referrer. HSTS and a content security policy belong to
    whatever terminates TLS and serves the frontend, so they are the
    deployment's job and are reported as such rather than set here where they
    would be half true.
    """
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    return response


# A body over the cap is refused before it is read, so an unauthenticated
# request cannot decide how much memory the process spends. Inside the request
# context middleware, so a refusal still carries its request id.
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RequestContextMiddleware)
init_metrics(app)

# One error shape for the whole API, including the 500 nobody planned for.
install_error_handlers(app)

# --- ROUTES ---

# 1. Main API Group (/v1/api/...)
app.include_router(api_router, prefix="/v1/api")

# 2. Health checks.
#
# The probes that answered here were stubs: liveness returned a version string,
# and readiness returned "ready" without touching the database, so a load
# balancer was told a process with no database was fine. The real readiness
# check already existed in app/core/health.py and nothing mounted it. This mounts
# it and deletes the stubs.
from app.core.health import router as health_router

app.include_router(health_router)

@app.get("/", tags=["Root"])
def root():
    return {
        "status": "AI-Native CRM Backend is running!",
        "docs": "/docs"
    }