from __future__ import annotations

"""Server-side commercial and operational gates for Evidence Acquisition.

A page/engine plan grant never substitutes for actor authorization. This module
is called only after the route's Authorization V2 dependency has succeeded.
When Entitlements V2 is disabled, this module preserves the existing staged
rollout path. Once enabled, engine operations require an active time-effective
plan grant, a validated engine, a validated adapter, source provenance/hash,
and validated engine + adapter resource mappings.

Canonical adapter resource mapping key:
    <engine_key>:<adapter_key>
The engine-level mapping key remains the engine_key itself.
"""

import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.evidence_acquisition.provider_identity import (
    AmbiguousProviderIdentityError,
    normalize_engine_id,
    ProviderIdentityError,
    resolve_provider_identity,
    TransportIdentity,
)

ENGINE_ENTITLEMENTS = {
    "desktop_trading": "feature.evidence.acquisition.engine.desktop_trading",
    "gateway": "feature.evidence.acquisition.engine.gateway",
    "financial": "feature.evidence.acquisition.engine.financial",
    "reporting": "feature.evidence.acquisition.engine.reporting",
    "iec": "feature.evidence.acquisition.engine.iec",
}

ENGINE_ALIASES = {
    "desktop": "desktop_trading",
    "desktop_trading": "desktop_trading",
    "desktop_trading_engine": "desktop_trading",
    "gateway": "gateway",
    "gateway_engine": "gateway",
    "gateway_trading_engine": "gateway",
    "financial": "financial",
    "financial_engine": "financial",
    "reporting": "reporting",
    "provider_reporting": "reporting",
    "provider_reporting_engine": "reporting",
    "iec": "iec",
    "institutional_evidence_connectivity": "iec",
}

PROVIDER_ALIASES = {
    "interactive_brokers": "ibkr",
    "interactivebrokers": "ibkr",
    "ibkr_gateway": "ibkr",
    "metatrader_4": "mt4",
    "metatrader4": "mt4",
    "metatrader_5": "mt5",
    "metatrader5": "mt5",
    "sierrachart": "sierra_chart",
    "sierra_chart": "sierra_chart",
    "institutional_https_json_v1": "institutional-https-json-v1",
}

# The commercial workflow matrix explicitly limits Gateway provider scope.
GATEWAY_PROVIDER_ALLOWLIST = frozenset({"ibkr", "binance", "kraken"})

# Exact source-attested implementation identity for the native Windows MT5 path.
MT5_NATIVE_ADAPTER_KEY = "mt5_adapter"
MT5_WINDOWS_AGENT_ADAPTER_KEY = MT5_NATIVE_ADAPTER_KEY

ENGINE_VALIDATION_SQL = text(
    """
    SELECT engine_key, validation_status
    FROM public.ttl_acquisition_engines_v2
    WHERE engine_key = :engine_key
    LIMIT 1
    """
)

VALIDATED_ADAPTER_SQL = text(
    """
    SELECT a.adapter_key, a.provider_code
    FROM public.ttl_acquisition_adapters_v2 a
    JOIN public.ttl_acquisition_engines_v2 e
      ON e.engine_key = a.engine_key
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_key = :entitlement_key
    WHERE a.engine_key = :engine_key
      AND e.validation_status = 'validated'
      AND a.implementation_status = 'validated'
      AND a.verified_at IS NOT NULL
      AND NULLIF(BTRIM(a.source_reference), '') IS NOT NULL
      AND NULLIF(BTRIM(a.source_sha256), '') IS NOT NULL
      AND EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_resource_mappings_v2 em
        WHERE em.entitlement_id = d.entitlement_id
          AND em.resource_type = 'engine'
          AND em.resource_key = :engine_key
          AND em.mapping_status = 'validated'
      )
      AND EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_resource_mappings_v2 am
        WHERE am.entitlement_id = d.entitlement_id
          AND am.resource_type = 'adapter'
          AND am.resource_key = :adapter_resource_key
          AND am.mapping_status = 'validated'
      )
    ORDER BY a.adapter_key
    """
)


def entitlements_v2_enabled() -> bool:
    return bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))


def normalize_engine_key(value: Any) -> str | None:
    """Resolve canonical engine IDs while retaining non-acquisition aliases."""
    canonical = normalize_engine_id(value)
    if canonical:
        return canonical
    raw = str(value or "").strip().lower()
    return ENGINE_ALIASES.get(raw)


