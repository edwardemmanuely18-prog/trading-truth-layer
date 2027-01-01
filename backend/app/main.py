import os
import math
import logging

from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
_SETTINGS_ENV_OVERRIDE = str(os.environ.get("TTL_SETTINGS_ENV_FILE", "") or "").strip()

if _SETTINGS_ENV_OVERRIDE:
    ENV_FILE = Path(_SETTINGS_ENV_OVERRIDE).expanduser().resolve()
    if not ENV_FILE.is_file():
        raise RuntimeError("TTL_SETTINGS_ENV_FILE_NOT_FOUND")
else:
    ENV_FILE = BASE_DIR.parent / ".env"
    if not ENV_FILE.exists():
        ENV_FILE = BASE_DIR / ".env"

# Explicit process configuration wins. Without TTL_SETTINGS_ENV_FILE, the
# existing repository/backend .env resolution remains unchanged.
load_dotenv(ENV_FILE, override=False)

from app.process_memory_diagnostics import emit_process_memory_snapshot as _emit_startup_memory
_emit_startup_memory("configuration_loaded")

from app.core.sensitive_data import (
    SensitiveAccessLogFilter,
    redact_sentry_breadcrumb,
    redact_sentry_event,
)

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text

from app.core.db import Base, engine, SessionLocal
from app.core.config import settings
from app.services.entitlements_v2.contracts import EntitlementError

from app.services.authentication_v2.sessions import (
    is_valid_session_cookie,
    session_cookie_name,
    verify_csrf_token,
)

from app.services.currency.currency_bootstrap_service import (
    CurrencyBootstrapService,
)

from app.services.currency.currency_synchronization_service import (
    CurrencySynchronizationService,
)

_emit_startup_memory("core_services_loaded")

# Import models so SQLAlchemy registers them
from app.models import (
    Workspace,
    Trade,
    ClaimSchema,
    ImportBatch,
    AuditEvent,
    User,
    UserAuthSecret,
    UserEmailVerificationToken,
    UserPasswordResetToken,
    UserDocumentAcceptance,
    WorkspaceMembership,
    WorkspaceInvite,
    ClaimDispute,
    BrokerConnection,
    ExternalParticipant,
    IEANEvidenceRequest,
    IEANInvitation,
    IEANSubmission,
    IEANSubmissionSession,
)
from app.models.import_job import ImportJob

_emit_startup_memory("models_loaded")

# Routers
from app.api.routes import verify
from app.api.routes.health import router as health_router
from app.api.routes.auth import router as auth_router
from app.api.routes.workspaces import router as workspaces_router
from app.api.routes.workspace_settings_v2 import router as workspace_settings_v2_router
from app.api.routes.notifications_v2 import router as notifications_v2_router
from app.api.routes.resend_webhooks_v2 import router as resend_notifications_webhooks_v2_router
from app.api.routes.feedback_centre_v1 import router as feedback_centre_v1_router
from app.api.routes.trades import router as trades_router
from app.api.routes.claim_schemas import router as claim_schemas_router
from app.api.routes.imports import router as imports_router
from app.api.routes.audit import router as audit_router
from app.api.routes.invites import router as invites_router, workspace_invites_router
from app.api.routes.members_v2 import router as members_v2_router
from app.api.routes.roles_v2 import router as roles_v2_router
from app.api.routes.billing_v2 import router as billing_v2_router
from app.api.routes.billing_v2 import paddle_webhook_compat_router
from app.api.routes.entitlements_v2 import router as entitlements_v2_router
from app.api.routes.platform import router as platform_router
from app.api.routes.platform_owner_control_v1 import router as platform_owner_control_v1_router
from app.api.routes.claim_disputes import router as claim_disputes_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes import workspace_members

_emit_startup_memory("core_workspace_routes_loaded")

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

_emit_startup_memory("reports_and_pdf_routes_loaded")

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

