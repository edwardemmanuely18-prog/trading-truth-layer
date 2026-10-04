import os

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text

from app.core.db import Base, engine, SessionLocal

from app.services.currency.currency_bootstrap_service import (
    CurrencyBootstrapService,
)

# Import models so SQLAlchemy registers them
from app.models import (
    Workspace,
    Trade,
    ClaimSchema,
    ImportBatch,
    AuditEvent,
    User,
    WorkspaceMembership,
    WorkspaceInvite,
    ClaimDispute,
    BrokerConnection,
)
from app.models.import_job import ImportJob

# Routers
from app.api.routes import verify
from app.api.routes.health import router as health_router
from app.api.routes.auth import router as auth_router
from app.api.routes.workspaces import router as workspaces_router
from app.api.routes.trades import router as trades_router
from app.api.routes.claim_schemas import router as claim_schemas_router
from app.api.routes.imports import router as imports_router
from app.api.routes.audit import router as audit_router
from app.api.routes.invites import router as invites_router
from app.api.routes.billing import router as billing_router
from app.api.routes.platform import router as platform_router
from app.api.routes.claim_disputes import router as claim_disputes_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes import workspace_members
from app.api.routes import billing
from app.api.routes import (
    evidence_registry,
)
from app.api.routes import evidence_records
from app.api.routes import import_batches
from app.api.routes import (
    claim_schema_presets,
)
from app.api.routes import (
    claim_templates,
)
from app.api.routes import integrity
from app.api.routes import (
    integrity_alerts,
)
from app.api.routes import (
    integrity_alert_feed,
)
from app.api.routes.dashboard_summary import (
    router as dashboard_summary_router
)
from app.api.routes.evidence_analytics import (
    router as evidence_analytics_router,
)
from app.api.routes import external_reviews
from app.api.routes import evidence_graph
from app.api.routes.trust_scores import (
    router as trust_scores_router,
)
from app.api.routes.reports import (
    router as reports_router,
)

from app.api.routes import dashboard_executive
from app.api.routes import dashboard_summary

from app.api.routes import aurum

from app.api.routes import governance

from app.api.routes.authorization import (
    router as authorization_router,
)

from app.api.routes import investigations

from app.api.routes import evidence_acquisition

from app.api.routes import evidence_registry_v2

from app.api.routes import provider_connections

from app.api.routes.claim_operations_v2 import (
    router as claim_operations_v2_router,
)

from app.api.routes.public_verification_v2 import (
    router as public_verification_v2_router,
)

from app.core.rate_limit import limiter

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler


from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

ENV_FILE = BASE_DIR.parent / ".env"

if not ENV_FILE.exists():
    ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)


# =========================
# SENTRY
# =========================

SENTRY_DSN = os.getenv("SENTRY_DSN")

if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,

        integrations=[
            FastApiIntegration(),
            SqlalchemyIntegration(),
        ],

        traces_sample_rate=1.0,

        profiles_sample_rate=1.0,

        send_default_pii=False,

        environment=os.getenv("ENVIRONMENT", "development"),
    )


# =========================
# APP INIT
# =========================
app = FastAPI(title="Trading Truth Layer API")

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)



# =========================
# CORS (FINAL CLEAN VERSION)
# =========================

origins = os.getenv(
    "CORS_ALLOW_ORIGINS",
    ",".join([
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "https://tradingtruthlayer.com",
        "https://www.tradingtruthlayer.com",
        "https://trading-truth-layer.vercel.app",
    ])
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.api.routes import public

from app.api.routes import report_registry



# =========================
# APPLICATION STARTUP
# =========================

@app.on_event("startup")
def on_startup():
    print("=== STARTING APPLICATION ===", flush=True)
    print(
        "Database schema/bootstrap operations are handled explicitly "
        "via app.core.bootstrap.",
        flush=True,
    )

# =========================
# ROUTES
# =========================

app.include_router(verify.router)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(
    dashboard_summary_router
)
app.include_router(
    authorization_router,
)


# ALL WORKSPACE APIs MUST BE UNDER /api
app.include_router(workspaces_router, prefix="/api")
app.include_router(trades_router, prefix="/api")
app.include_router(claim_schemas_router, prefix="/api")

# ============================================================
# UCS V2 CANONICAL CLAIM READ MODEL
# ============================================================

app.include_router(
    claim_operations_v2_router,
    prefix="/api",
)

app.include_router(
    public_verification_v2_router,
    prefix="/api",
)

app.include_router(imports_router, prefix="/api")
app.include_router(audit_router, prefix="/api")
app.include_router(invites_router, prefix="/api")
app.include_router(billing_router, prefix="/api")
app.include_router(platform_router, prefix="/api")
app.include_router(claim_disputes_router, prefix="/api")
app.include_router(dashboard_router, prefix="/api")
app.include_router(public.router, prefix="/api")
#
# Canonical Institutional Report Registry
#
app.include_router(
    report_registry.router,
)
app.include_router(aurum.router)
app.include_router(
    evidence_registry.router,
    prefix="/api",
    tags=["Evidence Registry"],
)
app.include_router(
    evidence_records.router,
    prefix="/api",
    tags=["Evidence Records"],
)
app.include_router(
    import_batches.router,
    prefix="/api",
    tags=["Import Batches"],
)
app.include_router(
    claim_schema_presets.router,
    prefix="/api",
    tags=["Claim Presets"],
)
app.include_router(
    claim_templates.router,
    prefix="/api",
    tags=["Claim Templates"],
)
app.include_router(
    integrity.router,
    prefix="/api",
)
app.include_router(
    integrity_alerts.router,
    prefix="/api",
)
app.include_router(
    integrity_alert_feed.router,
    prefix="/api",
)
app.include_router(
    dashboard_executive.router,
    prefix="/api",
)
app.include_router(
    dashboard_summary.router,
    prefix="/api",
)
app.include_router(
    evidence_analytics_router,
    prefix="/api",
)
app.include_router(
    external_reviews.router,
    prefix="/api",
)
app.include_router(
    trust_scores_router,
    prefix="/api",
)
app.include_router(
    evidence_graph.router,
    prefix="/api",
)
app.include_router(
    reports_router,
    prefix="/api",
)
app.include_router(
    governance.router,
    prefix="/api",
)
app.include_router(
    investigations.router,
    prefix="/api",
)
app.include_router(
    evidence_acquisition.router,
    prefix="/api",
)
app.include_router(
    evidence_acquisition.bridge_router,
    prefix="/api",
)
app.include_router(
    evidence_registry_v2.router,
    prefix="/api",
)
app.include_router(
    provider_connections.router,
    prefix="/api",
)


# IMPORTANT: prefix for API routes
app.include_router(
    workspace_members.router,
    prefix="/api",
)

# =========================
# BASIC ENDPOINTS
# =========================
@app.get("/")
def root():
    return {"message": "Trading Truth Layer API is running"}


@app.get("/health")
def health():
    return {"status": "ok"}