def normalize_provider_code(value: Any, *, engine_key: Any = None) -> str:
    """Normalize provider identity using engine context when available.

    The legacy fallback is retained for existing transport keys and historical
    provider IDs not yet represented as a product provider in the shared
    identity contract. New provider integrations must pass engine_key.
    """
    if engine_key is not None:
        try:
            identity = resolve_provider_identity(value, engine_hint=engine_key)
        except AmbiguousProviderIdentityError:
            # Ambiguity is a safety boundary, not a legacy-compatibility case.
            raise
        except ProviderIdentityError:
            # Reporting and IEC are outside this three-engine identity
            # catalogue and retain their existing legacy provider aliases.
            identity = None
        if identity is not None:
            if isinstance(identity, TransportIdentity):
                # Retain established generic Gateway transport keys. They are
                # not canonical provider identities in the shared catalogue.
                return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
            return identity.legacy_provider_code or identity.provider_id
    raw = str(value or "").strip().lower()
    raw = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return PROVIDER_ALIASES.get(raw, raw)


def is_acquisition_engine_entitled(
    db: Session,
    *,
    workspace_id: int,
    engine_key: str,
) -> bool:
    """Check an effective workspace engine grant for read-only visibility.

    This deliberately does not require the engine validation gate, a registered
    adapter, source attestation, or an adapter resource mapping. Those remain
    mandatory in ensure_acquisition_adapter_access for operational actions.
    """
    if not entitlements_v2_enabled():
        return True
    if isinstance(workspace_id, bool):
        return False
    try:
        normalized_workspace_id = int(workspace_id)
    except (TypeError, ValueError):
        return False
    if normalized_workspace_id <= 0:
        return False

    normalized_engine = normalize_engine_key(engine_key)
    entitlement_key = ENGINE_ENTITLEMENTS.get(normalized_engine or "")
    if not entitlement_key:
        return False

    from app.services.entitlements_v2.contracts import EntitlementError
    from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=normalized_workspace_id,
            entitlement_key=entitlement_key,
        )
    except EntitlementError:
        return False
    return bool(decision.allowed)


def adapter_resource_key(engine_key: str, adapter_key: str) -> str:
    return f"{engine_key}:{adapter_key}"


def _deny(code: str, message: str, status_code: int = 403) -> None:
    raise HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )


def ensure_acquisition_engine_entitlement(
    db: Session,
    *,
    workspace_id: int,
    engine_key: str,
    provider_code: str | None = None,
) -> dict[str, str] | None:
    """Require the workspace's effective grant for an engine-scoped connection action.

    This is the prerequisite for connection testing, creation and verification.
    It deliberately does not require the engine to have completed certification
    or the provider adapter to be registered and source-attested: those checks
    would make it impossible to establish the connection evidence that feeds
    operational certification.

    Synchronization and evidence acquisition must continue to use
    ensure_acquisition_adapter_access, which adds the strict readiness checks.
    """
    if not entitlements_v2_enabled():
        return None

    normalized_engine = normalize_engine_key(engine_key)
    if normalized_engine is None:
        _deny(
            "acquisition_engine_unknown",
            "The requested acquisition engine is not recognized.",
            400,
        )

    if isinstance(workspace_id, bool):
        _deny("workspace_scope_invalid", "A valid workspace scope is required.", 400)
    try:
        normalized_workspace_id = int(workspace_id)
    except (TypeError, ValueError):
        _deny("workspace_scope_invalid", "A valid workspace scope is required.", 400)
    if normalized_workspace_id < 1:
        _deny("workspace_scope_invalid", "A valid workspace scope is required.", 400)

    # Financial Engine remains explicitly reserved. Engine-grant-only access
    # must not make the reserved Financial integration operational.
    if normalized_engine == "financial":
        _deny(
            "acquisition_engine_reserved",
            "Financial Engine is reserved and is not available for operational acquisition.",
            503,
        )

    normalized_provider = normalize_provider_code(provider_code, engine_key=normalized_engine) if provider_code else None
    if (
        normalized_engine == "gateway"
        and normalized_provider
        and normalized_provider not in GATEWAY_PROVIDER_ALLOWLIST
    ):
        _deny(
            "gateway_provider_out_of_scope",
            "The Gateway plan scope currently includes IBKR, Binance and Kraken only.",
            403,
        )

    entitlement_key = ENGINE_ENTITLEMENTS[normalized_engine]
    from app.services.entitlements_v2.contracts import EntitlementError
    from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=normalized_workspace_id,
            entitlement_key=entitlement_key,
        )
    except EntitlementError as exc:
        _deny(
            "acquisition_engine_entitlement_denied",
            "The workspace does not have an effective, verified entitlement for this acquisition engine.",
            getattr(exc, "http_status", 403),
        )

    if not decision.allowed:
        _deny(
            "acquisition_engine_entitlement_denied",
            "The workspace plan does not include this acquisition engine.",
        )

    return {
        "engine_key": normalized_engine,
        "entitlement_key": entitlement_key,
        "provider_code": normalized_provider or "",
    }