from app.api.routes import provider_reporting

from app.api.routes import administration_v2
from app.api.routes import api_client_management_v2
from app.api.routes import iean_external

from app.api.routes import provider_source_context

from app.api.routes import institutional_evidence_connectivity

from app.api.routes import institutional_accounts

_emit_startup_memory("governance_and_integration_routes_loaded")

from app.api.routes.claim_operations_v2 import (
    router as claim_operations_v2_router,
)

_emit_startup_memory("claim_operations_routes_loaded")

from app.api.routes.public_verification_v2 import (
    router as public_verification_v2_router,
)
from app.api.routes.public_report_verification_v2 import (
    router as public_report_verification_v2_router,
)

from app.api.routes.ucs_audit_v2 import (
    router as ucs_audit_v2_router,
)

_emit_startup_memory("verification_and_audit_routes_loaded")

from app.api.routes import investigation_center_v2

from app.api.routes.artifact_integrity_assurance_v2 import (
    router as artifact_integrity_assurance_v2_router,
)

_emit_startup_memory("assurance_routes_loaded")

from app.api.routes import temporal_trust_v2

from app.api.routes import trust_intelligence_v2
from app.api.routes import dashboard_v2
from app.api.routes.public_trust_layer_v2 import router as public_trust_layer_v2_router
from app.api.routes.institutional_profile_intelligence_v2 import router as institutional_profile_intelligence_v2_router
from app.api.routes.ptl_account_intelligence_v2 import router as ptl_account_intelligence_v2_router
from app.api.routes.ptl_entity_discovery_v2 import router as ptl_entity_discovery_v2_router
from app.api.routes.ptl_governance_v2 import router as ptl_governance_v2_router
from app.api.routes.ptl_recipient_access_v2 import router as ptl_recipient_access_v2_router

_emit_startup_memory("ptl_routes_loaded")

# BEGIN MARKET ENVIRONMENT V2 ROUTER
from app.services.market_environment.api.routes import router as market_environment_router
from app.api.routes.event_intelligence_v2 import router as event_intelligence_v2_router
# END MARKET ENVIRONMENT V2 ROUTER

_emit_startup_memory("market_environment_routes_loaded")

from app.core.security import hash_password

from app.core.rate_limit import limiter

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler


_emit_startup_memory("all_router_imports_loaded")



# =========================
# SENTRY
# =========================

# Defense in depth: application-server logs must never print bearer material,
# including legacy IEAN token paths that may still be requested by old links.
_sensitive_access_filter = SensitiveAccessLogFilter()
for _logger_name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_logger_name).addFilter(_sensitive_access_filter)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(_sensitive_access_filter)

def _bounded_sentry_sample_rate(name: str, default: float) -> float:
    """Read a bounded Sentry sample rate with a low-overhead production default."""
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    if not math.isfinite(value):
        return default
    return min(1.0, max(0.0, value))


SENTRY_DSN = os.getenv("SENTRY_DSN")

if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,

        integrations=[
            FastApiIntegration(),
            SqlalchemyIntegration(),
        ],

        traces_sample_rate=_bounded_sentry_sample_rate("TTL_SENTRY_TRACES_SAMPLE_RATE", 0.10),

        profiles_sample_rate=_bounded_sentry_sample_rate("TTL_SENTRY_PROFILES_SAMPLE_RATE", 0.0),

        send_default_pii=False,
        before_send=redact_sentry_event,
        before_send_transaction=redact_sentry_event,
        before_breadcrumb=redact_sentry_breadcrumb,

        environment=settings.environment_name,
    )


# =========================
# APP INIT
# =========================
app = FastAPI(title="Trading Truth Layer API")
_emit_startup_memory("fastapi_app_initialized")
from app.process_memory_diagnostics import ProcessMemoryRequestTelemetryMiddleware
app.add_middleware(ProcessMemoryRequestTelemetryMiddleware)

