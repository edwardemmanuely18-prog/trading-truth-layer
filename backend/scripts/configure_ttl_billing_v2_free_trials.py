from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text

from app.core.config import settings
from app.core.db import SessionLocal
from app.services.billing_v2.paddle.client import (
    PaddleV2APIError,
    PaddleV2Client,
    PaddleV2ConfigurationError,
)


_EXPECTED_TERMS = {
    ("professional", "month"),
    ("professional", "year"),
    ("firm", "month"),
    ("firm", "year"),
    ("institutional", "month"),
    ("institutional", "year"),
}
_PRICE_ID_RE = re.compile(r"^pri_[a-z0-9]{26}$")
_PRODUCT_ID_RE = re.compile(r"^pro_[a-z0-9]{26}$")

_PUBLISHED_PAID_PRICES_SQL = text(
    """
    SELECT p.plan_key, p.plan_label, p.plan_version_id::text AS plan_version_id,
           p.paddle_product_id, p.lifecycle_status AS plan_status,
           product.lifecycle_status AS product_status,
           pr.price_version_id::text AS price_version_id,
           pr.billing_interval, pr.currency, pr.amount_minor,
           pr.paddle_price_id, pr.lifecycle_status AS price_status
    FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_products_v2 product
      ON product.product_key = p.product_key
    JOIN public.ttl_price_versions_v2 pr
      ON pr.plan_version_id = p.plan_version_id
    WHERE p.plan_key IN ('professional', 'firm', 'institutional')
      AND product.lifecycle_status = 'published'
      AND p.lifecycle_status = 'published'
      AND pr.lifecycle_status = 'published'
      AND (p.effective_from IS NULL OR p.effective_from <= now())
      AND (p.effective_until IS NULL OR p.effective_until > now())
    ORDER BY p.plan_key,
             CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END
    """
)


def _paddle_data(response: dict[str, Any], label: str) -> dict[str, Any]:
    value = response.get("data") if isinstance(response, dict) else None
    if not isinstance(value, dict):
        raise RuntimeError(f"{label}: Paddle returned an invalid resource response.")
    return value


def _validate_catalogue_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) != 6:
        raise RuntimeError(
            f"TRIAL_PREFLIGHT_BLOCKED: expected exactly 6 published paid prices; found {len(rows)}."
        )

    terms = {
        (str(row["plan_key"]).strip().lower(), str(row["billing_interval"]).strip().lower())
        for row in rows
    }
    if terms != _EXPECTED_TERMS:
        missing = sorted(_EXPECTED_TERMS - terms)
        extra = sorted(terms - _EXPECTED_TERMS)
        raise RuntimeError(
            f"TRIAL_PREFLIGHT_BLOCKED: paid catalogue terms mismatch; missing={missing}, extra={extra}."
        )

    seen_ids: set[str] = set()
    validated: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        plan_key = str(item["plan_key"]).strip().lower()
        interval = str(item["billing_interval"]).strip().lower()
        price_id = str(item["paddle_price_id"] or "").strip()
        product_id = str(item["paddle_product_id"] or "").strip()
        amount_minor = int(item["amount_minor"] or 0)
        currency = str(item["currency"] or "").strip().upper()

        if item["plan_status"] != "published" or item["product_status"] != "published" or item["price_status"] != "published":
            raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: {plan_key}/{interval} is not fully published.")
        if not _PRICE_ID_RE.fullmatch(price_id) or price_id in seen_ids:
            raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: invalid or duplicate Paddle price ID for {plan_key}/{interval}.")
        if not _PRODUCT_ID_RE.fullmatch(product_id):
            raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: invalid Paddle product ID for {plan_key}/{interval}.")
        if currency != "USD" or amount_minor <= 0:
            raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: invalid recurring amount/currency for {plan_key}/{interval}.")
        seen_ids.add(price_id)
        item["plan_key"] = plan_key
        item["billing_interval"] = interval
        item["paddle_price_id"] = price_id
        item["paddle_product_id"] = product_id
        item["amount_minor"] = amount_minor
        item["currency"] = currency
        validated.append(item)

    return validated


def _trial_state(price: dict[str, Any]) -> str:
    value = price.get("trial_period")
    if value is None:
        return "missing"
    if not isinstance(value, dict):
        raise RuntimeError("Paddle returned an invalid trial_period object.")

    interval = str(value.get("interval") or "").strip().lower()
    try:
        frequency = int(value.get("frequency"))
    except (TypeError, ValueError):
        frequency = -1
    requires_payment_method = value.get("requires_payment_method")
    trial_unit_price = value.get("unit_price")

    if (
        interval == "day"
        and frequency == 30
        and requires_payment_method is True
        and trial_unit_price in (None, {})
    ):
        return "configured"
    raise RuntimeError(
        "TRIAL_PREFLIGHT_BLOCKED: a Paddle price already has a different trial configuration; "
        "the script will not overwrite or remove it."
    )


