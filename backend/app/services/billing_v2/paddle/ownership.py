from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.services.billing_v2.processor.contracts import ManualReviewRequired, PermanentProcessorError


_PADDLE_CUSTOMER_RE = re.compile(r"^ctm_[a-z0-9]{26}$")
_PADDLE_TRANSACTION_RE = re.compile(r"^txn_[a-z0-9]{26}$")
_PADDLE_SUBSCRIPTION_RE = re.compile(r"^sub_[a-z0-9]{26}$")

_TTL_OWNERSHIP_KEYS = frozenset(
    {
        "ttl_checkout_attempt_id",
        "ttl_billing_account_ref",
        "ttl_plan_version_ref",
        "ttl_price_version_ref",
    }
)


@dataclass(frozen=True, slots=True)
class EventOwnership:
    """Classification made before a provider event can mutate V2 billing state."""

    is_v2: bool
    result_code: str
    reason: str


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _uuid_ref(value: Any, *, code: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ManualReviewRequired(code) from exc


def _provider_items(data: dict[str, Any]) -> list[dict[str, str | None]]:
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        return []
    result: list[dict[str, str | None]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        price = _dict(item.get("price"))
        price_id = str(price.get("id") or item.get("price_id") or "").strip() or None
        product_id = str(
            price.get("product_id") or item.get("product_id") or ""
        ).strip() or None
        if price_id or product_id:
            result.append({"price_id": price_id, "product_id": product_id})
    return result


def _fetch_mapping(db, statement: str, params: dict[str, Any]) -> dict[str, Any] | None:
    row = db.execute(text(statement), params).mappings().first()
    return dict(row) if row else None


def _price_mapping(db, price_id: str) -> dict[str, Any] | None:
    return _fetch_mapping(
        db,
        """
        SELECT pr.price_version_id::text AS price_version_id,
               pr.plan_version_id::text AS plan_version_id,
               pr.paddle_price_id,
               p.paddle_product_id,
               p.plan_key
        FROM public.ttl_price_versions_v2 pr
        JOIN public.ttl_plan_versions_v2 p
          ON p.plan_version_id = pr.plan_version_id
        WHERE pr.paddle_price_id = :price_id
        """,
        {"price_id": price_id},
    )


def _product_is_v2(db, product_id: str) -> bool:
    value = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM public.ttl_plan_versions_v2 "
            "WHERE paddle_product_id = :product_id)"
        ),
        {"product_id": product_id},
    ).scalar_one()
    return bool(value)


def _customer_mapping(db, customer_id: str) -> dict[str, Any] | None:
    return _fetch_mapping(
        db,
        """
        SELECT billing_account_id::text AS billing_account_id
        FROM public.ttl_paddle_customers_v2
        WHERE paddle_customer_id = :customer_id
          AND customer_status = 'active'
        """,
        {"customer_id": customer_id},
    )


def _checkout_mapping(db, checkout_attempt_id: str) -> dict[str, Any] | None:
    return _fetch_mapping(
        db,
        """
        SELECT c.checkout_attempt_id::text AS checkout_attempt_id,
               c.billing_account_id::text AS billing_account_id,
               c.plan_version_id::text AS plan_version_id,
               c.price_version_id::text AS price_version_id,
               pr.paddle_price_id,
               p.paddle_product_id
        FROM public.ttl_checkout_attempts_v2 c
        JOIN public.ttl_price_versions_v2 pr
          ON pr.price_version_id = c.price_version_id
        JOIN public.ttl_plan_versions_v2 p
          ON p.plan_version_id = c.plan_version_id
        WHERE c.checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)
          AND c.plan_version_id = pr.plan_version_id
        """,
        {"checkout_attempt_id": checkout_attempt_id},
    )


def _plan_price_mapping(
    db,
    *,
    billing_account_id: str,
    plan_version_id: str,
    price_version_id: str,
) -> dict[str, Any] | None:
    return _fetch_mapping(
        db,
        """
        SELECT a.billing_account_id::text AS billing_account_id,
               pr.price_version_id::text AS price_version_id,
               pr.plan_version_id::text AS plan_version_id,
               pr.paddle_price_id,
               p.paddle_product_id
        FROM public.ttl_billing_accounts_v2 a
        JOIN public.ttl_price_versions_v2 pr
          ON pr.price_version_id = CAST(:price_version_id AS uuid)
        JOIN public.ttl_plan_versions_v2 p
          ON p.plan_version_id = pr.plan_version_id
        WHERE a.billing_account_id = CAST(:billing_account_id AS uuid)
          AND pr.plan_version_id = CAST(:plan_version_id AS uuid)
        """,
        {
            "billing_account_id": billing_account_id,
            "plan_version_id": plan_version_id,
            "price_version_id": price_version_id,
        },
    )


