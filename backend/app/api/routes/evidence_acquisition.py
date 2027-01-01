"""
Trading Truth Layer (TTL)

Evidence Acquisition API

Canonical API for the institutional
Evidence Acquisition domain.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi import Depends

from fastapi import Header
from sqlalchemy import text
import hashlib

from typing import Any

from app.api.authorization_v2_deps import (
    require_v2_capability,
    require_v2_capability_and_optional_entitlement,
)
from app.api.acquisition_entitlement import (
    entitlements_v2_enabled,
    is_acquisition_engine_entitled,
    normalize_engine_key,
)
from dataclasses import asdict, is_dataclass
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.core.rls_context import set_rls_context
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.services.authorization_v2.capabilities import (
    EVIDENCE_ACQUISITION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import (
    handle_mt4_bridge_message,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_persistent_bridge import (
    handle_mt4_persistent_bridge_message,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt5_persistent_bridge import (
    handle_mt5_persistent_bridge_message,
)
from app.services.evidence_acquisition.gateway_engine.ibkr_persistent_bridge import (
    handle_ibkr_persistent_bridge_message,
    IBKRBridgeAuthorizationError,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.motivewave_bridge import (
    handle_motivewave_bridge_message,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.multicharts_bridge import (
    handle_multicharts_bridge_message,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.ninjatrader_bridge import (
    build_default_bridge,
    NinjaTraderBridgeError,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.sierrachart_bridge import (
    build_default_bridge as build_sierrachart_bridge,
    SierraChartBridgeError,
)

from app.services.evidence_acquisition.bootstrap import (
    bootstrap,
)

from app.services.evidence_acquisition.service import (
    EvidenceAcquisitionService,
)
from app.services.evidence_acquisition.provider_identity import (
    TransportIdentity,
    resolve_provider_identity,
)

# ============================================================================
# Router
# ============================================================================

router = APIRouter(
    prefix="/workspaces/{workspace_id}/evidence-acquisition",
    tags=["Evidence Acquisition"],
)

bridge_router = APIRouter(
    prefix="/evidence-acquisition",
    tags=["Evidence Acquisition Bridge"],
)

_EVIDENCE_ACQUISITION_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ, "feature.evidence.acquisition.access"
)
_EVIDENCE_ACQUISITION_SOURCES_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ, "feature.evidence.acquisition.sources.read"
)
_EVIDENCE_ACQUISITION_DIAGNOSTICS_READ = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_MANAGE, "feature.evidence.acquisition.diagnostics.read"
)
_EVIDENCE_ACQUISITION_MANAGE = require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)


# ============================================================================
# Dependencies
# ============================================================================


def get_evidence_acquisition_service(
) -> EvidenceAcquisitionService:
    """
    Canonical Evidence Acquisition Service.
    """

    return bootstrap.service


# ============================================================================
# Overview
# ============================================================================


def _engine_bucket(engine_value: Any) -> str | None:
    normalized = normalize_engine_key(engine_value)
    return {
        "desktop_trading": "desktop",
        "gateway": "gateway",
        "financial": "financial",
    }.get(normalized or "")


def _workspace_projection(
    workspace_id: int,
    *,
    service: EvidenceAcquisitionService,
    db: Session,
) -> dict[str, Any]:
    """Return workspace-persisted acquisition facts under engine entitlements.

    Engine entitlement controls read visibility. Adapter certification remains
    enforced by the existing verification and synchronization action routes.
    """
    entitled: dict[str, bool] = {}
    for bucket, engine_key in (
        ("desktop", "desktop_trading"),
        ("gateway", "gateway"),
        ("financial", "financial"),
    ):
        entitled[bucket] = (
            is_acquisition_engine_entitled(
                db,
                workspace_id=workspace_id,
                engine_key=engine_key,
            )
            if entitlements_v2_enabled()
            else True
        )

    # Read-only visibility follows the Evidence Acquisition workspace grant.
    # Engine entitlements are reported separately and remain enforced by each
    # operational test/verify/synchronize route; they do not erase saved records.
    projection = service.overview_sources_readonly(workspace_id, db=db)
    visible_connections = projection.get("workspace_connections", [])
    visible_providers = projection.get("provider_definitions", [])
    visible_engines = {
        key for key, allowed in entitled.items() if allowed
    }
    evidence_registry = projection.get("evidence_registry") or {}
    return {
        **projection,
        "workspace_connections": visible_connections,
        "provider_definitions": visible_providers,
        "entitled_engines": entitled,
        "visible_engines": sorted(visible_engines),
        "evidence_registry": evidence_registry,
    }


@router.get(
    "/overview",
    summary="Evidence Acquisition Overview",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ)],
)
@with_workspace_rls_context
def overview(
    workspace_id: int,
    service: EvidenceAcquisitionService = Depends(get_evidence_acquisition_service),
    db: Session = Depends(get_db),
):
    try:
        runtime_overview = service.overview()
        data = asdict(runtime_overview) if is_dataclass(runtime_overview) else dict(runtime_overview)
    except Exception:
        # Runtime process metadata is best-effort. A restart or optional runtime
        # failure must not hide persisted workspace connections or Registry facts.
        data = {
            "runtime": {
                "state": "unavailable",
                "registered_engines": 0,
                "running_engines": 0,
                "active_connections": 0,
                "synchronization_jobs": 0,
            },
            "engines": {},
            "bridge": {"healthy": False},
        }
    projection = _workspace_projection(workspace_id, service=service, db=db)
    connection_rows = projection["workspace_connections"]
    provider_definitions = projection["provider_definitions"]

    configured = sum(int(row.get("configured_connections") or 0) for row in connection_rows)
    connected = sum(int(row.get("connected_connections") or 0) for row in connection_rows)
    healthy = sum(int(row.get("healthy_connections") or 0) for row in connection_rows)
    verified = sum(int(row.get("verified_connections") or 0) for row in connection_rows)
    synchronizing = sum(int(row.get("synchronizing_connections") or 0) for row in connection_rows)
    failed_connections = sum(int(row.get("failed_connections") or 0) for row in connection_rows)
    sync_attempts = sum(int(row.get("synchronization_count") or 0) for row in connection_rows)
    successful_syncs = sum(int(row.get("successful_synchronizations") or 0) for row in connection_rows)
    failed_syncs = sum(int(row.get("failed_synchronizations") or 0) for row in connection_rows)
    evidence_packages = sum(int(row.get("evidence_packages") or 0) for row in connection_rows)
    connected_sources = sum(
        1 for row in connection_rows
        if int(row.get("connected_connections") or 0) > 0
    )
    provider_total = len({
        (
            str(row.get("engine") or "").strip().lower(),
            str(row.get("provider") or "").strip().casefold(),
        )
        for row in connection_rows
    })
    active_providers = sum(
        1 for row in connection_rows
        if int(row.get("connected_connections") or 0) > 0
    )
    certified_providers = sum(bool(item.get("certified")) for item in provider_definitions)
    evidence_registry = projection.get("evidence_registry") or {}

    base_engines = data.get("engines") or {}
    engine_summaries: dict[str, dict[str, Any]] = {}
    for bucket in ("desktop", "gateway", "financial"):
        base = base_engines.get(bucket)
        base = asdict(base) if is_dataclass(base) else dict(base or {})
        engine_rows = [
            row for row in connection_rows
            if _engine_bucket(row.get("engine")) == bucket
        ]
        engine_summaries[bucket] = {
            "registered": bool(base.get("registered", False)),
            "healthy": bool(base.get("healthy", False)),
            "entitled": bool(projection["entitled_engines"].get(bucket, False)),
            "configured_connections": sum(int(row.get("configured_connections") or 0) for row in engine_rows),
            "connected_connections": sum(int(row.get("connected_connections") or 0) for row in engine_rows),
            "healthy_connections": sum(int(row.get("healthy_connections") or 0) for row in engine_rows),
            "verified_connections": sum(int(row.get("verified_connections") or 0) for row in engine_rows),
            "synchronizing_connections": sum(int(row.get("synchronizing_connections") or 0) for row in engine_rows),
            "failed_connections": sum(int(row.get("failed_connections") or 0) for row in engine_rows),
            "evidence_packages": sum(int(row.get("evidence_packages") or 0) for row in engine_rows),
        }

    data["summary"] = {
        "connected_sources": connected_sources,
        "registered_adapters": sum(bool(item.get("registry_registered")) for item in provider_definitions),
        "active_synchronizations": synchronizing,
        "evidence_packages": evidence_packages,
        "configured_connections": configured,
        "connected_connections": connected,
        "healthy_connections": healthy,
        "verified_connections": verified,
        "configured_provider_types": provider_total,
        "synchronization_count": sync_attempts,
        "successful_synchronizations": successful_syncs,
        "failed_synchronizations": failed_syncs,
    }
    data["providers"] = {
        # Supported identities come from the full engine catalogue; configured
        # provider types remain a separate count derived from persisted
        # workspace connections.
        "total": int(projection.get("catalogue_total", len(provider_definitions))),
        "catalogue_total": int(projection.get("catalogue_total", len(provider_definitions))),
        "configured_provider_types": provider_total,
        "certified": certified_providers,
        "active": active_providers,
        "synchronizing": synchronizing,
        "failed": failed_connections + failed_syncs,
        "configured_connections": configured,
        "connected_connections": connected,
        "verified_connections": verified,
    }
    runtime = dict(data.get("runtime") or {})
    # Runtime counters describe process-local state. Persisted workspace
    # connection counts are exposed separately in summary and providers.
    runtime["synchronization_jobs"] = int(runtime.get("synchronization_jobs") or 0)
    data["runtime"] = runtime
    data["engines"] = engine_summaries
    data["workspace_connections"] = connection_rows
    data["provider_definitions"] = provider_definitions
    data["entitled_engines"] = projection["entitled_engines"]
    data["evidence_registry"] = evidence_registry
    return data


# Sources
# ============================================================================


@router.get(
    "/sources",
    summary="Evidence Acquisition Sources",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ), Depends(_EVIDENCE_ACQUISITION_SOURCES_READ)],
)
@with_workspace_rls_context
def sources(
    workspace_id: int,
    service: EvidenceAcquisitionService = Depends(get_evidence_acquisition_service),
    db: Session = Depends(get_db),
):
    projection = _workspace_projection(workspace_id, service=service, db=db)
    connections = projection.get("workspace_connections", [])
    definitions = projection.get("provider_definitions", [])
    def normalized_engine(value: Any) -> str:
        canonical = normalize_engine_key(value)
        if canonical:
            return canonical
        return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")

    def normalized_provider(value: Any) -> str:
        key = "".join(character for character in str(value or "").casefold() if character.isalnum())
        return {
            "mt4": "metatrader4",
            "mt5": "metatrader5",
            "ibkr": "interactivebrokers",
        }.get(key, key)

    def connection_identity_key(item: dict[str, Any]) -> tuple[str, str, str]:
        engine = normalized_engine(item.get("engine"))
        provider_id = str(item.get("provider_id") or "").strip()
        if provider_id:
            return ("provider_id", engine, provider_id)
        try:
            identity = resolve_provider_identity(
                item.get("provider"),
                engine_hint=engine,
            )
        except ValueError:
            identity = None
        if identity is not None:
            if isinstance(identity, TransportIdentity):
                return ("transport_id", engine, identity.transport_id)
            return ("provider_id", engine, identity.provider_id)
        return ("legacy_name", engine, normalized_provider(item.get("provider")))

    connection_by_key = {
        connection_identity_key(item): item
        for item in connections
    }

    result: list[dict[str, Any]] = []
    for definition in definitions:
        engine = normalized_engine(definition.get("engine"))
        name = str(definition.get("name") or "").strip()
        if not name:
            continue
        definition_provider_id = str(definition.get("provider_id") or "").strip()
        definition_transport_id = str(definition.get("transport_id") or "").strip()
        definition_kind = definition.get("identity_kind")
        if not definition_provider_id and not definition_transport_id:
            try:
                definition_identity = resolve_provider_identity(
                    name,
                    engine_hint=engine,
                )
            except ValueError:
                definition_identity = None
            if definition_identity is not None:
                if isinstance(definition_identity, TransportIdentity):
                    definition_kind = "transport"
                    definition_transport_id = definition_identity.transport_id
                else:
                    definition_kind = "provider"
                    definition_provider_id = definition_identity.provider_id

        identity_key = (
            ("transport_id", engine, definition_transport_id)
            if definition_kind == "transport" and definition_transport_id
            else ("provider_id", engine, definition_provider_id)
            if definition_provider_id
            else ("legacy_name", engine, normalized_provider(name))
        )
        aggregate = connection_by_key.get(identity_key, {})
        if not aggregate and definition.get("identity_kind") == "transport":
            aggregate = connection_by_key.get(
                ("transport_id", engine, str(definition.get("transport_id"))),
                {},
            )
        if not aggregate:
            aggregate = connection_by_key.get(
                ("legacy_name", engine, normalized_provider(name)),
                {},
            )
        configured = int(aggregate.get("configured_connections") or 0)
        connected = int(aggregate.get("connected_connections") or 0)
        healthy = int(aggregate.get("healthy_connections") or 0)

        result.append({
            "name": name,
            "engine": engine,
            "provider_id": definition.get("provider_id"),
            "identity_kind": definition.get("identity_kind", "provider"),
            "transport_id": definition.get("transport_id"),
            "engine_id": definition.get("engine_id"),
            "target": definition.get("target"),
            "maturity": definition.get("maturity", "legacy_unclassified"),
            "pack": definition.get("pack"),
            "legacy_provider_code": definition.get("legacy_provider_code"),
            "adapter_readiness": definition.get("adapter_readiness"),
            "readiness_state": definition.get("readiness_state", "unknown"),
            "new_connection_eligible": bool(definition.get("new_connection_eligible", False)),
            "connection_test_eligible": bool(definition.get("connection_test_eligible", False)),
            "can_acquire_evidence": bool(definition.get("can_acquire_evidence", False)),
            "provider_type": definition.get("provider_type", "Provider"),
            "catalogue_registered": bool(definition.get("catalogue_registered", False)),
            "registry_registered": bool(definition.get("registry_registered", False)),
            "engine_registry_registered": bool(definition.get("engine_registry_registered", False)),
            "certified": bool(definition.get("certified", False)),
            "registry_state": str(definition.get("registry_state") or "unknown"),
            "configured_connections": configured,
            "connected_connections": connected,
            "healthy_connections": healthy,
            "verified_connections": int(aggregate.get("verified_connections") or 0),
            "synchronizing_connections": int(aggregate.get("synchronizing_connections") or 0),
            "failed_connections": int(aggregate.get("failed_connections") or 0),
            "synchronization_count": int(aggregate.get("synchronization_count") or 0),
            "successful_synchronizations": int(aggregate.get("successful_synchronizations") or 0),
            "failed_synchronizations": int(aggregate.get("failed_synchronizations") or 0),
            "evidence_packages": int(aggregate.get("evidence_packages") or 0),
            "active": connected > 0,
            "connected": connected > 0,
            "state": (
                "healthy" if healthy > 0
                else "connected" if connected > 0
                else "configured" if configured > 0
                else "not_configured"
            ),
        })

    return result


# Synchronization
# ============================================================================


@router.get(

    "/synchronizations",

    summary="Evidence Acquisition Synchronizations",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ)],
)

def synchronizations(

    workspace_id: int,

    service: EvidenceAcquisitionService = Depends(

        get_evidence_acquisition_service,

    ),

):

    return service.synchronizations()


# ============================================================================
# Diagnostics
# ============================================================================


@router.get(

    "/diagnostics",

    summary="Evidence Acquisition Diagnostics",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ), Depends(_EVIDENCE_ACQUISITION_DIAGNOSTICS_READ)],
)

@with_workspace_rls_context
def diagnostics(
    workspace_id: int,
    service: EvidenceAcquisitionService = Depends(get_evidence_acquisition_service),
    db: Session = Depends(get_db),
):
    # The runtime snapshot is process-local. Compose it with the same
    # authorized, read-only workspace projection used by Overview and Sources
    # so saved connection and synchronization activity is not shown as UNKNOWN.
    snapshot = service.diagnostics()
    projection = _workspace_projection(workspace_id, service=service, db=db)
    connections = projection.get("workspace_connections", [])

    def sum_connections(field: str) -> int:
        return sum(int(row.get(field) or 0) for row in connections)

    configured_rows = [
        row for row in connections
        if int(row.get("configured_connections") or 0) > 0
    ]
    certified_rows = [row for row in configured_rows if bool(row.get("certified"))]
    configured_groups = len(configured_rows)
    certified_groups = len(certified_rows)

    synchronization_attempts = sum_connections("synchronization_count")
    successful_synchronizations = sum_connections("successful_synchronizations")
    failed_synchronizations = sum_connections("failed_synchronizations")
    active_synchronizations = sum_connections("synchronizing_connections")
    latest_synchronization_values = [
        row.get("latest_synchronization")
        for row in connections
        if row.get("latest_synchronization")
    ]
    latest_synchronization = max(
        latest_synchronization_values,
        key=lambda value: str(value),
        default=None,
    )

    runtime_engine_checks = {
        str(row.get("engine") or ""): row
        for row in snapshot.get("engine_checks", [])
    }
    workspace_engine_checks: list[dict[str, Any]] = []
    for bucket, title in (
        ("desktop", "Desktop Trading Engine"),
        ("gateway", "Gateway Engine"),
        ("financial", "Financial Engine"),
    ):
        engine_rows = [
            row for row in connections
            if _engine_bucket(row.get("engine")) == bucket
        ]
        configured = sum(int(row.get("configured_connections") or 0) for row in engine_rows)
        connected = sum(int(row.get("connected_connections") or 0) for row in engine_rows)
        healthy_connections = sum(int(row.get("healthy_connections") or 0) for row in engine_rows)
        verified = sum(int(row.get("verified_connections") or 0) for row in engine_rows)
        failed = sum(int(row.get("failed_connections") or 0) for row in engine_rows)
        runtime_check = runtime_engine_checks.get(bucket, {})
        runtime_registered = bool(runtime_check.get("registered"))
        runtime_healthy = bool(runtime_check.get("healthy"))
        if configured == 0:
            workspace_status = "not_configured"
        elif failed >= configured:
            workspace_status = "unhealthy"
        elif failed > 0:
            workspace_status = "degraded"
        elif (
            connected >= configured
            and healthy_connections >= configured
            and verified >= configured
        ):
            workspace_status = "healthy"
        elif connected > 0 or healthy_connections > 0 or verified > 0:
            workspace_status = "degraded"
        else:
            workspace_status = "configured"

        workspace_engine_checks.append({
            "engine": bucket,
            "component": title,
            # Workspace status is derived only from persisted connection rows.
            # Process-local engine registration is exposed independently.
            "status": workspace_status,
            "registered": runtime_registered,
            "runtime_healthy": runtime_healthy,
            "runtime_status": (
                "healthy" if runtime_registered and runtime_healthy
                else "attention" if runtime_registered
                else "not_registered"
            ),
            "configured_connections": configured,
            "connected_connections": connected,
            "healthy_connections": healthy_connections,
            "verified_connections": verified,
            "failed_connections": failed,
            "detail": (
                f"{configured} configured, {connected} connected, "
                f"{verified} verified, {healthy_connections} healthy and {failed} failed workspace connections. "
                f"Process runtime: {'registered and healthy' if runtime_registered and runtime_healthy else 'registered but needs attention' if runtime_registered else 'not registered'}."
            ),
        })

    if configured_groups == 0:
        certification_status = "not_applicable"
    elif certified_groups == configured_groups:
        certification_status = "healthy"
    elif certified_groups > 0:
        certification_status = "partial"
    else:
        certification_status = "not_recorded"

    current_workspace_connections = sum_connections("configured_connections")
    current_workspace_healthy = sum_connections("healthy_connections")
    current_workspace_verified = sum_connections("verified_connections")
    current_workspace_failed = sum_connections("failed_connections")
    successful_synchronization_coverage = sum(
        1
        for row in configured_rows
        if int(row.get("successful_synchronizations") or 0) > 0
    )
    if active_synchronizations > 0:
        synchronization_status = "running"
    elif synchronization_attempts == 0:
        synchronization_status = "not_recorded"
    elif (
        current_workspace_connections > 0
        and current_workspace_healthy >= current_workspace_connections
        and current_workspace_verified >= current_workspace_connections
        and current_workspace_failed == 0
        and successful_synchronization_coverage >= configured_groups
    ):
        # Historical failed attempts remain visible in the detail, but a
        # complete successful retry with all current connections healthy and
        # verified is the current workspace posture.
        synchronization_status = "healthy"
    elif failed_synchronizations > 0 and successful_synchronizations > 0:
        synchronization_status = "degraded"
    elif failed_synchronizations > 0:
        synchronization_status = "unhealthy"
    elif successful_synchronizations > 0:
        synchronization_status = "healthy"
    else:
        synchronization_status = "not_recorded"

    workspace_health_checks = [
        {
            "component": "Runtime",
            "status": str(snapshot.get("runtime_health") or "unknown"),
            "checked_at": snapshot.get("last_health_check"),
            "detail": f"Evidence Acquisition API process is {snapshot.get('runtime_state') or 'not reported'}.",
        },
        {
            "component": "Certification",
            "status": certification_status,
            "checked_at": None,
            "detail": (
                f"{certified_groups} of {configured_groups} configured provider groups have a positive adapter certification record. "
                "Connection verification and adapter certification are separate controls."
                if configured_groups
                else "No providers are configured in this workspace; adapter certification is not applicable."
            ),
        },
        {
            "component": "Synchronization",
            "status": synchronization_status,
            "checked_at": latest_synchronization,
            "detail": (
                f"{successful_synchronizations} successful and {failed_synchronizations} failed of "
                f"{synchronization_attempts} persisted attempts; {active_synchronizations} currently synchronizing."
            ),
        },
        *workspace_engine_checks,
    ]

    # Retain useful process-local health checks, but remove generic names that
    # are now represented by the workspace-aware rows above.
    replaced_components = {
        "runtime", "certification", "synchronization",
        "desktoptradingengine", "gatewayengine", "financialengine",
    }
    for check in snapshot.get("health_checks", []):
        component_key = "".join(
            character for character in str(check.get("component") or "").lower()
            if character.isalnum()
        )
        if component_key in replaced_components:
            continue
        workspace_health_checks.append({
            **check,
            "detail": "Additional process-local health-monitor check.",
        })

    statuses = [str(row.get("status") or "unknown").lower() for row in workspace_health_checks]
    snapshot["health_checks"] = workspace_health_checks
    snapshot["health_check_counts"] = {
        "total": len(statuses),
        "healthy": sum(status in {"healthy", "success", "ready"} for status in statuses),
        "degraded": sum(status in {"degraded", "partial", "attention"} for status in statuses),
        "unhealthy": sum(status in {"unhealthy", "failed", "error"} for status in statuses),
        "informational": sum(status in {"running", "configured", "not_configured", "not_registered", "not_applicable", "not_certified"} for status in statuses),
        "not_recorded": sum(status == "not_recorded" for status in statuses),
        "unknown": sum(status == "unknown" for status in statuses),
    }
    snapshot["workspace_summary"] = {
        "configured_connections": sum_connections("configured_connections"),
        "connected_connections": sum_connections("connected_connections"),
        "healthy_connections": sum_connections("healthy_connections"),
        "verified_connections": sum_connections("verified_connections"),
        "failed_connections": sum_connections("failed_connections"),
        "synchronization_attempts": synchronization_attempts,
        "successful_synchronizations": successful_synchronizations,
        "failed_synchronizations": failed_synchronizations,
        "successful_synchronization_provider_group_coverage": successful_synchronization_coverage,
        "active_synchronizations": active_synchronizations,
        "latest_synchronization": latest_synchronization,
        "configured_provider_groups": configured_groups,
        "certified_provider_groups": certified_groups,
    }
    snapshot["workspace_engine_checks"] = workspace_engine_checks
    snapshot["workspace_id"] = workspace_id
    return snapshot


@bridge_router.post(
    "/mt4-bridge",
    summary="MT4 Desktop Bridge Transport",
)
def mt4_bridge_transport(
    message: dict,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """
    MT4 bridge rendezvous endpoint.

    New personalized EAs include their exact workspace and Provider Connection
    identity in the request envelope. Their bearer token is verified against
    that row before its RLS scope is established. Legacy messages without the
    scoped identity continue through the compatibility transport.
    """
    if not isinstance(message, dict):
        return {
            "protocol_version": "1.0",
            "request_id": "",
            "operation": "unknown",
            "ok": False,
            "data": None,
            "error": {
                "code": "MT4_REQUEST_INVALID",
                "message": "MT4 bridge request must be a JSON object.",
            },
        }

    has_workspace = message.get("workspace_id") is not None
    has_connection = bool(str(message.get("connection_id") or "").strip())
    if has_workspace or has_connection:
        request_id = str(message.get("request_id") or "")
        operation = str(message.get("operation") or "unknown")
        header = str(authorization or "").strip()
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if not (has_workspace and has_connection and 32 <= len(token) <= 256):
            db.rollback()
            return {
                "protocol_version": "1.0",
                "request_id": request_id,
                "operation": operation,
                "ok": False,
                "data": None,
                "error": {"code": "MT4_BRIDGE_UNAUTHORIZED", "message": "The MT4 bridge credential or connection identity is invalid."},
            }

        try:
            workspace_id = int(message["workspace_id"])
        except (TypeError, ValueError, OverflowError):
            workspace_id = 0
        connection_id = str(message["connection_id"]).strip()
        if workspace_id <= 0:
            db.rollback()
            return {
                "protocol_version": "1.0",
                "request_id": request_id,
                "operation": operation,
                "ok": False,
                "data": None,
                "error": {"code": "MT4_BRIDGE_UNAUTHORIZED", "message": "The MT4 bridge credential or connection identity is invalid."},
            }

        # This SECURITY DEFINER verifier is the only pre-RLS identity lookup.
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        verified = db.execute(
            text(
                """
                SELECT workspace_id, connection_id
                  FROM public.ttl_mt4_connection_bridge_authenticate_v1(
                        CAST(:workspace_id AS integer),
                        CAST(:connection_id AS varchar),
                        CAST(:token_hash AS varchar(64))
                  )
                """
            ),
            {
                "workspace_id": workspace_id,
                "connection_id": connection_id,
                "token_hash": token_hash,
            },
        ).mappings().first()

        if (
            not verified
            or int(verified["workspace_id"]) != workspace_id
            or str(verified["connection_id"]) != connection_id
        ):
            db.rollback()
            return {
                "protocol_version": "1.0",
                "request_id": request_id,
                "operation": operation,
                "ok": False,
                "data": None,
                "error": {"code": "MT4_BRIDGE_UNAUTHORIZED", "message": "The MT4 bridge credential or connection identity is invalid."},
            }

        set_rls_context(db, workspace_id=int(verified["workspace_id"]))
        return handle_mt4_persistent_bridge_message(
            message,
            authorization=authorization,
            db=db,
            workspace_id=int(verified["workspace_id"]),
            connection_id=str(verified["connection_id"]),
        )

    # Backward-compatible transport for already-installed legacy bridges.
    return handle_mt4_bridge_message(message, authorization=authorization)


@bridge_router.post(
    "/mt5-bridge",
    summary="MT5 Desktop Bridge Transport",
)
def mt5_bridge_transport(
    message: dict,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """Connection-scoped MT5 EA transport; authentication precedes workspace RLS."""
    if not isinstance(message, dict):
        return {
            "protocol_version": "1.0", "request_id": "", "operation": "unknown",
            "ok": False, "data": None,
            "error": {"code": "MT5_REQUEST_INVALID", "message": "MT5 bridge request must be a JSON object."},
        }

    request_id = str(message.get("request_id") or "")
    operation = str(message.get("operation") or "unknown")
    header = str(authorization or "").strip()
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    try:
        workspace_id = int(message.get("workspace_id"))
    except (TypeError, ValueError, OverflowError):
        workspace_id = 0
    connection_id = str(message.get("connection_id") or "").strip()
    if workspace_id <= 0 or not connection_id or not 32 <= len(token) <= 256:
        db.rollback()
        return {
            "protocol_version": "1.0", "request_id": request_id, "operation": operation,
            "ok": False, "data": None,
            "error": {"code": "MT5_BRIDGE_UNAUTHORIZED", "message": "The MT5 bridge credential or connection identity is invalid."},
        }

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    verified = db.execute(
        text("""
            SELECT workspace_id, connection_id
              FROM public.ttl_mt5_connection_bridge_authenticate_v1(
                    CAST(:workspace_id AS integer),
                    CAST(:connection_id AS varchar),
                    CAST(:token_hash AS varchar(64))
              )
        """),
        {"workspace_id": workspace_id, "connection_id": connection_id, "token_hash": token_hash},
    ).mappings().first()
    if (
        not verified
        or int(verified["workspace_id"]) != workspace_id
        or str(verified["connection_id"]) != connection_id
    ):
        db.rollback()
        return {
            "protocol_version": "1.0", "request_id": request_id, "operation": operation,
            "ok": False, "data": None,
            "error": {"code": "MT5_BRIDGE_UNAUTHORIZED", "message": "The MT5 bridge credential or connection identity is invalid."},
        }

    set_rls_context(db, workspace_id=int(verified["workspace_id"]))
    return handle_mt5_persistent_bridge_message(
        message, authorization=authorization, db=db,
        workspace_id=int(verified["workspace_id"]),
        connection_id=str(verified["connection_id"]),
    )


@bridge_router.post(
    "/ibkr-bridge",
    summary="IBKR Gateway paired local bridge transport",
)
def ibkr_bridge_transport(
    message: dict,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """Authenticate an IBKR bridge against one saved connection before RLS."""
    if not isinstance(message, dict):
        return {
            "protocol_version": "1.0",
            "request_id": "",
            "operation": "unknown",
            "ok": False,
            "data": None,
            "error": {
                "code": "IBKR_REQUEST_INVALID",
                "message": "IBKR bridge request must be a JSON object.",
            },
        }

    request_id = str(message.get("request_id") or "")
    operation = str(message.get("operation") or "unknown")
    header = str(authorization or "").strip()
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    try:
        workspace_id = int(message.get("workspace_id"))
    except (TypeError, ValueError, OverflowError):
        workspace_id = 0
    connection_id = str(message.get("connection_id") or "").strip()
    if workspace_id <= 0 or not connection_id or not 32 <= len(token) <= 256:
        db.rollback()
        return {
            "protocol_version": "1.0",
            "request_id": request_id,
            "operation": operation,
            "ok": False,
            "data": None,
            "error": {
                "code": "IBKR_BRIDGE_UNAUTHORIZED",
                "message": "The IBKR bridge credential or connection identity is invalid.",
            },
        }

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    try:
        verified = db.execute(
            text("""
                SELECT workspace_id, connection_id
                  FROM public.ttl_ibkr_connection_bridge_authenticate_v1(
                        CAST(:workspace_id AS integer),
                        CAST(:connection_id AS varchar),
                        CAST(:token_hash AS varchar(64))
                  )
            """),
            {
                "workspace_id": workspace_id,
                "connection_id": connection_id,
                "token_hash": token_hash,
            },
        ).mappings().first()
    except Exception:
        db.rollback()
        return {
            "protocol_version": "1.0",
            "request_id": request_id,
            "operation": operation,
            "ok": False,
            "data": None,
            "error": {
                "code": "IBKR_BRIDGE_AUTHENTICATION_UNAVAILABLE",
                "message": "IBKR bridge authentication is not installed or is temporarily unavailable.",
            },
        }

    if (
        not verified
        or int(verified["workspace_id"]) != workspace_id
        or str(verified["connection_id"]) != connection_id
    ):
        db.rollback()
        return {
            "protocol_version": "1.0",
            "request_id": request_id,
            "operation": operation,
            "ok": False,
            "data": None,
            "error": {
                "code": "IBKR_BRIDGE_UNAUTHORIZED",
                "message": "The IBKR bridge credential or connection identity is invalid.",
            },
        }

    set_rls_context(db, workspace_id=int(verified["workspace_id"]))
    try:
        return handle_ibkr_persistent_bridge_message(
            message,
            authorization=authorization,
            db=db,
            workspace_id=int(verified["workspace_id"]),
            connection_id=str(verified["connection_id"]),
        )
    except IBKRBridgeAuthorizationError:
        db.rollback()
        return {
            "protocol_version": "1.0",
            "request_id": request_id,
            "operation": operation,
            "ok": False,
            "data": None,
            "error": {
                "code": "IBKR_BRIDGE_UNAUTHORIZED",
                "message": "The IBKR bridge credential or connection identity is invalid.",
            },
        }


@bridge_router.post(
    "/motivewave-bridge",
    summary="MotiveWave Desktop Bridge Transport",
)
def motivewave_bridge_transport(
    message: dict,
    authorization: str | None = Header(
        default=None,
    ),
):
    """
    Transport-only rendezvous endpoint for the MotiveWave desktop bridge.

    No evidence acquisition, normalization, canonicalization,
    verification, or synchronization occurs here.
    """

    if not isinstance(message, dict):
        return {
            "protocol_version": "1.0",
            "request_id": "",
            "operation": "unknown",
            "ok": False,
            "data": None,
            "error": {
                "code": "MOTIVEWAVE_REQUEST_INVALID",
                "message": (
                    "MotiveWave bridge request must be a JSON object."
                ),
            },
        }

    return handle_motivewave_bridge_message(
        message,
        authorization=authorization,
    )


@router.post(
    "/multicharts-bridge",
)
def multicharts_bridge(
    request: dict[str, Any],
    authorization: str | None = Header(
        default=None,
    ),
):
    """
    MultiCharts .NET bridge rendezvous endpoint.

    Transport/session layer only.
    Evidence acquisition remains owned by the
    MultiCharts native component and the Desktop
    Trading Engine.
    """

    return handle_multicharts_bridge_message(
        request,
        authorization=authorization,
    )


# ============================================================================
# NinjaTrader Diagnostics
# ============================================================================


# Intentionally not registered as a public route. These diagnostics expose
# host bridge endpoints and provider account details; a future workspace-
# scoped, capability-gated diagnostics contract is required.
def ninjatrader_bridge_diagnostics():
    """
    Read-only diagnostics for the locally running NinjaTrader native bridge.

    IMPORTANT:
    This endpoint does not acquire, normalize, verify, or synchronize
    evidence. The actual NinjaTrader evidence acquisition remains owned by
    NinjaTraderBridge -> NinjaTraderAdapter -> Desktop Trading Engine.
    """

    try:
        bridge = build_default_bridge()

        health = bridge.health()

        diagnostics = bridge.diagnostics()

        accounts = bridge.accounts()

        return {
            "ok": bool(health.get("ok")),
            "provider": "NinjaTrader",
            "provider_version": health.get("provider_version"),
            "bridge_version": health.get("bridge_version"),
            "bridge_endpoint": bridge.base_url,
            "health": health,
            "diagnostics": diagnostics,
            "accounts": accounts,
        }

    except NinjaTraderBridgeError as exc:
        return {
            "ok": False,
            "provider": "NinjaTrader",
            "error": {
                "code": "NINJATRADER_BRIDGE_ERROR",
                "message": str(exc),
            },
        }

    except Exception as exc:
        return {
            "ok": False,
            "provider": "NinjaTrader",
            "error": {
                "code": "NINJATRADER_ENDPOINT_ERROR",
                "message": str(exc),
            },
        }


# ============================================================================
# Sierra Chart Diagnostics
# ============================================================================


# Intentionally not registered as a public route. These diagnostics expose
# host bridge endpoints and provider account details; a future workspace-
# scoped, capability-gated diagnostics contract is required.
def sierrachart_bridge_diagnostics():
    """
    Read-only diagnostics for the locally running Sierra Chart DTC server.

    This endpoint does not perform canonical evidence acquisition,
    normalization, verification, synchronization, or Evidence Registry
    writes.

    It only proves that the local TTL backend can reach Sierra Chart's
    DTC server and inspect provider-native runtime/account state.

    The actual evidence path remains:

        SierraChartBridge
            ->
        SierraChartAdapter
            ->
        Desktop Trading Engine
            ->
        canonical synchronization
    """

    try:
        bridge = build_sierrachart_bridge()

        health = bridge.health()
        diagnostics = bridge.diagnostics()
        accounts = bridge.accounts()

        return {
            "ok": bool(health.get("ok")),
            "provider": "Sierra Chart",
            "provider_version": health.get("provider_version"),
            "bridge_version": diagnostics.get("bridge_version"),
            "bridge_endpoint": bridge.base_url,
            "transport": diagnostics.get("transport"),
            "health": health,
            "diagnostics": diagnostics,
            "accounts": accounts,
        }

    except SierraChartBridgeError as exc:
        return {
            "ok": False,
            "provider": "Sierra Chart",
            "error": {
                "code": "SIERRACHART_BRIDGE_ERROR",
                "message": str(exc),
            },
        }

    except Exception as exc:
        return {
            "ok": False,
            "provider": "Sierra Chart",
            "error": {
                "code": "SIERRACHART_ENDPOINT_ERROR",
                "message": str(exc),
            },
        }


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [

    "router",
    
]