# TEMPORARY DSH-02E: request-scoped timing for the Dashboard overview route only.
from app.services.dashboard_v2.diagnostics import DashboardDiagnosticsMiddleware
app.add_middleware(DashboardDiagnosticsMiddleware)

# Reclaim unreachable allocations after full UCS claim-read responses only.
# This is threshold-gated and does not run on materialization or other routes.
from app.services.claim_operations_v2.memory_telemetry import UcsReadMemoryReclamationMiddleware
app.add_middleware(
    UcsReadMemoryReclamationMiddleware,
    threshold_mib=460.0,
)


def _normalize_origin(value: str | None) -> str | None:
    if not value:
        return None
    from urllib.parse import urlsplit
    parsed = urlsplit(str(value).strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _trusted_frontend_origins() -> set[str]:
    configured = (
        os.getenv("TRUSTED_FRONTEND_ORIGINS")
        or os.getenv("CORS_ALLOW_ORIGINS", "")
    )
    values = [part.strip() for part in str(configured).split(",") if part.strip()]
    values.append(str(getattr(settings, "FRONTEND_BASE_URL", "") or ""))
    environment_name = settings.environment_name
    if environment_name in {"local", "development", "test"}:
        values.extend([
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "https://localhost:3001",
            "http://127.0.0.1:3001",
        ])
    return {origin for origin in (_normalize_origin(item) for item in values) if origin}


def _validate_auth_security_configuration() -> None:
    environment_name = settings.environment_name
    if environment_name in {"local", "development", "test"}:
        return

    secret = str(getattr(settings, "SECRET_KEY", "") or "")
    if len(secret) < 32 or secret in {"<REDACTED_SECRET_DEFAULT>", "secret", "change-me"}:
        raise RuntimeError("P0-B security configuration: set a unique SECRET_KEY of at least 32 characters.")
    session_cookie_secure = os.getenv("SESSION_COOKIE_SECURE", "true").strip().lower() in {"1", "true", "yes", "on"}
    if not session_cookie_secure:
        raise RuntimeError("P0-B security configuration: SESSION_COOKIE_SECURE must be true outside local development.")
    encoded_mfa_key = os.getenv("TTL_MFA_ENCRYPTION_KEY")
    try:
        import base64
        decoded_mfa_key = base64.b64decode(str(encoded_mfa_key or ""), validate=True)
    except Exception as exc:
        raise RuntimeError("P0-B security configuration: TTL_MFA_ENCRYPTION_KEY must be valid Base64.") from exc
    if len(decoded_mfa_key) != 32:
        raise RuntimeError("P0-B security configuration: TTL_MFA_ENCRYPTION_KEY must decode to 32 bytes.")
    frontend_origin = _normalize_origin(getattr(settings, "FRONTEND_BASE_URL", None))
    if not frontend_origin or not frontend_origin.startswith("https://"):
        raise RuntimeError("P0-B security configuration: FRONTEND_BASE_URL must be an HTTPS origin in deployed environments.")
    if not _trusted_frontend_origins():
        raise RuntimeError("P0-B security configuration: no trusted frontend origins are configured.")


def _assert_p0b_database_schema_ready() -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    required_columns = {
        "users": {"auth_version", "age_attested_at", "age_attestation_statement_key"},
        "workspace_invites": {"token", "token_hash", "status"},
        "user_sessions": {
            "id", "user_id", "token_hash", "created_at", "last_seen_at",
            "idle_expires_at", "absolute_expires_at", "revoked_at",
            "revocation_reason", "mfa_verified_at", "ip_address", "user_agent",
            "rotated_from_session_id",
        },
        "user_mfa_authenticators": {
            "id", "user_id", "secret_ciphertext", "key_version", "created_at",
            "enabled_at", "last_used_step",
        },
        "user_mfa_recovery_codes": {
            "id", "user_id", "code_hash", "created_at", "used_at",
        },
        "user_auth_challenges": {
            "id", "user_id", "token_hash", "purpose", "created_at",
            "expires_at", "consumed_at", "attempts", "metadata_json",
        },
        "user_auth_throttles": {
            "key_hash", "failure_count", "window_started_at", "blocked_until", "updated_at",
        },
    }
    # The three C2.3B auth tables are applied through the additive Neon SQL
    # migration. Check them before startup proceeds so PostgreSQL cannot
    # silently create an empty table and invalidate the migration preflight.
    # Runtime startup never creates or alters database schema.
    if getattr(engine.dialect, "name", None) == "postgresql":
        required_columns.update({
            "user_auth_secrets": {"user_id", "password_hash"},
            "user_email_verification_tokens": {"user_id", "token_hash", "expires_at"},
            "user_password_reset_tokens": {"user_id", "token_hash", "expires_at"},
            "user_document_acceptances": {
                "id", "user_id", "document_key", "document_version", "content_sha256",
                "acceptance_type", "acceptance_context", "acceptance_statement_key",
                "locale", "accepted_at", "created_at",
            },
        })

    # These columns were historically patched with ALTER TABLE during API
    # startup. Runtime credentials are intentionally non-DDL; validate them
    # here and require controlled additive migrations when any are missing.
    required_columns.setdefault("workspaces", set()).update({
        "lemon_customer_id", "lemon_subscription_id", "lemon_order_id",
        "lemon_product_id", "lemon_variant_id", "is_internal_workspace",
        "subscription_source",
    })
    required_columns.setdefault("trades", set()).update({
        "trade_fingerprint", "source_system", "strategy_tag", "verification_state",
        "evidence_trust_tier", "ingestion_timestamp",
    })
    required_columns.setdefault("users", set()).update({
        "email_verified", "email_verification_token", "email_verification_expires_at",
        "password_reset_token", "password_reset_expires_at",
    })
    # Platform Feedback Centre notifications are a PLATFORM audience in the
    # shared Notifications V2 receipt/inbox tables. The migration is additive;
    # existing workspace rows and workspace-scoped delivery remain unchanged.
    if (
        getattr(engine.dialect, "name", None) == "postgresql"
        and bool(getattr(settings, "TTL_FEEDBACK_CENTRE_V1_ENABLED", False))
    ):
        required_columns.setdefault("ttl_notification_event_receipts_v2", set()).add("scope_kind")
        required_columns.setdefault("ttl_notifications_inbox_v2", set()).update({
            "scope_kind", "workspace_id", "receipt_id", "recipient_user_id", "template_key",
        })

    # workspace_founder_bootstraps_v2 is intentionally not required until the
    # separately controlled founder-bootstrap database integration is approved.

    missing: list[str] = []
    for table_name, expected_columns in required_columns.items():
        if table_name not in tables:
            missing.append(f"table:{table_name}")
            continue
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        for column_name in sorted(expected_columns - actual_columns):
            missing.append(f"column:{table_name}.{column_name}")
    if missing:
        raise RuntimeError(
            "P0-B/C2.3B database migrations are not installed or are incomplete. Apply and verify "
            "the approved additive Neon SQL migrations before starting this release. Missing: "
            + ", ".join(missing)
        )


@app.middleware("http")
async def p0b_cookie_csrf_guard(request: Request, call_next):
    # Resend is a server-to-server caller. The endpoint is not browser-authenticated;
    # Svix signature verification on the route is its mandatory authentication boundary.
    if request.url.path == "/api/webhooks/resend/notifications-v2":
        return await call_next(request)
    if request.method.upper() in {"GET", "HEAD", "OPTIONS", "TRACE"}:
        return await call_next(request)

    allowed_origins = _trusted_frontend_origins()
    origin_header = request.headers.get("origin")
    referer_header = request.headers.get("referer")
    if origin_header:
        supplied_origin = _normalize_origin(origin_header)
        if supplied_origin not in allowed_origins:
            return JSONResponse(status_code=403, content={"detail": "Untrusted request origin."})
    else:
        supplied_origin = _normalize_origin(referer_header)

    raw_session_token = request.cookies.get(session_cookie_name())
    valid_browser_session = False
    if raw_session_token:
        # A stale/expired cookie must not block a new login because the browser
        # cannot obtain a CSRF token for a session that the server no longer accepts.
        csrf_db = SessionLocal()
        try:
            valid_browser_session = is_valid_session_cookie(csrf_db, raw_session_token)
        finally:
            csrf_db.close()

    if valid_browser_session and raw_session_token:
        if supplied_origin is None or supplied_origin not in allowed_origins:
            return JSONResponse(status_code=403, content={"detail": "A trusted origin is required for session requests."})
        if not verify_csrf_token(raw_session_token, request.headers.get("x-csrf-token")):
            return JSONResponse(status_code=403, content={"detail": "CSRF validation failed."})

    fetch_site = (request.headers.get("sec-fetch-site") or "").lower()
    if not origin_header and fetch_site == "cross-site":
        return JSONResponse(status_code=403, content={"detail": "Cross-site requests are not permitted."})

    return await call_next(request)


app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)