def _known_v2_transaction(db, transaction_id: str) -> bool:
    value = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM public.ttl_billing_transactions_v2 "
            "WHERE paddle_transaction_id = :transaction_id)"
        ),
        {"transaction_id": transaction_id},
    ).scalar_one()
    return bool(value)


def classify_v2_event_ownership(db, *, event_type: str, data: dict[str, Any]) -> EventOwnership:
    """Prove V2 ownership or classify a clearly unrelated V1 event before mutation.

    Positive ownership evidence is one of:
      * an existing V2 subscription ID;
      * the V2 transaction that created a subscription;
      * TTL custom_data references which resolve to the stored checkout/plan/price;
      * a mapped V2 price/product paired with the V2 Paddle customer mapping.

    If any V2 marker is present but inconsistent or incomplete, processing is
    stopped for manual review. An event is classified as non-V2 only when no
    V2 marker, subscription, transaction, customer, product, or price mapping
    can be found. This prevents legacy V1 events from entering V2 retry queues.
    """
    data = _dict(data)
    event_type = str(event_type or "")
    custom = _dict(data.get("custom_data"))
    has_ttl_marker = any(
        str(key).startswith("ttl_") for key in custom.keys()
    )
    refs = {key: custom.get(key) for key in _TTL_OWNERSHIP_KEYS if custom.get(key) not in (None, "")}

    if event_type.startswith("subscription."):
        subscription_id = str(data.get("id") or "").strip()
        if not _PADDLE_SUBSCRIPTION_RE.fullmatch(subscription_id):
            raise PermanentProcessorError("paddle_subscription_id_invalid")
        existing = _fetch_mapping(
            db,
            """
            SELECT subscription_id::text AS subscription_id
            FROM public.ttl_subscriptions_v2
            WHERE paddle_subscription_id = :subscription_id
            """,
            {"subscription_id": subscription_id},
        )
        if existing:
            return EventOwnership(True, "v2_existing_subscription", "subscription_id_mapped")

        # Paddle includes the originating transaction_id on subscription.created.
        # The transaction webhook may have been processed first, so this is a
        # second authoritative link if custom_data is absent.
        transaction_id = str(data.get("transaction_id") or "").strip()
        if transaction_id:
            if not _PADDLE_TRANSACTION_RE.fullmatch(transaction_id):
                raise ManualReviewRequired("v2_subscription_transaction_id_invalid")
            if _known_v2_transaction(db, transaction_id):
                return EventOwnership(True, "v2_originating_transaction", "transaction_id_mapped")

    if event_type.startswith("transaction."):
        related_subscription_id = str(data.get("subscription_id") or "").strip()
        if related_subscription_id:
            if not _PADDLE_SUBSCRIPTION_RE.fullmatch(related_subscription_id):
                raise ManualReviewRequired("v2_transaction_subscription_id_invalid")
            linked_subscription = _fetch_mapping(
                db,
                """
                SELECT subscription_id::text AS subscription_id
                FROM public.ttl_subscriptions_v2
                WHERE paddle_subscription_id = :subscription_id
                """,
                {"subscription_id": related_subscription_id},
            )
            if linked_subscription:
                return EventOwnership(True, "v2_linked_subscription", "subscription_id_mapped")

    if event_type.startswith("transaction."):
        transaction_id = str(data.get("id") or "").strip()
        if not _PADDLE_TRANSACTION_RE.fullmatch(transaction_id):
            raise PermanentProcessorError("paddle_transaction_id_invalid")

    provider_items = _provider_items(data)
    if len(provider_items) > 1 and (has_ttl_marker or any(item["price_id"] for item in provider_items)):
        # Current TTL checkout contract creates exactly one catalog item at
        # quantity 1. Mixed/multi-item provider changes must be reconciled.
        mapped_items = [
            _price_mapping(db, str(item["price_id"]))
            for item in provider_items
            if item["price_id"]
        ]
        if any(mapped_items):
            raise ManualReviewRequired("v2_multi_item_provider_event_requires_reconciliation")

    mapped_provider_rows: list[tuple[dict[str, Any], dict[str, str | None]]] = []
    v2_product_seen = False
    for item in provider_items:
        price_id = item["price_id"]
        product_id = item["product_id"]
        if price_id:
            mapping = _price_mapping(db, str(price_id))
            if mapping:
                if product_id and str(mapping.get("paddle_product_id") or "") != product_id:
                    raise ManualReviewRequired("v2_provider_price_product_mismatch")
                mapped_provider_rows.append((mapping, item))
        if product_id and _product_is_v2(db, str(product_id)):
            v2_product_seen = True

    customer_id = str(data.get("customer_id") or "").strip()
    customer_mapping = None
    if customer_id:
        if not _PADDLE_CUSTOMER_RE.fullmatch(customer_id):
            if mapped_provider_rows or v2_product_seen or has_ttl_marker:
                raise ManualReviewRequired("v2_provider_customer_id_invalid")
        else:
            customer_mapping = _customer_mapping(db, customer_id)

    # TTL-generated transaction metadata is a direct ownership claim, but it
    # is accepted only when its UUID references match the database-owned
    # checkout attempt or its immutable plan/price versions.
    if has_ttl_marker:
        unknown_ttl_keys = {
            str(key) for key in custom.keys() if str(key).startswith("ttl_")
        } - _TTL_OWNERSHIP_KEYS
        if unknown_ttl_keys:
            # New TTL marker fields must be deliberately added to this contract
            # instead of silently changing event ownership semantics.
            raise ManualReviewRequired("v2_webhook_contains_unrecognized_ttl_markers")
        normalized_refs = {
            key: _uuid_ref(value, code=f"v2_webhook_{key}_invalid")
            for key, value in refs.items()
        }
        checkout_ref = normalized_refs.get("ttl_checkout_attempt_id")
        if checkout_ref:
            checkout = _checkout_mapping(db, checkout_ref)
            if not checkout:
                raise ManualReviewRequired("v2_webhook_checkout_attempt_unresolved")
            expected_refs = {
                "ttl_billing_account_ref": "billing_account_id",
                "ttl_plan_version_ref": "plan_version_id",
                "ttl_price_version_ref": "price_version_id",
            }
            for ref_key, row_key in expected_refs.items():
                supplied = normalized_refs.get(ref_key)
                if supplied and supplied != str(checkout[row_key]):
                    raise ManualReviewRequired("v2_webhook_checkout_reference_mismatch")
            if customer_mapping and normalized_refs.get("ttl_billing_account_ref"):
                if str(customer_mapping["billing_account_id"]) != normalized_refs["ttl_billing_account_ref"]:
                    raise ManualReviewRequired("v2_webhook_customer_billing_account_mismatch")
            for item in provider_items:
                price_id = item["price_id"]
                product_id = item["product_id"]
                if price_id and str(checkout.get("paddle_price_id") or "") != price_id:
                    raise ManualReviewRequired("v2_webhook_checkout_price_mismatch")
                if product_id and str(checkout.get("paddle_product_id") or "") != product_id:
                    raise ManualReviewRequired("v2_webhook_checkout_product_mismatch")
            return EventOwnership(True, "v2_checkout_reference", "checkout_attempt_mapped")

        required = {
            "ttl_billing_account_ref",
            "ttl_plan_version_ref",
            "ttl_price_version_ref",
        }
        if not required.issubset(normalized_refs):
            raise ManualReviewRequired("v2_webhook_custom_data_incomplete")
        mapping = _plan_price_mapping(
            db,
            billing_account_id=normalized_refs["ttl_billing_account_ref"],
            plan_version_id=normalized_refs["ttl_plan_version_ref"],
            price_version_id=normalized_refs["ttl_price_version_ref"],
        )
        if not mapping:
            raise ManualReviewRequired("v2_webhook_plan_price_reference_unresolved")
        if customer_mapping and str(customer_mapping["billing_account_id"]) != normalized_refs["ttl_billing_account_ref"]:
            raise ManualReviewRequired("v2_webhook_customer_billing_account_mismatch")
        for item in provider_items:
            price_id = item["price_id"]
            product_id = item["product_id"]
            if price_id and str(mapping.get("paddle_price_id") or "") != price_id:
                raise ManualReviewRequired("v2_webhook_provider_price_reference_mismatch")
            if product_id and str(mapping.get("paddle_product_id") or "") != product_id:
                raise ManualReviewRequired("v2_webhook_provider_product_reference_mismatch")
        return EventOwnership(True, "v2_custom_data_reference", "plan_and_price_references_mapped")

    # Without custom_data, both the Paddle price and customer must independently
    # resolve to V2 records. Price mapping alone must not hijack another billing
    # system's event; customer mapping alone must not authorize an unknown price.
    if mapped_provider_rows:
        if len(mapped_provider_rows) != 1:
            raise ManualReviewRequired("v2_provider_price_mapping_ambiguous")
        if not customer_mapping:
            raise ManualReviewRequired("v2_provider_price_customer_unresolved")
        return EventOwnership(True, "v2_mapped_price_customer", "price_and_customer_mapped")

    if v2_product_seen:
        raise ManualReviewRequired("v2_provider_product_price_unresolved")

    if customer_mapping:
        raise ManualReviewRequired("v2_provider_customer_price_unresolved")

    # No V2 ownership evidence exists. This is the expected case for V1
    # subscriptions, customers, products and prices in the shared Paddle account.
    return EventOwnership(False, "ignored_non_v2", "no_v2_resource_mapping")
