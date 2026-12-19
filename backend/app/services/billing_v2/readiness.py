from __future__ import annotations

from urllib.parse import urlsplit
from typing import Any, Iterable


_REQUIRED_PAID_PRICE_TERMS = frozenset(
    (plan_key, interval)
    for plan_key in ("professional", "firm", "institutional")
    for interval in ("month", "year")
)


def _secret_text(value: Any) -> str:
    if value is None:
        return ""
    getter = getattr(value, "get_secret_value", None)
    candidate = getter() if callable(getter) else value
    return str(candidate or "").strip()


def paddle_v2_host_matches_environment(environment: str, base_url: str) -> bool:
    normalized_environment = str(environment or "").strip().lower()
    expected_hosts = {
        "sandbox": "sandbox-api.paddle.com",
        "production": "api.paddle.com",
    }
    expected_host = expected_hosts.get(normalized_environment)
    if expected_host is None:
        return False
    try:
        parsed = urlsplit(str(base_url or "").rstrip("/"))
        base_port = parsed.port
    except (TypeError, ValueError):
        return False
    return bool(
        parsed.scheme == "https"
        and parsed.hostname == expected_host
        and base_port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and parsed.path in {"", "/"}
        and not parsed.query
        and not parsed.fragment
    )


def checkout_activation_diagnostics(
    rows: Iterable[dict],
    *,
    billing_v2_enabled: bool,
    entitlements_v2_enabled: bool,
    usage_metering_v2_enabled: bool,
    billing_processor_enabled: bool,
    public_pricing_operational_attested: bool,
    paddle_api_key: Any,
    paddle_webhook_secret: Any,
    legacy_paddle_api_key: Any = None,
    legacy_paddle_webhook_secret: Any = None,
    paddle_environment: str,
    paddle_api_base_url: str,
) -> dict[str, Any]:
    """Return safe, non-secret blocker codes for the fail-closed checkout gate.

    This function deliberately never returns credential content, prefixes,
    hashes, lengths or other credential-derived material. Callers may safely
    write its blocker codes to the application log for operational diagnosis.
    """
    catalogue_rows = list(rows)
    available_terms = {
        (
            str(row.get("plan_key", "")).strip().lower(),
            str(row.get("billing_interval", "")).strip().lower(),
        )
        for row in catalogue_rows
    }
    v2_api_key = _secret_text(paddle_api_key)
    v2_webhook_secret = _secret_text(paddle_webhook_secret)
    legacy_api_key = _secret_text(legacy_paddle_api_key)
    legacy_webhook_secret = _secret_text(legacy_paddle_webhook_secret)

    blockers: list[str] = []
    if len(catalogue_rows) != len(_REQUIRED_PAID_PRICE_TERMS) or available_terms != _REQUIRED_PAID_PRICE_TERMS:
        blockers.append("paid_catalogue_terms_incomplete")
    if not all(str(row.get("currency", "")).strip().upper() == "USD" for row in catalogue_rows):
        blockers.append("paid_catalogue_currency_mismatch")

    def has_positive_amount(row: dict) -> bool:
        try:
            return int(row.get("amount_minor", 0) or 0) > 0
        except (TypeError, ValueError, OverflowError):
            return False

    if not all(has_positive_amount(row) for row in catalogue_rows):
        blockers.append("paid_catalogue_amount_invalid")
    if not billing_v2_enabled:
        blockers.append("billing_v2_disabled")
    if not entitlements_v2_enabled:
        blockers.append("entitlements_v2_disabled")
    if not usage_metering_v2_enabled:
        blockers.append("usage_metering_v2_disabled")
    if not billing_processor_enabled:
        blockers.append("billing_processor_disabled")
    if not public_pricing_operational_attested:
        blockers.append("public_pricing_operational_attestation_missing")
    if not v2_api_key:
        blockers.append("paddle_v2_api_key_missing")
    if not v2_webhook_secret:
        blockers.append("paddle_v2_webhook_secret_missing")
    if legacy_api_key and v2_api_key == legacy_api_key:
        blockers.append("legacy_api_key_collision")
    if legacy_webhook_secret and v2_webhook_secret == legacy_webhook_secret:
        blockers.append("legacy_webhook_secret_collision")
    if not paddle_v2_host_matches_environment(paddle_environment, paddle_api_base_url):
        blockers.append("paddle_v2_host_environment_mismatch")

    return {
        "ready": not blockers,
        "blocking_reasons": blockers,
    }


def checkout_activation_ready(
    rows: Iterable[dict],
    *,
    billing_v2_enabled: bool,
    entitlements_v2_enabled: bool,
    usage_metering_v2_enabled: bool,
    billing_processor_enabled: bool,
    public_pricing_operational_attested: bool,
    paddle_api_key: Any,
    paddle_webhook_secret: Any,
    legacy_paddle_api_key: Any = None,
    legacy_paddle_webhook_secret: Any = None,
    paddle_environment: str,
    paddle_api_base_url: str,
) -> bool:
    """Fail-closed public/checkout readiness decision.

    The explicit operational attestation is a release control, not a substitute
    for the other runtime flags, Paddle credential presence, exact host match or
    complete six-term published catalogue.
    """
    return bool(
        checkout_activation_diagnostics(
            rows,
            billing_v2_enabled=billing_v2_enabled,
            entitlements_v2_enabled=entitlements_v2_enabled,
            usage_metering_v2_enabled=usage_metering_v2_enabled,
            billing_processor_enabled=billing_processor_enabled,
            public_pricing_operational_attested=public_pricing_operational_attested,
            paddle_api_key=paddle_api_key,
            paddle_webhook_secret=paddle_webhook_secret,
            legacy_paddle_api_key=legacy_paddle_api_key,
            legacy_paddle_webhook_secret=legacy_paddle_webhook_secret,
            paddle_environment=paddle_environment,
            paddle_api_base_url=paddle_api_base_url,
        )["ready"]
    )
