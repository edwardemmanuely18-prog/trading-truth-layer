from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from .errors import PlanNotPurchasable


PUBLISHED_CATALOGUE_SQL = text(
    """
    SELECT p.plan_key, p.plan_label, p.version_number,
           p.plan_version_id::text AS plan_version_id,
           pr.price_version_id::text AS price_version_id,
           pr.billing_interval, pr.currency, pr.amount_minor
    FROM public.ttl_plan_versions_v2 AS p
    JOIN public.ttl_products_v2 AS product
      ON product.product_key = p.product_key
    JOIN public.ttl_price_versions_v2 AS pr
      ON pr.plan_version_id = p.plan_version_id
    WHERE product.lifecycle_status = 'published'
      AND p.lifecycle_status = 'published'
      AND pr.lifecycle_status = 'published'
      AND p.paddle_product_id IS NOT NULL
      AND pr.paddle_price_id IS NOT NULL
      AND pr.amount_minor IS NOT NULL
      AND pr.amount_minor > 0
      AND NOT EXISTS (
        SELECT 1
        FROM public.ttl_plan_entitlement_values_v2 pev
        WHERE pev.plan_version_id = p.plan_version_id
          AND pev.proposal_status <> 'approved'
      )
      AND (p.effective_from IS NULL OR p.effective_from <= now())
      AND (p.effective_until IS NULL OR p.effective_until > now())
    ORDER BY CASE p.plan_key
               WHEN 'professional' THEN 1
               WHEN 'firm' THEN 2
               WHEN 'institutional' THEN 3
               ELSE 99
             END,
             CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END
    """
)


# Public display catalogue: includes Sandbox only when it is explicitly published
# as a zero-priced, no-Paddle evaluation offer. Paid rows still require verified
# Paddle-linked products/prices. The query returns only one effective version per
# plan/interval and deliberately omits internal version/provider identifiers.
PUBLIC_DISPLAY_CATALOGUE_SQL = text(
    """
    SELECT plan_key, plan_label, billing_interval, currency, amount_minor
    FROM (
        SELECT p.plan_key, p.plan_label,
               pr.billing_interval, pr.currency, pr.amount_minor,
               row_number() OVER (
                   PARTITION BY p.plan_key, pr.billing_interval
                   ORDER BY p.version_number DESC, pr.created_at DESC
               ) AS display_rank
        FROM public.ttl_plan_versions_v2 AS p
        JOIN public.ttl_products_v2 AS product
          ON product.product_key = p.product_key
        JOIN public.ttl_price_versions_v2 AS pr
          ON pr.plan_version_id = p.plan_version_id
        WHERE product.lifecycle_status = 'published'
          AND p.lifecycle_status = 'published'
          AND pr.lifecycle_status = 'published'
          AND NOT EXISTS (
              SELECT 1
              FROM public.ttl_plan_entitlement_values_v2 pev
              WHERE pev.plan_version_id = p.plan_version_id
                AND pev.proposal_status <> 'approved'
          )
          AND (p.effective_from IS NULL OR p.effective_from <= now())
          AND (p.effective_until IS NULL OR p.effective_until > now())
          AND (
              (
                  p.plan_key = 'sandbox'
                  AND p.paddle_product_id IS NULL
                  AND pr.paddle_price_id IS NULL
                  AND pr.currency = 'USD'
                  AND pr.amount_minor = 0
              )
              OR
              (
                  p.plan_key IN ('professional', 'firm', 'institutional')
                  AND p.paddle_product_id IS NOT NULL
                  AND pr.paddle_price_id IS NOT NULL
                  AND pr.amount_minor > 0
              )
          )
    ) AS eligible
    WHERE display_rank = 1
    ORDER BY CASE plan_key
               WHEN 'sandbox' THEN 0
               WHEN 'professional' THEN 1
               WHEN 'firm' THEN 2
               WHEN 'institutional' THEN 3
               ELSE 99
             END,
             CASE billing_interval WHEN 'month' THEN 1 ELSE 2 END
    """
)


PURCHASABLE_PRICE_SQL = text(
    """
    SELECT p.plan_key, p.plan_label, p.version_number,
           p.plan_version_id, pr.price_version_id,
           pr.billing_interval, pr.currency, pr.amount_minor,
           pr.paddle_price_id
    FROM public.ttl_plan_versions_v2 AS p
    JOIN public.ttl_products_v2 AS product
      ON product.product_key = p.product_key
    JOIN public.ttl_price_versions_v2 AS pr
      ON pr.plan_version_id = p.plan_version_id
    WHERE p.plan_key = :plan_key
      AND pr.billing_interval = :billing_interval
      AND product.lifecycle_status = 'published'
      AND p.lifecycle_status = 'published'
      AND pr.lifecycle_status = 'published'
      AND p.paddle_product_id IS NOT NULL
      AND pr.paddle_price_id IS NOT NULL
      AND pr.amount_minor IS NOT NULL
      AND pr.amount_minor > 0
      AND NOT EXISTS (
        SELECT 1
        FROM public.ttl_plan_entitlement_values_v2 pev
        WHERE pev.plan_version_id = p.plan_version_id
          AND pev.proposal_status <> 'approved'
      )
      AND (p.effective_from IS NULL OR p.effective_from <= now())
      AND (p.effective_until IS NULL OR p.effective_until > now())
    ORDER BY p.version_number DESC
    LIMIT 2
    """
)


def list_purchasable_prices(db: Session) -> list[dict]:
    return [dict(row) for row in db.execute(PUBLISHED_CATALOGUE_SQL).mappings().all()]



def list_public_catalogue_prices(db: Session) -> list[dict]:
    """Return only the public-safe, published display projection.

    This is a read-only public projection. It does not enable checkout or return
    Paddle IDs, billing-account data or internal plan version identifiers.
    """
    return [
        dict(row)
        for row in db.execute(PUBLIC_DISPLAY_CATALOGUE_SQL).mappings().all()
    ]


def resolve_purchasable_price(db: Session, plan_key: str, billing_interval: str) -> dict:
    rows = list(
        db.execute(
            PURCHASABLE_PRICE_SQL,
            {"plan_key": plan_key, "billing_interval": billing_interval},
        ).mappings()
    )
    if len(rows) != 1:
        raise PlanNotPurchasable()
    return dict(rows[0])