@app.exception_handler(EntitlementError)
async def entitlement_error_handler(request: Request, exc: EntitlementError):
    """Translate governed entitlement and quota failures into stable API errors."""
    return JSONResponse(
        status_code=int(exc.http_status),
        content={"detail": {"code": str(exc.code)}},
    )



# =========================
# CORS (FINAL CLEAN VERSION)
# =========================

origins = sorted(_trusted_frontend_origins())

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.api.routes import public

from app.api.routes import report_registry

_emit_startup_memory("public_and_registry_routes_loaded")

# =========================
# SAFE STARTUP (CRITICAL)
# =========================
@app.on_event("startup")
async def on_startup():
    print("=== STARTING APPLICATION ===", flush=True)
    _emit_startup_memory("startup_entered")

    _validate_auth_security_configuration()
    _assert_p0b_database_schema_ready()
    _emit_startup_memory("database_schema_verified")
    # BEGIN TTL AIV2 DURABLE RUNTIME CONFIGURATION V1
    from app.services.artifact_integrity_v2.runtime_configuration import load_artifact_integrity_runtime_configuration
    _ttl_aiv2_runtime_configuration = load_artifact_integrity_runtime_configuration()
    print(
        "Artifact Integrity runtime configuration source: "
        + str(_ttl_aiv2_runtime_configuration.get("source", "UNKNOWN")),
        flush=True,
    )
    print(
        "Artifact Integrity public report verification mode: "
        + str(_ttl_aiv2_runtime_configuration.get("public_verification_mode", "DISABLED")),
        flush=True,
    )
    # END TTL AIV2 DURABLE RUNTIME CONFIGURATION V1
    # BEGIN TTL ARTIFACT INTEGRITY B2 CLOUDFLARE PROVIDER BOOTSTRAP V1
    from app.services.artifact_integrity_v2.b2_cloudflare_provider_factory import initialize_artifact_integrity_provider
    from app.services.artifact_integrity_v2.database import get_artifact_integrity_session
    _ttl_artifact_integrity_b2cf_status = initialize_artifact_integrity_provider(app, get_artifact_integrity_session)
    print(
        "Artifact Integrity Backblaze B2 / Cloudflare Worker startup status: "
        + str(_ttl_artifact_integrity_b2cf_status.get("provider_status", "UNKNOWN")),
        flush=True,
    )
    _emit_startup_memory("artifact_integrity_provider_initialized")
    # END TTL ARTIFACT INTEGRITY B2 CLOUDFLARE PROVIDER BOOTSTRAP V1

    # BEGIN TTL PLAYWRIGHT CHROMIUM PDF RUNTIME V1
    # The Render build command performs the full pinned-browser launch/PDF
    # smoke test. Runtime startup only verifies the provisioned executable;
    # it must not launch a second Chromium process or allocate a PDF workspace
    # on every API restart.
    if os.getenv("RENDER", "").strip().lower() == "true":
        try:
            from app.services.reporting_v2.renderers.browser_runtime import verify_chromium_runtime_installed
            _ttl_chromium_runtime = verify_chromium_runtime_installed()
            os.environ["TTL_PLAYWRIGHT_CHROMIUM_RUNTIME"] = "READY"
            print(
                "TTL Playwright Chromium PDF runtime: READY "
                f"(executable={_ttl_chromium_runtime.executable_path}, build_preflight=PASS)",
                flush=True,
            )
        except Exception as _ttl_chromium_exc:
            os.environ["TTL_PLAYWRIGHT_CHROMIUM_RUNTIME"] = "UNAVAILABLE"
            _ttl_chromium_stage = getattr(
                _ttl_chromium_exc, "stage", "unexpected_startup_failure"
            )
            _ttl_chromium_detail = getattr(
                _ttl_chromium_exc,
                "detail",
                f"error_type={type(_ttl_chromium_exc).__name__}",
            )
            _ttl_chromium_executable = getattr(
                _ttl_chromium_exc, "executable_path", None
            )
            print(
                "TTL Playwright Chromium PDF runtime: UNAVAILABLE "
                f"(stage={_ttl_chromium_stage}, "
                f"error_type={type(_ttl_chromium_exc).__name__}, "
                f"detail={str(_ttl_chromium_detail)[:500]}, "
                f"executable={_ttl_chromium_executable or 'unresolved'}); "
                "PDF generation remains disabled until the browser runtime is provisioned.",
                flush=True,
            )
    # END TTL PLAYWRIGHT CHROMIUM PDF RUNTIME V1
    _emit_startup_memory("chromium_runtime_checked")

    # ===================================================
    # CURRENCY BOOTSTRAP (READ-ONLY APPLICATION STARTUP)
    # ===================================================
    # The application runtime role intentionally has SELECT-only access to
    # currency_rates. External FX synchronization is a privileged maintenance
    # operation and must not run as part of API startup.
    #
    # Startup performs only the existing read-only freshness check. If rates
    # need synchronization, it logs a warning and continues with persisted
    # rates; it does not fetch or write new rates.
    #
    db = SessionLocal()
    try:
        requires_sync = CurrencyBootstrapService.requires_synchronization(db)
        if requires_sync:
            print(
                "Currency rates require synchronization. "
                "Startup synchronization was skipped because the application database role is read-only. "
                "Persisted rates were not modified.",
                flush=True,
            )
        else:
            print(
                "Currency rates already up to date.",
                flush=True,
            )
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        print(
            "Currency bootstrap freshness check failed "
            f"({type(exc).__name__}); continuing application startup.",
            flush=True,
        )
    finally:
        db.close()
    _emit_startup_memory("currency_bootstrap_checked")

    db = SessionLocal()

    try:
        # -------------------------
        # Default workspace provisioning is intentionally excluded from API startup.
        # An RLS-filtered query without a verified user context cannot establish
        # global workspace absence. Existing workspaces are provisioned through
        # a controlled administrative workflow.

        # -------------------------
        # Optional local bootstrap users
        # -------------------------
        # Never seed fixed owner/operator passwords in an application startup path.
        # Local bootstrap requires both an explicit non-production environment and
        # user-supplied credentials. Existing users/memberships are left unchanged.
        environment_name = settings.environment_name
        bootstrap_enabled = os.getenv("TTL_ENABLE_LOCAL_BOOTSTRAP_USERS", "").strip().lower() == "true"
        bootstrap_allowed_environment = environment_name in {"local", "development", "test"}

        if bootstrap_enabled and bootstrap_allowed_environment:
            bootstrap_users = (
                (
                    "TTL_BOOTSTRAP_OWNER_EMAIL",
                    "TTL_BOOTSTRAP_OWNER_PASSWORD",
                    "TTL_BOOTSTRAP_OWNER_NAME",
                    "owner",
                ),
                (
                    "TTL_BOOTSTRAP_OPERATOR_EMAIL",
                    "TTL_BOOTSTRAP_OPERATOR_PASSWORD",
                    "TTL_BOOTSTRAP_OPERATOR_NAME",
                    "operator",
                ),
            )
            for email_key, password_key, name_key, role in bootstrap_users:
                email = os.getenv(email_key, "").strip().lower()
                password = os.getenv(password_key, "")
                if not email or not password:
                    continue

                user = db.query(User).filter_by(email=email).first()
                if user is None:
                    user = User(
                        email=email,
                        name=os.getenv(name_key, role.title()).strip() or role.title(),
                        role=role,
                    )
                    db.add(user)
                    db.flush()
                    db.add(UserAuthSecret(user_id=user.id, password_hash=hash_password(password)))
                    db.commit()
                    db.refresh(user)
                else:
                    secret = db.query(UserAuthSecret).filter_by(user_id=user.id).first()
                    if secret is None:
                        db.add(UserAuthSecret(user_id=user.id, password_hash=hash_password(password)))
                        db.commit()

                membership = (
                    db.query(WorkspaceMembership)
                    .filter_by(workspace_id=1, user_id=user.id)
                    .first()
                )
                if membership is None:
                    db.add(
                        WorkspaceMembership(
                            workspace_id=1,
                            user_id=user.id,
                            role=role,
                        )
                    )
                    db.commit()

    finally:
        db.close()

    # The optional free-plan processor uses its own verified Neon login and pool.
    # API DATABASE_URL and API SessionLocal remain unchanged.
    from app.services.billing_v2.processor.embedded_runtime import (
        start_embedded_billing_processor,
    )
    _emit_startup_memory("billing_processor_imported")
    start_embedded_billing_processor(app)
    _emit_startup_memory("billing_processor_started")
    _emit_startup_memory("startup_complete")


