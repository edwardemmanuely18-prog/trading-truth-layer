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
    return bool(
        len(catalogue_rows) == len(_REQUIRED_PAID_PRICE_TERMS)
        and available_terms == _REQUIRED_PAID_PRICE_TERMS
        and all(str(row.get("currency", "")).strip().upper() == "USD" for row in catalogue_rows)
        and all(int(row.get("amount_minor", 0) or 0) > 0 for row in catalogue_rows)
        and billing_v2_enabled
        and entitlements_v2_enabled
        and usage_metering_v2_enabled
        and billing_processor_enabled
        and public_pricing_operational_attested
        and bool(v2_api_key)
        and bool(v2_webhook_secret)
        and (not legacy_api_key or v2_api_key != legacy_api_key)
        and (not legacy_webhook_secret or v2_webhook_secret != legacy_webhook_secret)
        and paddle_v2_host_matches_environment(paddle_environment, paddle_api_base_url)
    )