def _validate_remote_price(row: dict[str, Any], price: dict[str, Any]) -> str:
    price_id = row["paddle_price_id"]
    if str(price.get("id") or "") != price_id:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: Paddle price identity mismatch for {price_id}.")
    if str(price.get("product_id") or "") != row["paddle_product_id"]:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: Paddle product binding mismatch for {price_id}.")

    cycle = price.get("billing_cycle") if isinstance(price.get("billing_cycle"), dict) else {}
    interval = str(cycle.get("interval") or "").strip().lower()
    try:
        frequency = int(cycle.get("frequency"))
    except (TypeError, ValueError):
        frequency = -1
    if interval != row["billing_interval"] or frequency != 1:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: recurring billing cycle mismatch for {price_id}.")

    unit = price.get("unit_price") if isinstance(price.get("unit_price"), dict) else {}
    if str(unit.get("currency_code") or "").strip().upper() != row["currency"]:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: recurring currency mismatch for {price_id}.")
    try:
        provider_amount = Decimal(str(unit.get("amount")))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: recurring amount is invalid for {price_id}.") from exc
    # TTL stores catalogue amounts in minor currency units; Paddle's
    # price resource returns the major-unit decimal string (for USD, cents
    # become dollars). Compare like-for-like without float conversion.
    minor_unit_scale = Decimal("100") if row["currency"] in {"USD", "EUR", "GBP"} else Decimal("1")
    expected_provider_amount = Decimal(row["amount_minor"]) / minor_unit_scale
    if provider_amount != expected_provider_amount:
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: recurring amount mismatch for {price_id}.")

    if str(price.get("status") or "").strip().lower() != "active":
        raise RuntimeError(f"TRIAL_PREFLIGHT_BLOCKED: Paddle price is not active for {price_id}.")

    return _trial_state(price)


def _load_catalogue() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.execute(_PUBLISHED_PAID_PRICES_SQL).mappings().all()
        return _validate_catalogue_rows([dict(row) for row in rows])


def _client() -> PaddleV2Client:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "billing_processor":
        raise RuntimeError(
            "TRIAL_PREFLIGHT_BLOCKED: run this script only in the isolated "
            "TTL_DATABASE_SERVICE=billing_processor environment."
        )
    if not str(getattr(settings, "PADDLE_V2_API_KEY", "") or "").strip():
        raise RuntimeError("TRIAL_PREFLIGHT_BLOCKED: PADDLE_V2_API_KEY is not configured.")
    return PaddleV2Client(
        api_key=getattr(settings, "PADDLE_V2_API_KEY", None),
        base_url=getattr(settings, "PADDLE_V2_API_BASE_URL", "https://sandbox-api.paddle.com"),
        enabled=True,
        environment=getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox"),
        timeout_seconds=float(getattr(settings, "PADDLE_V2_API_TIMEOUT_SECONDS", 15.0)),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Dry-run or explicitly apply a 30-day free trial to the six published "
            "TTL Billing V2 paid Paddle prices."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the 30-day free trial after every catalogue/provider preflight passes.",
    )
    args = parser.parse_args(argv)

    # Validate the isolated worker identity and Paddle API credentials before
    # opening any database connection. This prevents accidental use of the API
    # service's general runtime database identity for provider-price changes.
    try:
        client = _client()
    except (PaddleV2APIError, PaddleV2ConfigurationError, RuntimeError) as exc:
        print(f"TRIAL_CONFIGURATION_RESULT=BLOCKED|reason={type(exc).__name__}:{exc}")
        return 2

    pending: list[dict[str, Any]] = []
    completed: list[str] = []

    try:
        rows = _load_catalogue()
        # Phase 1: read and validate all six provider prices before making a write.
        for row in rows:
            response = client.get_price(row["paddle_price_id"])
            price = _paddle_data(response, row["paddle_price_id"])
            trial_status = _validate_remote_price(row, price)
            row["provider_trial_status"] = trial_status
            print(
                "TRIAL_PRICE_PREFLIGHT="
                + "|".join((
                    row["plan_key"],
                    row["billing_interval"],
                    row["paddle_price_id"],
                    trial_status,
                ))
            )
            if trial_status == "missing":
                pending.append(row)

        print(f"TRIAL_PRICE_COUNT={len(rows)}")
        print(f"TRIALS_ALREADY_CONFIGURED={len(rows) - len(pending)}")
        print(f"TRIALS_TO_CONFIGURE={len(pending)}")
        print(f"PADDLE_ENVIRONMENT={getattr(settings, 'TTL_PADDLE_V2_ENVIRONMENT', 'unknown')}")

        if not args.apply:
            print("TRIAL_CONFIGURATION_MODE=DRY_RUN")
            print("NO_PROVIDER_WRITES=YES")
            return 0

        # Phase 2: mutate only after all six have passed the read-only checks.
        for row in pending:
            price_id = row["paddle_price_id"]
            update_response = client.update_price_trial(
                paddle_price_id=price_id,
                interval="day",
                frequency=30,
            )
            updated = _paddle_data(update_response, price_id)
            if str(updated.get("id") or "") != price_id:
                raise RuntimeError(f"TRIAL_APPLY_FAILED: Paddle update returned a different price ID for {price_id}.")

            # Always re-read the provider resource; the PATCH response alone is
            # not accepted as proof that the trial configuration was persisted.
            verified = _paddle_data(client.get_price(price_id), price_id)
            status_value = _validate_remote_price(row, verified)
            if status_value != "configured":
                raise RuntimeError(f"TRIAL_APPLY_FAILED: 30-day trial verification failed for {price_id}.")
            completed.append(price_id)
            print(f"TRIAL_PRICE_APPLIED={row['plan_key']}|{row['billing_interval']}|{price_id}")

        print(f"TRIALS_APPLIED={len(completed)}")
        print("TRIAL_CONFIGURATION_MODE=APPLIED_AND_VERIFIED")
        print("TRIAL_CONFIGURATION_RESULT=PASS")
        return 0
    except (PaddleV2APIError, PaddleV2ConfigurationError) as exc:
        print(
            f"TRIAL_CONFIGURATION_RESULT=FAIL|provider_code={getattr(exc, 'code', type(exc).__name__)}"
        )
        print(f"TRIALS_VERIFIED_AND_APPLIED_BEFORE_FAILURE={len(completed)}")
        return 2
    except Exception as exc:
        print(f"TRIAL_CONFIGURATION_RESULT=FAIL|reason={type(exc).__name__}:{exc}")
        print(f"TRIALS_VERIFIED_AND_APPLIED_BEFORE_FAILURE={len(completed)}")
        return 2
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