# BEGIN TTL ARTIFACT INTEGRITY B2 CLOUDFLARE PROVIDER SHUTDOWN V1
@app.on_event("shutdown")
def shutdown_ttl_artifact_integrity_b2_cloudflare_provider():
    # Drain already accepted UCS materializations before provider and DB pools
    # are closed. The wait is bounded to fit inside the API server's shutdown
    # window; any unfinished request remains durable and lease-fenced for retry.
    try:
        from app.api.routes.claim_operations_v2 import drain_materialization_executor

        pending_materializations = drain_materialization_executor(timeout_seconds=20)
        if pending_materializations:
            print(
                "[UCS DEBUG][SHUTDOWN] materializations still pending after bounded drain: "
                f"{pending_materializations}",
                flush=True,
            )
    except Exception as exc:
        print(
            "[UCS DEBUG][SHUTDOWN] materialization drain failed "
            f"(error_type={type(exc).__name__})",
            flush=True,
        )

    from app.services.billing_v2.processor.embedded_runtime import (
        stop_embedded_billing_processor,
    )
    stop_embedded_billing_processor(app)

    factory = getattr(app.state, "ttl_artifact_integrity_provider_factory_v2", None)
    close = getattr(factory, "close", None)
    from app.services.artifact_integrity_v2.database import dispose_artifact_integrity_database
    try:
        if callable(close):
            close()
    finally:
        dispose_artifact_integrity_database()