def ensure_acquisition_adapter_access(
    db: Session,
    *,
    workspace_id: int,
    engine_key: str,
    provider_code: str | None = None,
    adapter_key: str | None = None,
) -> dict[str, str] | None:
    """Require a paid engine grant plus a validated, mapped functional adapter.

    Returns None while Entitlements V2 is disabled, preserving the staged V1
    compatibility path. In the enabled path, the Financial Engine is reserved
    independent of any proposed plan value until its adapters are validated and
    the reserved commercial classification is formally revised.
    """
    entitlements_enabled = entitlements_v2_enabled()
    normalized_engine = normalize_engine_key(engine_key)
    if normalized_engine is None:
        _deny("acquisition_engine_unknown", "The requested acquisition engine is not recognized.", 400)
    if int(workspace_id) < 1:
        _deny("workspace_scope_invalid", "A valid workspace scope is required.", 400)
    normalized_provider = normalize_provider_code(provider_code, engine_key=normalized_engine) if provider_code else None
    exact_mt5_adapter = (
        normalized_engine == "desktop_trading"
        and normalized_provider == "mt5"
        and str(adapter_key or "").strip() == MT5_NATIVE_ADAPTER_KEY
    )
    # The V1 compatibility switch must not bypass MT5's source-attested
    # adapter certification or exact engine/adapter entitlement mapping.
    if not entitlements_enabled and not exact_mt5_adapter:
        return None

    if normalized_engine == "financial":
        _deny(
            "acquisition_engine_reserved",
            "Financial Engine is reserved and is not available for operational acquisition.",
            503,
        )

    if normalized_engine == "gateway" and normalized_provider and normalized_provider not in GATEWAY_PROVIDER_ALLOWLIST:
        _deny(
            "gateway_provider_out_of_scope",
            "The Gateway plan scope currently includes IBKR, Binance and Kraken only.",
            403,
        )

    entitlement_key = ENGINE_ENTITLEMENTS[normalized_engine]
    if entitlements_enabled:
        from app.services.entitlements_v2.contracts import EntitlementError
        from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement
        try:
            decision = evaluate_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=entitlement_key,
            )
        except EntitlementError as exc:
            _deny(
                "acquisition_engine_entitlement_denied",
                "The workspace does not have an effective, verified entitlement for this acquisition engine.",
                getattr(exc, "http_status", 403),
            )
        if not decision.allowed:
            _deny("acquisition_engine_entitlement_denied", "The workspace plan does not include this acquisition engine.")

    engine_row = db.execute(
        ENGINE_VALIDATION_SQL,
        {"engine_key": normalized_engine},
    ).mappings().first()
    if not engine_row or str(engine_row.get("validation_status") or "") != "validated":
        _deny(
            "acquisition_engine_not_validated",
            "This acquisition engine has not completed its operational validation gate.",
            503,
        )

    # If an adapter key is supplied, bind to that exact key. Otherwise retrieve
    # validated adapters for the requested provider (or all eligible providers).
    if adapter_key:
        adapter_resource = adapter_resource_key(normalized_engine, str(adapter_key).strip())
        rows = db.execute(
            VALIDATED_ADAPTER_SQL,
            {
                "entitlement_key": entitlement_key,
                "engine_key": normalized_engine,
                "adapter_resource_key": adapter_resource,
            },
        ).mappings().all()
        rows = [
            row for row in rows
            if str(row.get("adapter_key")) == str(adapter_key).strip()
            and (not normalized_provider or normalize_provider_code(row.get("provider_code"), engine_key=normalized_engine) == normalized_provider)
        ]
    else:
        # Resolve a provider-specific adapter mapping when a provider is given.
        # The adapter key itself is used to construct the second, exact mapping
        # check. This first pass identifies the candidate keys only.
        candidates = db.execute(
            text(
                """
                SELECT a.adapter_key, a.provider_code
                FROM public.ttl_acquisition_adapters_v2 a
                WHERE a.engine_key = :engine_key
                  AND a.implementation_status = 'validated'
                  AND a.verified_at IS NOT NULL
                  AND NULLIF(BTRIM(a.source_reference), '') IS NOT NULL
                  AND NULLIF(BTRIM(a.source_sha256), '') IS NOT NULL
                  ORDER BY a.adapter_key
                """
            ),
            {"engine_key": normalized_engine},
        ).mappings().all()
        rows = []
        for candidate in candidates:
            candidate_key = str(candidate.get("adapter_key") or "")
            if normalized_provider and normalize_provider_code(candidate.get("provider_code"), engine_key=normalized_engine) != normalized_provider:
                continue
            exact = db.execute(
                VALIDATED_ADAPTER_SQL,
                {
                    "entitlement_key": entitlement_key,
                    "engine_key": normalized_engine,
                    "adapter_resource_key": adapter_resource_key(normalized_engine, candidate_key),
                },
            ).mappings().first()
            if exact:
                rows.append(exact)

    if not rows:
        _deny(
            "acquisition_adapter_not_validated",
            "No validated, source-attested and commercially mapped adapter is available for this engine/provider.",
            503,
        )

    if normalized_provider:
        rows = [
            row for row in rows
            if normalize_provider_code(row.get("provider_code"), engine_key=normalized_engine) == normalized_provider
        ]
    if not rows:
        _deny(
            "acquisition_adapter_not_validated",
            "No validated, source-attested and commercially mapped adapter is available for this engine/provider.",
            503,
        )

    selected = rows[0]
    return {
        "engine_key": normalized_engine,
        "adapter_key": str(selected.get("adapter_key") or ""),
        "provider_code": normalize_provider_code(selected.get("provider_code"), engine_key=normalized_engine),
    }


