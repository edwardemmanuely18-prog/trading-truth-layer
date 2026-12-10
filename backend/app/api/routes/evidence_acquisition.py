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

from typing import Any

from app.api.authorization_v2_deps import (
    require_v2_capability,
    require_v2_capability_and_optional_entitlement,
)
from app.api.acquisition_entitlement import (
    entitlements_v2_enabled,
    is_acquisition_adapter_available,
)
from dataclasses import asdict, is_dataclass
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.services.authorization_v2.capabilities import (
    EVIDENCE_ACQUISITION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
)

from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt4_bridge import (
    handle_mt4_bridge_message,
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


@router.get(

    "/overview",

    summary="Evidence Acquisition Overview",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ)],
)

def overview(

    workspace_id: int,

    service: EvidenceAcquisitionService = Depends(

        get_evidence_acquisition_service,

    ),
    db: Session = Depends(get_db),

):

    overview = service.overview()
    if not entitlements_v2_enabled():
        return overview

    # When commercial enforcement is enabled, show only engines that have an
    # effective workspace grant plus a fully validated adapter/mapping.
    engine_aliases = {
        "desktop": "desktop_trading",
        "gateway": "gateway",
        "financial": "financial",
    }
    source_rows = service.sources(workspace_id)
    visible_sources = []
    for item in source_rows:
        engine_key = engine_aliases.get(
            str(item.get("engine") or "").strip().lower(),
            str(item.get("engine") or ""),
        )
        if is_acquisition_adapter_available(
            db,
            workspace_id=workspace_id,
            engine_key=engine_key,
            provider_code=item.get("name"),
        ):
            visible_sources.append(item)
    data = asdict(overview) if is_dataclass(overview) else dict(overview)
    allowed = {
        key for key, engine_key in engine_aliases.items()
        if any(str(item.get("engine") or "").strip().lower() in {key, engine_key, f"{engine_key}_engine"} for item in visible_sources)
    }
    data["engines"] = {key: value for key, value in (data.get("engines") or {}).items() if key in allowed}
    data["providers"] = {
        "total": len(visible_sources),
        "certified": sum(bool(item.get("certified")) for item in visible_sources),
        "active": sum(bool(item.get("active")) for item in visible_sources),
        "synchronizing": 0,
        "failed": 0,
    }
    data["summary"] = {
        "connected_sources": sum(bool(item.get("connected")) for item in visible_sources),
        "registered_adapters": len(visible_sources),
        "active_synchronizations": 0,
        "evidence_packages": 0,
    }
    runtime = dict(data.get("runtime") or {})
    runtime["registered_engines"] = len(allowed)
    runtime["running_engines"] = sum(bool(value.get("healthy")) for value in data["engines"].values())
    runtime["active_connections"] = sum(int(item.get("connected_connections") or 0) for item in visible_sources)
    runtime["synchronization_jobs"] = 0
    data["runtime"] = runtime
    bridge = dict(data.get("bridge") or {})
    for key in list(bridge):
        if key.startswith("desktop") and "desktop" not in allowed:
            bridge[key] = False if isinstance(bridge[key], bool) else 0
        elif key.startswith("gateway") and "gateway" not in allowed:
            bridge[key] = False if isinstance(bridge[key], bool) else 0
        elif key.startswith("financial"):
            bridge[key] = False if isinstance(bridge[key], bool) else 0
    data["bridge"] = bridge
    return data


# ============================================================================
# Sources
# ============================================================================


@router.get(

    "/sources",

    summary="Evidence Acquisition Sources",
    dependencies=[Depends(_EVIDENCE_ACQUISITION_READ), Depends(_EVIDENCE_ACQUISITION_SOURCES_READ)],
)

def sources(

    workspace_id: int,

    service: EvidenceAcquisitionService = Depends(

        get_evidence_acquisition_service,

    ),
    db: Session = Depends(get_db),

):

    rows = service.sources(workspace_id)
    if not entitlements_v2_enabled():
        return rows
    engine_aliases = {
        "desktop": "desktop_trading",
        "desktop_trading_engine": "desktop_trading",
        "gateway": "gateway",
        "gateway_trading_engine": "gateway",
        "financial": "financial",
        "financial_engine": "financial",
    }
    return [
        item for item in rows
        if is_acquisition_adapter_available(
            db,
            workspace_id=workspace_id,
            engine_key=engine_aliases.get(str(item.get("engine") or "").strip().lower(), str(item.get("engine") or "")),
            provider_code=item.get("name"),
        )
    ]


# ============================================================================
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

def diagnostics(

    workspace_id: int,

    service: EvidenceAcquisitionService = Depends(

        get_evidence_acquisition_service,

    ),

):

    return service.diagnostics()


@bridge_router.post(
    "/mt4-bridge",
    summary="MT4 Desktop Bridge Transport",
)
def mt4_bridge_transport(
    message: dict,
    authorization: str | None = Header(
        default=None,
    ),
):
    """
    Transport-only rendezvous endpoint for the MT4 desktop bridge.

    No evidence acquisition or canonicalization occurs here.
    """

    if not isinstance(
        message,
        dict,
    ):
        return {
            "protocol_version": "1.0",
            "request_id": "",
            "operation": "unknown",
            "ok": False,
            "data": None,
            "error": {
                "code": "MT4_REQUEST_INVALID",
                "message": (
                    "MT4 bridge request must be a JSON object."
                ),
            },
        }

    return handle_mt4_bridge_message(
        message,
        authorization=authorization,
    )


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