# END TTL ARTIFACT INTEGRITY B2 CLOUDFLARE PROVIDER SHUTDOWN V1

# =========================
# ROUTES
# =========================

app.include_router(verify.router)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(
    authorization_router,
)


# ALL WORKSPACE APIs MUST BE UNDER /api
# Register canonical V2 invitation endpoints before legacy workspace routes;
# both routers previously declared /workspaces/{id}/invites and the legacy
# handler exposed plaintext tokens from workspace_invites.
# Register Members V2 before the legacy workspace router so the canonical
# membership endpoints shadow the duplicate V1 paths without touching other
# workspace APIs.
app.include_router(members_v2_router, prefix="/api")
app.include_router(roles_v2_router, prefix="/api")
app.include_router(workspace_invites_router, prefix="/api")
app.include_router(invites_router, prefix="/api")
app.include_router(workspaces_router, prefix="/api")
app.include_router(workspace_settings_v2_router, prefix="/api")
app.include_router(notifications_v2_router, prefix="/api")
# Resend callbacks are provider-authenticated, not browser-session routes.
app.include_router(resend_notifications_webhooks_v2_router, prefix="/api")
# Register Feedback Centre routes for route-coverage inventory and schema checks.
# A router-level dependency returns 404 while the feature flag is disabled; the
# OpenAPI schema also omits these operations until acceptance enables the flag.
app.include_router(feedback_centre_v1_router, prefix="/api")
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
app.include_router(
    public_report_verification_v2_router,
    prefix="/api",
)