def is_acquisition_adapter_available(
    db: Session,
    *,
    workspace_id: int,
    engine_key: str,
    provider_code: str | None = None,
) -> bool:
    if not entitlements_v2_enabled():
        return True
    try:
        ensure_acquisition_adapter_access(
            db,
            workspace_id=workspace_id,
            engine_key=engine_key,
            provider_code=provider_code,
        )
        return True
    except HTTPException:
        return False


def available_acquisition_providers(
    db: Session,
    *,
    workspace_id: int,
    engine_key: str | None = None,
) -> set[str]:
    """Return providers with effective plan grants and exact validated mappings.

    When engine_key is omitted, the result is the union across operational
    engines. Callers that render per-engine metrics should pass engine_key.
    """
    if not entitlements_v2_enabled():
        return set()
    engines = (normalize_engine_key(engine_key),) if engine_key else (
        "desktop_trading", "gateway", "reporting", "iec"
    )
    providers: set[str] = set()
    for candidate_engine in engines:
        if not candidate_engine or candidate_engine == "financial":
            continue
        try:
            entitlement_key = ENGINE_ENTITLEMENTS[candidate_engine]
            from app.services.entitlements_v2.contracts import EntitlementError
            from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement
            evaluate_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=entitlement_key,
            )
            engine_row = db.execute(
                ENGINE_VALIDATION_SQL, {"engine_key": candidate_engine}
            ).mappings().first()
            if not engine_row or str(engine_row.get("validation_status") or "") != "validated":
                continue
            candidates = db.execute(
                text(
                    """
                    SELECT a.adapter_key, a.provider_code
                    FROM public.ttl_acquisition_adapters_v2 a
                    WHERE a.engine_key = :engine_key
                      AND a.implementation_status = 'validated'
                      AND a.verified_at IS NOT NULL
                      AND NULLIF(BTRIM(a.source_reference), '') IS NOT NULL
                      AND NULLIF(BTRIM(a.source_sha256), '') IS NOT NULL
                    ORDER BY a.adapter_key
                    """
                ),
                {"engine_key": candidate_engine},
            ).mappings().all()
            for row in candidates:
                provider = normalize_provider_code(row.get("provider_code"), engine_key=candidate_engine)
                if candidate_engine == "gateway" and provider not in GATEWAY_PROVIDER_ALLOWLIST:
                    continue
                try:
                    ensure_acquisition_adapter_access(
                        db,
                        workspace_id=workspace_id,
                        engine_key=candidate_engine,
                        provider_code=provider,
                    )
                except HTTPException:
                    continue
                if provider:
                    providers.add(provider)
        except Exception:
            # Fail closed on catalogue/evaluator/database errors. This function
            # is used only to suppress read projections, never to grant access.
            continue
    return providers



__all__ = [
    "ENGINE_ENTITLEMENTS",
    "GATEWAY_PROVIDER_ALLOWLIST",
    "adapter_resource_key",
    "available_acquisition_providers",
    "ensure_acquisition_adapter_access",
    "ensure_acquisition_engine_entitlement",
    "entitlements_v2_enabled",
    "is_acquisition_adapter_available",
    "is_acquisition_engine_entitled",
    "normalize_engine_key",
    "normalize_provider_code",
]
