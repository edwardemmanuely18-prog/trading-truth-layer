import os
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_PROCESS_DATABASE_SERVICE = str(os.environ.get("TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
_PROCESS_SECRET_SERVICES = {"notifications_dispatcher", "notifications_source_projector", "trust_intelligence_projection_worker", "ucs_materialization_worker"}
_REPOSITORY_ENV_FILE = _BACKEND_ROOT.parent / ".env"
_SETTINGS_ENV_OVERRIDE = str(os.environ.get("TTL_SETTINGS_ENV_FILE", "") or "").strip()

if _SETTINGS_ENV_OVERRIDE:
    _DEFAULT_SETTINGS_ENV_FILE = Path(_SETTINGS_ENV_OVERRIDE).expanduser().resolve()
    if not _DEFAULT_SETTINGS_ENV_FILE.is_file() and _PROCESS_DATABASE_SERVICE not in _PROCESS_SECRET_SERVICES:
        raise RuntimeError("TTL_SETTINGS_ENV_FILE_NOT_FOUND")
else:
    _DEFAULT_SETTINGS_ENV_FILE = (
        _REPOSITORY_ENV_FILE
        if _REPOSITORY_ENV_FILE.is_file()
        else _BACKEND_ROOT / ".env"
    )

# Notifications dispatcher and source projector are process-secret-only. Neither
# process reads the shared repository/backend .env. For other services, an explicit
# TTL_SETTINGS_ENV_FILE selects a separate configuration source.
_SETTINGS_ENV_FILE = (
    None
    if _PROCESS_DATABASE_SERVICE in _PROCESS_SECRET_SERVICES
    else _DEFAULT_SETTINGS_ENV_FILE
)


class Settings(BaseSettings):
    DATABASE_URL: str

    # Set per process: api, market_environment_worker, iec_dispatcher, billing_processor, notifications_dispatcher, notifications_source_projector, trust_intelligence_projection_worker, or ucs_materialization_worker.
    TTL_DATABASE_SERVICE: str = "api"

    # Closed until additive SQL, worker runtime and acceptance gates are ready.
    TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED: bool = False
    TTL_UCS_MATERIALIZATION_WORKER_ENABLED: bool = False
    TTL_UCS_MATERIALIZATION_WORKER_POLL_SECONDS: float = 5.0

    # Read-only GitHub token used to inspect the pinned IBKR bridge release metadata.
    # Keep this secret out of logs, response payloads, and cache keys.
    TTL_GITHUB_ACTIONS_READ_TOKEN: SecretStr | None = None

    # Feedback Centre V1 routes remain closed until the acceptance database,
    # RLS contracts and FC-P02 release gate have been verified.
    TTL_FEEDBACK_CENTRE_V1_ENABLED: bool = False

    # Explicit verified reviewer account for the one-time TTL staff-access bootstrap.
    # This is deliberately not inferred from workspace ownership or legacy User.role.
    TTL_FEEDBACK_ACCESS_BOOTSTRAP_REVIEWER_USER_ID: int | None = None

    # Customer attachment upload is independently closed until private bucket,
    # malware scanner and an approved configurable retention policy pass preflight.
    TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED: bool = False
    TTL_FEEDBACK_ATTACHMENT_STORAGE_PROVIDER: Literal["BACKBLAZE_B2", "AWS_S3"] = "BACKBLAZE_B2"

    # Dedicated, deletable attachment bucket. Never reuse the immutable artifact bucket/key.
    TTL_FEEDBACK_ATTACHMENT_B2_BUCKET: str | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_REGION: str | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_ENDPOINT_URL: str | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_APPLICATION_KEY_ID: str | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_APPLICATION_KEY: SecretStr | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_KEY_BUCKET: str | None = None
    TTL_FEEDBACK_ATTACHMENT_B2_KEY_NAME_PREFIX: str | None = None

    # Optional AWS S3 provider for deployments that explicitly select AWS_S3.
    TTL_FEEDBACK_ATTACHMENT_STORAGE_BUCKET: str | None = None
    TTL_FEEDBACK_ATTACHMENT_STORAGE_REGION: str | None = None
    TTL_FEEDBACK_ATTACHMENT_EXPECTED_BUCKET_OWNER: str | None = None

    # Retention clock begins only when governed feedback closure is recorded.
    TTL_FEEDBACK_ATTACHMENT_RETENTION_POLICY_CODE: str | None = None
    TTL_FEEDBACK_ATTACHMENT_RETENTION_DAYS: int | None = None

    # ClamAV daemon must be reachable over a private network connection.
    TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST: str | None = None
    TTL_FEEDBACK_ATTACHMENT_CLAMAV_PORT: int = 3310
    TTL_FEEDBACK_ATTACHMENT_CLAMAV_TIMEOUT_SECONDS: float = 15.0

    # Dedicated Notifications V2 dispatcher. Disabled until the worker role and secret are provisioned.
    TTL_NOTIFICATIONS_DISPATCHER_ENABLED: bool = False
    TTL_NOTIFICATIONS_DISPATCHER_POLL_SECONDS: float = 5.0
    TTL_NOTIFICATIONS_DISPATCHER_LEASE_SECONDS: int = 180

    # External IEAN invitation delivery shares the notifications dispatcher
    # process identity but has an independent closed-by-default switch and a
    # stable Fernet key. The same key must be available to the API process for
    # enqueue encryption and to the dispatcher process for decryption.
    TTL_IEAN_INVITATION_DISPATCH_ENABLED: bool = False
    TTL_IEAN_INVITATION_ENCRYPTION_KEY: SecretStr | None = None

    # Dedicated Notifications source-outbox projector. Disabled through implementation,
    # local acceptance, database preflight and non-production integration testing.
    TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED: bool = False
    TTL_NOTIFICATIONS_SOURCE_PROJECTOR_POLL_SECONDS: float = 5.0
    TTL_NOTIFICATIONS_SOURCE_PROJECTOR_LEASE_SECONDS: int = 120
    TTL_NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE: int = 25

    # Dedicated Trust Intelligence workspace projection. Enable only after the
    # additive database schema, RLS, worker role and acceptance checks are complete.
    TTL_TI_WORKSPACE_PROJECTION_ENABLED: bool = False
    TTL_TI_WORKSPACE_PROJECTION_WORKER_ENABLED: bool = False
    TTL_TI_WORKSPACE_PROJECTION_POLL_SECONDS: float = 5.0
    TTL_TI_WORKSPACE_PROJECTION_LEASE_SECONDS: int = 600

    APP_NAME: str = "Trading Truth Layer API"
    # Safe default for hosted deployments. Local development must explicitly set APP_ENV=development.
    APP_ENV: str = "production"
    # Backward-compatible deployment environment override. When unset, APP_ENV is
    # authoritative; this removes the previous split between APP_ENV and ENVIRONMENT.
    ENVIRONMENT: str | None = None

    # IEC transport and acquisition controls. Security-sensitive switches default closed.
    TTL_IEC_GENERAL_ACQUISITION_ENABLED: bool = False
    TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV: bool = False
    TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS: int | None = None
    TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP: bool = False
    TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS: str = ""
    # Optional additional restriction for HTTPS endpoints. Empty means use the
    # tenant-scoped persisted connection plus DNS/IP/TLS policy, not unrestricted URL trust.
    TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS: str = ""
    TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS: bool = False
    TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE: bool = False
    # Stable deployment-managed key shared by all IEC workspaces and API instances.
    # SecretStr prevents accidental disclosure through settings representations.
    TTL_IEC_CURSOR_ENCRYPTION_KEY: SecretStr | None = None

    # TTL's shared cTrader Open API application credentials. Client secret is
    # SecretStr and is never returned to workspace users or included in UI payloads.
    CTRADER_CLIENT_ID: str | None = None
    CTRADER_CLIENT_SECRET: SecretStr | None = None
    # Comma-separated exact cTrader callbacks. Local loopback HTTP entries are
    # eligible only when the effective environment is local/development.
    CTRADER_OAUTH_REDIRECT_URIS: str | None = None
    # Backward-compatible single-callback fallback when the plural allowlist is unset.
    CTRADER_OAUTH_REDIRECT_URI: str | None = None

    # Provider Enrollment V2 stays disabled until staged schema and provider acceptance.
    PROVIDER_ENROLLMENT_ENABLED: bool = False
    PROVIDER_ENROLLMENT_REFERENCE_KEY: SecretStr | None = None
    # TradeStation stays blocked until explicit external SaaS/read-only approval.
    TRADESTATION_PUBLIC_SAAS_APPROVED: bool = False

    # Dedicated stable HMAC key for one-time cTrader OAuth state signing.
    # Keep identical across API instances; do not reuse the token encryption key.
    CTRADER_OAUTH_STATE_SIGNING_KEY: SecretStr | None = None

    # Stable deployment-managed key for encrypted cTrader OAuth access/refresh
    # token bundles. Must be shared by all API instances and never rotated
    # without a planned re-encryption of persisted cTrader token envelopes.
    CTRADER_TOKEN_ENCRYPTION_KEY: SecretStr | None = None

    SECRET_KEY: str = "change-this-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7

    FRONTEND_BASE_URL: str = "https://www.tradingtruthlayer.com"

    RESEND_API_KEY: str | None = None
    # Svix signing secret for the dedicated Resend Notifications V2 webhook endpoint.
    RESEND_WEBHOOK_SECRET: SecretStr | None = None

    EMAIL_FROM: str = "noreply@tradingtruthlayer.com"

    SUPPORT_EMAIL: str = "support@tradingtruthlayer.com"

    EMAIL_VERIFICATION_EXPIRE_MINUTES: int = 60 * 24

    PASSWORD_RESET_EXPIRE_MINUTES: int = 60
    PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS: int = 300

    STRIPE_BILLING_ENABLED: bool = False
    STRIPE_SECRET_KEY: str | None = None
    STRIPE_PUBLISHABLE_KEY: str | None = None
    STRIPE_WEBHOOK_SECRET: str | None = None

    PADDLE_BILLING_ENABLED: bool = False
    PADDLE_API_KEY: str | None = None
    PADDLE_WEBHOOK_SECRET: str | None = None
    PADDLE_API_BASE_URL: str = "https://api.paddle.com"  # V1 compatibility only

    # Billing V2 has independent deployment controls and secret names.
    TTL_BILLING_V2_ENABLED: bool = False
    # V1 billing router contains a known unauthenticated workspace billing read; keep disabled by default.
    TTL_BILLING_V1_COMPATIBILITY_ENABLED: bool = False
    PADDLE_V2_API_KEY: str | None = None
    PADDLE_V2_WEBHOOK_SECRET: str | None = None
    # V2 defaults to Paddle sandbox. Production requires an explicit environment
    # choice and an exactly matching official API host.
    TTL_PADDLE_V2_ENVIRONMENT: Literal["sandbox", "production"] = "sandbox"
    PADDLE_V2_API_BASE_URL: str = "https://sandbox-api.paddle.com"
    PADDLE_V2_API_TIMEOUT_SECONDS: float = 15.0
    # Dedicated Paddle processor. Both controls remain disabled until the
    # database role, commercial catalogue and Paddle credentials are approved.
    TTL_BILLING_PROCESSOR_ENABLED: bool = False
    # Explicit release attestation. Enable only after commercial approval, worker
    # acceptance, Paddle sandbox/live verification and controlled rollout sign-off.
    TTL_BILLING_PUBLIC_PRICING_OPERATIONAL: bool = False
    # Temporary Live acceptance gate. It authorizes one exact workspace only and never changes public pricing readiness.
    TTL_BILLING_LIVE_ACCEPTANCE_MODE_ENABLED: bool = False
    TTL_BILLING_LIVE_ACCEPTANCE_WORKSPACE_ID: str = ""
    # Payment recovery grace is configurable; default is 72 hours for acceptance.
    # Production value must be explicitly reviewed during Batch 5 promotion.
    TTL_BILLING_PAST_DUE_GRACE_HOURS: int = 0
    TTL_ENTITLEMENTS_V2_ENABLED: bool = False
    # Separate release gate for approved workspace plan grant materialization.
    TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED: bool = False
    TTL_USAGE_METERING_V2_ENABLED: bool = False
    TTL_USAGE_MAINTENANCE_BATCH_SIZE: int = 250
    TTL_USAGE_MAINTENANCE_POLL_SECONDS: float = 30.0
    TTL_PADDLE_WEBHOOK_BODY_MAX_BYTES: int = 262144
    TTL_PADDLE_WEBHOOK_TOLERANCE_SECONDS: int = 5
    TTL_BILLING_PROCESSOR_BATCH_SIZE: int = 10
    TTL_BILLING_PROCESSOR_POLL_SECONDS: float = 5.0
    TTL_BILLING_PROCESSOR_LEASE_SECONDS: int = 180
    TTL_BILLING_PROCESSOR_MAX_ATTEMPTS: int = 12
    # Optional no-extra-service-cost processor mode for the existing API host.
    TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED: bool = False
    TTL_BILLING_PROCESSOR_DATABASE_URL: SecretStr | None = None
    TTL_BILLING_FREE_PLAN_PROCESSOR_POLL_SECONDS: float = 30.0

    LEMON_BILLING_ENABLED: bool = False
    LEMON_API_KEY: str | None = None
    LEMON_STORE_ID: str | None = None
    LEMON_WEBHOOK_SECRET: str | None = None
    LEMON_API_BASE_URL: str = "https://api.lemonsqueezy.com/v1"
    LEMON_WEBHOOK_URL: str | None = None
    LEMON_TEST_MODE: bool = True

    MANUAL_BILLING_ENABLED: bool = True

    MANUAL_PAYMENT_METHOD: str | None = None
    MANUAL_PAYMENT_ACCOUNT_NAME: str | None = None
    MANUAL_PAYMENT_ACCOUNT_NUMBER: str | None = None
    MANUAL_PAYMENT_BANK_NAME: str | None = None
    MANUAL_PAYMENT_PHONE_NUMBER: str | None = None
    MANUAL_PAYMENT_NOTES: str | None = None

    model_config = SettingsConfigDict(
        # Resolve the backend environment file relative to this module rather than
        # the process working directory. This keeps API and worker processes on
        # the same configuration source while process environment still wins.
        env_file=_SETTINGS_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )


    @property
    def environment_name(self) -> str:
        """Return the canonical deployment environment, failing closed.

        ENVIRONMENT remains a compatibility override for existing deployments;
        APP_ENV is authoritative when that override is absent. Unknown values are
        treated as production rather than enabling local-only paths.
        """
        raw = str(self.ENVIRONMENT or self.APP_ENV or "production").strip().lower()
        aliases = {"dev": "development", "prod": "production"}
        value = aliases.get(raw, raw)
        allowed = {"local", "development", "test", "staging", "production"}
        return value if value in allowed else "production"

    def iec_runtime_environment(self) -> dict[str, str]:
        """Return normalized typed IEC controls as strings for legacy policy helpers."""
        values = {
            "ENVIRONMENT": self.environment_name,
            "TTL_IEC_GENERAL_ACQUISITION_ENABLED": str(self.TTL_IEC_GENERAL_ACQUISITION_ENABLED).lower(),
            "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV": str(self.TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV).lower(),
            "TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP": str(self.TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP).lower(),
            "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS": self.TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS or "",
            "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS": self.TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS or "",
            "TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS": str(self.TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS).lower(),
            "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": str(self.TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE).lower(),
        }
        if self.TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS is not None:
            values["TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS"] = str(self.TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS)
        return values


settings = Settings()


def get_iec_runtime_environment() -> dict[str, str]:
    """Return a defensive copy of canonical IEC deployment settings."""
    return settings.iec_runtime_environment()