app.include_router(
    ucs_audit_v2_router,
    prefix="/api",
)

app.include_router(investigation_center_v2.router, prefix="/api")
app.include_router(artifact_integrity_assurance_v2_router, prefix="/api")


# BEGIN MARKET ENVIRONMENT V2 ROUTE
app.include_router(market_environment_router, prefix="/api")
app.include_router(event_intelligence_v2_router, prefix="/api")
# END MARKET ENVIRONMENT V2 ROUTEfix="/api")

app.include_router(
    temporal_trust_v2.router,
    prefix="/api",
)

app.include_router(
   trust_intelligence_v2.router,
    prefix="/api",
)
app.include_router(dashboard_v2.router, prefix="/api")


# Public Trust Layer profile, publication governance and opaque recipient access.
app.include_router(public_trust_layer_v2_router, prefix="/api")
app.include_router(institutional_profile_intelligence_v2_router, prefix="/api")
app.include_router(ptl_account_intelligence_v2_router, prefix="/api")
app.include_router(ptl_entity_discovery_v2_router, prefix="/api")
app.include_router(ptl_governance_v2_router, prefix="/api")
app.include_router(ptl_recipient_access_v2_router, prefix="/api")


app.include_router(imports_router, prefix="/api")
app.include_router(audit_router, prefix="/api")
# Keep Paddle's pre-V2 configured webhook URL alive, but dispatch it to the
# V2 signature-verified event inbox. Register it before optional V1 routes so
# the configured callback URL always resolves to V2 signature verification.
app.include_router(paddle_webhook_compat_router, prefix="/api")
# V1 Billing is opt-in compatibility only. It contains a legacy unauthenticated
# workspace billing read and must remain disabled unless an explicitly reviewed
# migration requires it temporarily.
if bool(getattr(settings, "TTL_BILLING_V1_COMPATIBILITY_ENABLED", False)):
    from app.api.routes.billing import router as billing_router
    app.include_router(billing_router, prefix="/api")
app.include_router(billing_v2_router, prefix="/api")
app.include_router(entitlements_v2_router, prefix="/api")
app.include_router(platform_router, prefix="/api")
app.include_router(platform_owner_control_v1_router, prefix="/api")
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
    administration_v2.router,
    prefix="/api",
)
app.include_router(
    api_client_management_v2.router,
    prefix="/api",
)

app.include_router(
    iean_external.router,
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
app.include_router(
    provider_source_context.router,
    prefix="/api",
)

app.include_router(
    institutional_evidence_connectivity.router,
    prefix="/api",
)
app.include_router(
    institutional_accounts.router,
    prefix="/api",
)
app.include_router(
    provider_reporting.router,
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