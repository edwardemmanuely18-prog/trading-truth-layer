"""Authenticated, staging-only claim-scoped IEC acquisition API.

The route is disabled by default. It is intentionally restricted to the
synthetic institutional JSON fixture, one exact canonical UCS TRADING/DEAL
support mapping, a dedicated allow-listed staging PostgreSQL database, and a
fresh persisted connection-test proof. It does not materialize claims, mutate
claim lifecycle, or issue a TVS verdict.
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_ucs_service
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.route_policy_dependencies import require_route_policy
from app.api.authorization_v2_deps import require_v2_capability
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_MANAGE
from app.services.provider_connections.service import provider_connections_service
from app.services.provider_source_context import provider_source_context_service
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    AuthorizationDenied,
    MetricPolicy,
    Pillar,
)
from app.services.institutional_evidence_connectivity.contracts.source_environment import (
    normalize_source_environment,
)
from app.services.institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    normalize_base_url,
)
from app.services.institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    ensure_connection_test_proof_fresh,
)
from app.services.institutional_evidence_connectivity.integrations.persisted_runtime import (
    PersistedClaimAcquisitionError,
    build_persisted_institutional_source_iec_runtime,
)
from app.services.institutional_evidence_connectivity.institutional_system_repository import (
    institutional_system_repository,
)
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    SQLAlchemyTopologyRepository,
)
from app.services.institutional_evidence_connectivity.services.psc_adapter import (
    capability_profiles_from_psc,
)
from app.services.institutional_evidence_connectivity.services.ucs_claim_request_bridge import (
    UCSClaimRequestBridgeError,
)
from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import (
    DEFAULT_MAPPING_REGISTRY_VERSION,
    UCSRequirementMapping,
    UCSRequirementMappingError,
    UCSRequirementMappingRegistry,
)
from app.services.institutional_evidence_connectivity.contracts.request import RoutePolicy
from app.services.api_clients_v2.provider_dispatch_lifecycle import request_scoped_session_factory


# This exact host/database pair is already used by the repository's protected
# staging smoke runner. It is an additional deny-by-default guard, not a secret.
_EXPECTED_STAGING_DB_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
_EXPECTED_STAGING_DB_NAME = "neondb"
_FIXTURE_BASE_URL = "http://127.0.0.1:8877"
_FIXTURE_HEALTH_PATH = "/health"
_FIXTURE_CAPABILITIES_PATH = "/.well-known/ttl-capabilities"
_FIXTURE_ACQUISITION_PATH = "/api/v1/ttl/acquire"
_STAGING_MAPPING_ID = "staging-trading-deal-fixture-v1"
_STAGING_RISK_MAPPING_ID = "staging-risk-snapshot-var-fixture-v1"
_STAGING_DEAL_SYSTEM_ID = "ttl-synthetic-institutional-source"
_STAGING_DEAL_SCHEMA_VERSION = "synthetic-schema-1.1"
_STAGING_RISK_SYSTEM_ID = "risk-core"
_STAGING_RISK_SCHEMA_VERSION = "risk-v1"
_STAGING_FIXTURE_MARKER = "SYNTHETIC_FIXTURE_ONLY"

router = APIRouter(tags=["Institutional Evidence Connectivity — Claim Acquisition"])
topology_repository = SQLAlchemyTopologyRepository()
grant_repository = IECAuthorizationGrantRepository()


class ClaimScopedAcquisitionBody(BaseModel):
    """Only operational idempotency/correlation data is client-controlled."""

    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$",
    )
    correlation_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$",
    )


class ClaimAcquisitionRouteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route_id: str
    requirement_id: str
    source_node_id: str
    psc_id: str
    connection_id: str | None
    adapter_ref: str
    dispatch_family: str
    transport_outcome: str
    registration_outcome: str
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class ClaimAcquisitionRequirementOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: str
    availability_state: str
    requested: bool
    supported: bool | None = None
    authorized: bool | None = None
    returned: bool
    registered: bool
    records_returned: int
    observed_fields: list[str] = Field(default_factory=list)
    observed_record_types: list[str] = Field(default_factory=list)
    coverage_ratio: float | None = None
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class ClaimAcquisitionErrorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str
    reason: str


class ClaimScopedAcquisitionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contract: Literal["TTL_IEC_CLAIM_ACQUISITION_RESPONSE"] = "TTL_IEC_CLAIM_ACQUISITION_RESPONSE"
    contract_version: Literal["1.0"] = "1.0"
    status: Literal["COMPLETED", "PARTIAL", "FAILED"]
    workspace_id: int
    institutional_profile_id: str
    system_connection_id: str
    source_node_id: str
    psc_id: str
    source_environment: Literal["TEST"] = "TEST"
    claim_id: int
    claim_version_number: int
    mapping_registry_version: str
    selected_mapping_ids: list[str]
    selected_requirement_count: int
    request_id: str
    correlation_id: str
    idempotency_key: str
    transport_outcome: str
    registration_outcome: str
    canonical_availability_state: str
    routes: list[ClaimAcquisitionRouteOutput] = Field(default_factory=list)
    requirements: list[ClaimAcquisitionRequirementOutput] = Field(default_factory=list)
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)
    errors: list[ClaimAcquisitionErrorOutput] = Field(default_factory=list)
    fixture_marker: Literal["SYNTHETIC_FIXTURE_ONLY"] = "SYNTHETIC_FIXTURE_ONLY"
    claim_sufficiency_evaluated: Literal[False] = False
    tvs_verdict: None = None
    claim_lifecycle_mutated: Literal[False] = False


def _read_env_bool(environ: dict[str, str], name: str) -> bool:
    return str(environ.get(name, "")).strip().lower() == "true"


def validate_staging_activation(
    *,
    environ: dict[str, str] | None = None,
    database_url: URL | None = None,
) -> int:
    """Return connection-proof max age or raise 503 when staging gates fail.

    Production has no mapping entry and no active dispatch. This route only opens
    if every explicit process flag, expected database identity and fixture policy
    is satisfied. The expected DB URL is inspected in-memory and never returned.
    """
    env = os.environ if environ is None else environ
    disabled = HTTPException(
        status_code=503,
        detail={
            "code": "IEC_CLAIM_ACQUISITION_DISABLED",
            "message": "Staging-only claim acquisition is disabled or its safety configuration is incomplete.",
        },
    )
    if not _read_env_bool(dict(env), "TTL_IEC_CLAIM_ACQUISITION_ENABLED"):
        raise disabled
    if str(env.get("ENVIRONMENT", "")).strip().lower() != "test":
        raise disabled
    if not _read_env_bool(dict(env), "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE"):
        raise disabled
    if str(env.get("IEC_EXPECTED_STAGING_HOST", "")).strip().lower() != _EXPECTED_STAGING_DB_HOST:
        raise disabled
    if str(env.get("IEC_EXPECTED_STAGING_DATABASE", "")).strip().lower() != _EXPECTED_STAGING_DB_NAME:
        raise disabled

    if database_url is None:
        from app.core.db import database_url as application_database_url
        database_url = application_database_url
    if (
        not str(getattr(database_url, "drivername", "")).startswith("postgresql")
        or str(getattr(database_url, "host", "") or "").lower() != _EXPECTED_STAGING_DB_HOST
        or str(getattr(database_url, "database", "") or "").lower() != _EXPECTED_STAGING_DB_NAME
    ):
        raise disabled

    raw_max_age = str(env.get("TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", "")).strip()
    try:
        max_age = int(raw_max_age)
    except (TypeError, ValueError):
        raise disabled
    if max_age < 1 or max_age > 3600:
        raise disabled
    return max_age


def _build_staging_deal_mapping_registry(*, source_evidence_profile: Any | None = None) -> UCSRequirementMappingRegistry:
    """Build one fixture-only mapping from the installed canonical UCS matrix.

    It is instantiated only after the staging activation gate passes; it is not
    registered globally and never alters the empty-by-default production registry.
    """
    from app.services.claim_operations_v2.models import (
        CANONICAL_EVIDENCE_CONTRACT_VERSION,
        CLAIM_EVIDENCE_MATRIX,
        ClaimType,
    )

    canonical_requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.TRADING]
    matches = [
        requirement
        for requirement in canonical_requirements
        if str(getattr(requirement.evidence_type, "value", requirement.evidence_type)).strip().lower() == "execution"
        and tuple(requirement.source_adapter_families) == ("INSTITUTIONAL_SOURCE_ADAPTER",)
        and str(getattr(requirement.origin, "value", requirement.origin)).strip().upper() == "ACQUISITION"
    ]
    if len(matches) != 1:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "IEC_STAGING_CANONICAL_MAPPING_UNAVAILABLE",
                "message": "Installed canonical UCS matrix does not contain exactly one eligible Trading EXECUTION supporting requirement for the native DEAL fixture.",
            },
        )
    canonical_deal = matches[0]
    mapping = UCSRequirementMapping(
        mapping_id=_STAGING_MAPPING_ID,
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        ucs_methodology_version=CANONICAL_EVIDENCE_CONTRACT_VERSION,
        approval_status="APPROVED",
        approval_reference="SYNTHETIC_FIXTURE_ONLY_NOT_A_PRODUCTION_APPROVAL",
        claim_type="TRADING",
        semantic_evidence_type=canonical_deal.evidence_type,
        requirement_level=canonical_deal.level,
        requirement_role=canonical_deal.role,
        source_engines=canonical_deal.source_engines,
        source_adapter_families=canonical_deal.source_adapter_families,
        source_metric_keys=canonical_deal.source_metric_keys,
        conditional_required=canonical_deal.conditional_required,
        pillar_refs=(Pillar.TRADING,),
        claim_family="TRADING_PERFORMANCE",
        evidence_family="TRADING_ACTIVITY",
        record_types=("DEAL",),
        required_fields=("deal_id", "account_id", "deal_time", "symbol", "realized_pnl"),
        optional_fields=("commission",),
        granularity="TRANSACTION",
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
        accepted_source_metric_keys=(),
        source_profile_id=(
            str(source_evidence_profile.profile_id)
            if source_evidence_profile is not None else None
        ),
        source_evidence_profile_version=(
            int(source_evidence_profile.version)
            if source_evidence_profile is not None else None
        ),
        source_schema_version=(
            str(source_evidence_profile.schema_identity)
            if source_evidence_profile is not None else None
        ),
        source_adapter_ref=(
            "institutional-https-json-v1"
            if source_evidence_profile is not None else None
        ),
        metadata={
            "deployment_tier": "STAGING_ONLY",
            "fixture_marker": _STAGING_FIXTURE_MARKER,
            "not_for_production": True,
        },
    )
    return UCSRequirementMappingRegistry(
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        mappings=(mapping,),
    )


def _build_staging_risk_mapping_registry(*, source_evidence_profile: Any | None = None) -> UCSRequirementMappingRegistry:
    """Build the exact staging-only RISK_SNAPSHOT + var_99_1d composite mapping."""
    from app.services.claim_operations_v2.models import (
        CANONICAL_EVIDENCE_CONTRACT_VERSION,
        CLAIM_EVIDENCE_MATRIX,
        ClaimType,
    )

    matches = [
        requirement
        for requirement in CLAIM_EVIDENCE_MATRIX[ClaimType.RISK]
        if str(getattr(requirement, "evidence_type", "")).strip().lower() == "risk_snapshot"
        and tuple(getattr(requirement, "source_adapter_families", ())) == ("INSTITUTIONAL_SOURCE_ADAPTER",)
        and tuple(str(value).strip().lower() for value in getattr(requirement, "source_metric_keys", ())) == ("var_99_1d",)
        and str(getattr(getattr(requirement, "origin", ""), "value", getattr(requirement, "origin", ""))).strip().upper() == "ACQUISITION"
    ]
    if len(matches) != 1:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "IEC_STAGING_CANONICAL_RISK_MAPPING_UNAVAILABLE",
                "message": "Installed canonical UCS matrix does not contain exactly one eligible RISK_SNAPSHOT plus var_99_1d institutional supporting requirement.",
            },
        )
    canonical = matches[0]
    mapping = UCSRequirementMapping(
        mapping_id=_STAGING_RISK_MAPPING_ID,
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        ucs_methodology_version=CANONICAL_EVIDENCE_CONTRACT_VERSION,
        approval_status="APPROVED",
        approval_reference="SYNTHETIC_FIXTURE_ONLY_NOT_A_PRODUCTION_APPROVAL",
        claim_type="RISK",
        semantic_evidence_type=canonical.evidence_type,
        requirement_level=canonical.level,
        requirement_role=canonical.role,
        source_engines=canonical.source_engines,
        source_adapter_families=canonical.source_adapter_families,
        source_metric_keys=("var_99_1d",),
        conditional_required=canonical.conditional_required,
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK_CONTROLS",
        evidence_family="RISK_POSITION",
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id", "observed_at", "gross_exposure"),
        optional_fields=("net_exposure", "margin_used", "currency"),
        granularity="1d",
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
        source_profile_id=(
            str(source_evidence_profile.profile_id)
            if source_evidence_profile is not None else None
        ),
        source_evidence_profile_version=(
            int(source_evidence_profile.version)
            if source_evidence_profile is not None else None
        ),
        source_schema_version=(
            str(source_evidence_profile.schema_identity)
            if source_evidence_profile is not None else None
        ),
        source_adapter_ref=(
            "institutional-https-json-v1"
            if source_evidence_profile is not None else None
        ),
        metadata={
            "deployment_tier": "STAGING_ONLY",
            "fixture_marker": _STAGING_FIXTURE_MARKER,
            "not_for_production": True,
            "composite_contract": "RISK_SNAPSHOT_PLUS_SOURCE_VAR_99_1D",
        },
    )
    return UCSRequirementMappingRegistry(
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        mappings=(mapping,),
    )


def _staging_mapping_binding(
    system_key: str,
    expected_schema_version: str | None,
    *,
    source_evidence_profile: Any | None = None,
) -> tuple[str, UCSRequirementMappingRegistry, tuple[str, ...]]:
    """Select only one exact, server-defined staging fixture contract."""
    key = str(system_key or "").strip().casefold()
    schema = str(expected_schema_version or "").strip()
    if key == _STAGING_DEAL_SYSTEM_ID.casefold() and schema == _STAGING_DEAL_SCHEMA_VERSION:
        return (
            "TRADING_ACTIVITY",
            _build_staging_deal_mapping_registry(source_evidence_profile=source_evidence_profile),
            (_STAGING_MAPPING_ID,),
        )
    if key == _STAGING_RISK_SYSTEM_ID and schema == _STAGING_RISK_SCHEMA_VERSION:
        return (
            "RISK_POSITION",
            _build_staging_risk_mapping_registry(source_evidence_profile=source_evidence_profile),
            (_STAGING_RISK_MAPPING_ID,),
        )
    raise HTTPException(
        status_code=403,
        detail={
            "code": "IEC_STAGING_FIXTURE_SYSTEM_NOT_ALLOWLISTED",
            "message": "Only the exact DEAL or risk-core synthetic fixture system/schema pair is permitted by the staging acquisition route.",
        },
    )


def _resolve_source_ids(workspace_id: int, profile_id: str, source_ids: tuple[str, ...]) -> tuple[str, ...]:
    if workspace_id <= 0 or not profile_id or not source_ids:
        return ()
    nodes = topology_repository.list_nodes(workspace_id, profile_id)
    resolved: list[str] = []
    for source_id in source_ids:
        matches = [
            node for node in nodes
            if source_id in {node.source_node_id, node.psc_id}
        ]
        if len(matches) != 1:
            return ()
        resolved.append(matches[0].source_node_id)
    return tuple(resolved)


def _validate_staging_fixture_connection_contract(connection: Any) -> None:
    """Restrict the fixture route to the unauthenticated synthetic API contract.

    This deliberately rejects bearer references and alternate paths even when
    the base URL is the approved loopback fixture. It prevents a misconfigured
    institutional connection from sending credentials to the local fixture or
    calling a different endpoint under the same origin.
    """
    def value(name: str) -> Any:
        return connection.get(name) if isinstance(connection, dict) else getattr(connection, name, None)

    if str(value("transport_type") or "").strip().upper() != "HTTPS_JSON_API":
        raise HTTPException(403, detail={
            "code": "IEC_FIXTURE_TRANSPORT_POLICY_REJECTED",
            "message": "The staging route requires the registered institutional JSON API transport.",
        })
    if str(value("auth_mode") or "NONE").strip().upper() != "NONE" or str(value("credential_reference") or "").strip():
        raise HTTPException(403, detail={
            "code": "IEC_FIXTURE_AUTH_POLICY_REJECTED",
            "message": "The synthetic fixture connection must not carry authentication credentials.",
        })
    expected_paths = {
        "health_path": _FIXTURE_HEALTH_PATH,
        "capabilities_path": _FIXTURE_CAPABILITIES_PATH,
        "acquisition_path": _FIXTURE_ACQUISITION_PATH,
    }
    for field_name, expected in expected_paths.items():
        if str(value(field_name) or "").strip() != expected:
            raise HTTPException(403, detail={
                "code": "IEC_FIXTURE_PATH_POLICY_REJECTED",
                "message": "The synthetic fixture connection paths do not match the reviewed contract.",
            })


def _invalidate_canonical_claim_cache(ucs_service: Any, *, workspace_id: int, claim_id: int, version: int) -> None:
    """Force claim lifecycle checks to reload this exact claim version from persistence.

    ClaimOperationsService has a shared in-process Plane-A cache. A second
    load_claim_state call alone can return a cached object, so the final
    pre-dispatch lifecycle check must invalidate the exact cached version first.
    """
    cache = getattr(ucs_service, "claim_cache", None)
    invalidate = getattr(cache, "invalidate", None)
    if not callable(invalidate):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "UCS_FRESH_CLAIM_READ_UNAVAILABLE",
                "message": "IEC acquisition requires canonical claim-cache invalidation before lifecycle checks.",
            },
        )
    try:
        invalidate(workspace_id=workspace_id, claim_id=claim_id, version_number=version)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "UCS_FRESH_CLAIM_READ_UNAVAILABLE",
                "message": "Canonical claim cache could not be invalidated for a fresh persisted read.",
            },
        ) from exc


def _claim_identity_and_lifecycle(ucs_service: Any, *, workspace_id: int, claim_id: int, version: int):
    _invalidate_canonical_claim_cache(
        ucs_service, workspace_id=workspace_id, claim_id=claim_id, version=version
    )
    try:
        loaded = ucs_service.load_claim_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version,
            load_snapshot=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "UCS_CLAIM_READ_FAILED", "message": "Canonical UCS claim state could not be loaded."},
        ) from exc
    claim = getattr(loaded, "claim", None) if getattr(loaded, "found", False) else None
    if claim is None:
        raise HTTPException(status_code=404, detail="Canonical UCS claim/version not found in this workspace.")
    specification = getattr(claim, "specification", None)
    identity = getattr(specification, "identity", None)
    if specification is None or identity is None:
        raise HTTPException(status_code=409, detail="Canonical UCS claim specification identity is missing.")
    if (
        getattr(identity, "workspace_id", None) != workspace_id
        or getattr(identity, "claim_id", None) != claim_id
        or getattr(identity, "version_number", None) != version
    ):
        raise HTTPException(status_code=404, detail="Canonical UCS claim/version identity does not match the requested scope.")
    lifecycle_obj = getattr(claim, "lifecycle", None)
    lifecycle_value = getattr(getattr(lifecycle_obj, "lifecycle", None), "value", getattr(lifecycle_obj, "lifecycle", None))
    if str(lifecycle_value or "").strip().upper() != "DRAFT":
        raise HTTPException(status_code=409, detail="IEC fixture acquisition is restricted to a persisted DRAFT claim version.")
    return claim


def _safe_text(value: Any, default: str = "UNKNOWN") -> str:
    raw = getattr(value, "value", value)
    return str(raw if raw is not None else default)


def _scoped_idempotency_key(
    *, workspace_id: int, profile_id: str, connection_id: str,
    claim_id: int, claim_version_number: int, client_key: str,
) -> str:
    """Bind a client retry token to this exact workspace/connection/claim version."""
    material = "\0".join((
        str(workspace_id), profile_id, connection_id, str(claim_id),
        str(claim_version_number), client_key,
    ))
    return "iec-claim-" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _stable_claim_request_id(scoped_idempotency_key: str) -> str:
    """Return the same transport request ID for every retry of this scoped key."""
    digest = hashlib.sha256(("request\0" + scoped_idempotency_key).encode("utf-8")).hexdigest()[:32]
    return "iec-request:" + digest


def _stable_claim_correlation_id(scoped_idempotency_key: str) -> str:
    """Provide a deterministic default correlation ID when the client omits one."""
    digest = hashlib.sha256(("correlation\0" + scoped_idempotency_key).encode("utf-8")).hexdigest()[:32]
    return "iec-correlation:" + digest


def _stable_route_id(scoped_idempotency_key: str, route: Any) -> str:
    """Stabilize route_ref in the source payload across equivalent retries.

    The general planner intentionally generates fresh route IDs. For this narrow
    staging endpoint, a deterministic transport route ID is needed so retrying an
    identical idempotency key does not look like a different source request.
    """
    dispatch_family = getattr(route, "dispatch_family", "")
    dispatch_family = getattr(dispatch_family, "value", dispatch_family)
    material = "\0".join((
        scoped_idempotency_key,
        str(getattr(route, "requirement_id", "")),
        str(getattr(route, "source_node_id", "")),
        str(getattr(route, "psc_id", "")),
        str(getattr(route, "connection_id", "") or ""),
        str(getattr(route, "adapter_ref", "")),
        str(dispatch_family),
    ))
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
    return "iec-route:" + digest


def _stable_claim_route_plan(route_plan: Any, scoped_idempotency_key: str) -> Any:
    """Copy a route plan with deterministic route identifiers for this request key."""
    return replace(
        route_plan,
        routes=tuple(
            replace(route, route_id=_stable_route_id(scoped_idempotency_key, route))
            for route in route_plan.routes
        ),
    )


def _safe_errors(errors: Any) -> list[ClaimAcquisitionErrorOutput]:
    output: list[ClaimAcquisitionErrorOutput] = []
    safe_code = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
    safe_stage = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
    for item in errors or ():
        if not isinstance(item, dict):
            continue
        # Only stable machine-readable codes are returned. Free-form exception
        # text, source content, URLs and credential material are never serialized.
        raw_stage = str(item.get("stage") or "ACQUISITION").upper()
        raw_reason = str(item.get("reason") or item.get("code") or "ACQUISITION_FAILURE").upper()
        stage = raw_stage if safe_stage.fullmatch(raw_stage) else "ACQUISITION"
        reason = raw_reason if safe_code.fullmatch(raw_reason) else "ACQUISITION_FAILURE"
        output.append(ClaimAcquisitionErrorOutput(stage=stage, reason=reason))
    return output


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/claims/{claim_id}/versions/{claim_version_number}/acquisitions",
    response_model=ClaimScopedAcquisitionResponse,
    summary="Acquire one explicitly mapped institutional supporting requirement for a staging UCS claim",
)
@with_workspace_rls_context
def acquire_staging_claim_evidence(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    claim_id: int,
    claim_version_number: int,
    body: ClaimScopedAcquisitionBody,
    route_access: Any = Depends(require_route_policy("iec.claim_acquisition")),
    capability_access: Any = Depends(require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)),
    ucs_service: Any = Depends(get_ucs_service),
    db: Session = Depends(get_db),
) -> ClaimScopedAcquisitionResponse:
    """Execute one claim-scoped fixture acquisition only in the explicit staging process."""
    if min(workspace_id, claim_id, claim_version_number) < 1 or not profile_id.strip() or not system_connection_id.strip():
        raise HTTPException(status_code=422, detail="Workspace, profile, connection, claim and version identifiers are required.")
    max_age_seconds = validate_staging_activation()

    # Bind the requested path to one durable institution connection in this workspace/profile.
    row = institutional_system_repository.get_model(workspace_id, profile_id, system_connection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Institutional system connection not found in this workspace/profile.")
    if row.workspace_id != workspace_id or row.institutional_profile_id != profile_id or row.system_connection_id != system_connection_id:
        raise HTTPException(status_code=403, detail="Institutional connection identity does not match the requested scope.")
    if str(getattr(row, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional connection is decommissioned; claim acquisition is disabled.")
    profile = topology_repository.get_profile(workspace_id, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace.")
    if str(getattr(profile, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional profile is retired; claim acquisition is disabled.")
    if str(row.state or "").upper() != "CAPABILITIES_DISCOVERED" or row.last_discovery_at is None:
        raise HTTPException(status_code=409, detail="Run a successful connection test and family-scoped capability discovery before acquisition.")
    source_environment, _label = normalize_source_environment(row.environment)
    if source_environment != "TEST":
        raise HTTPException(status_code=403, detail="This acquisition endpoint accepts only institutional connections classified TEST.")
    _validate_staging_fixture_connection_contract(row)
    expected_evidence_family, _legacy_mapping_registry, _legacy_selected_mapping_ids = _staging_mapping_binding(
        str(getattr(row, "system_key", "") or ""),
        str(getattr(row, "expected_schema_version", "") or ""),
    )
    try:
        normalized_base_url = normalize_base_url(row.base_url)
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=403, detail="Institutional connection does not satisfy the staging fixture URL policy.") from exc
    if normalized_base_url != _FIXTURE_BASE_URL:
        raise HTTPException(status_code=403, detail="Only the exact configured synthetic fixture endpoint is allowed by this staging route.")
    try:
        ensure_connection_test_proof_fresh(
            row,
            now=datetime.now(timezone.utc),
            max_age_seconds=max_age_seconds,
        )
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=409, detail={"code": "CONNECTION_TEST_PROOF_STALE_OR_INVALID", "message": str(exc)}) from exc

    _claim_identity_and_lifecycle(
        ucs_service,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version=claim_version_number,
    )

    node = topology_repository.get_node(workspace_id, profile_id, row.source_node_id)
    if node is None:
        raise HTTPException(status_code=409, detail="Institutional connection has no persisted matching topology node.")
    if (
        node.workspace_id != workspace_id
        or node.institutional_profile_id != profile_id
        or node.source_node_id != row.source_node_id
        or node.psc_id != row.psc_id
        or node.connection_id != system_connection_id
        or str((node.metadata or {}).get("source_kind", "")).upper() != "INSTITUTIONAL_SYSTEM"
        or str((node.metadata or {}).get("institutional_source_environment", "")).upper() != "TEST"
    ):
        raise HTTPException(status_code=403, detail="Persisted institutional connection, PSC, topology node and source environment bindings do not match.")

    try:
        psc_capabilities = provider_source_context_service.capabilities(
            workspace_id=workspace_id,
            psc_id=row.psc_id,
        )
        persisted_evidence_profiles = provider_source_context_service.evidence_profiles(
            workspace_id=workspace_id,
            psc_id=row.psc_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=409, detail="Canonical PSC capability/evidence-profile context is unavailable.") from exc

    expected_schema_version = str(getattr(row, "expected_schema_version", "") or "").strip()
    matching_profiles = tuple(
        item for item in persisted_evidence_profiles
        if getattr(item, "workspace_id", None) == workspace_id
        and str(getattr(item, "psc_id", "") or "") == str(row.psc_id)
        and getattr(item, "active", False) is True
        and str(getattr(item, "schema_identity", "") or "").strip() == expected_schema_version
    )
    if len(matching_profiles) != 1:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "IEC_SOURCE_EVIDENCE_PROFILE_NOT_UNIQUE",
                "message": "Exactly one active persisted ProviderEvidenceProfile with the configured schema identity is required for this source connection.",
            },
        )
    source_evidence_profile = matching_profiles[0]
    if (
        not str(getattr(source_evidence_profile, "profile_id", "") or "").strip()
        or isinstance(getattr(source_evidence_profile, "version", None), bool)
        or not isinstance(getattr(source_evidence_profile, "version", None), int)
        or source_evidence_profile.version < 1
    ):
        raise HTTPException(
            status_code=409,
            detail="Persisted ProviderEvidenceProfile identity/version is incomplete.",
        )
    try:
        expected_evidence_family, mapping_registry, selected_mapping_ids = _staging_mapping_binding(
            str(getattr(row, "system_key", "") or ""),
            expected_schema_version,
            source_evidence_profile=source_evidence_profile,
        )
    except (ValueError, UCSRequirementMappingError) as exc:
        raise HTTPException(status_code=409, detail="Persisted ProviderEvidenceProfile cannot qualify this proof mapping.") from exc

    # Only family-scoped capability declarations created for this exact connection are projected.
    capabilities = []
    expected_capability_prefix = f"iec-institutional-api:{system_connection_id}:"
    for source_capability in psc_capabilities:
        historical = getattr(source_capability, "historical_coverage", None) or {}
        if not isinstance(historical, dict):
            continue
        if historical.get("dispatch_family") != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value:
            continue
        if historical.get("adapter_ref") != "institutional-https-json-v1":
            continue
        if not str(getattr(source_capability, "capability_key", "")).startswith(expected_capability_prefix):
            continue
        if str(getattr(source_capability, "evidence_domain", "")).upper() != expected_evidence_family:
            continue
        projected = capability_profiles_from_psc(
            source_capability,
            source_node=node,
            adapter_ref_resolver=lambda _engine: None,
            source_evidence_profile=source_evidence_profile,
        )
        capabilities.extend(projected)
    if not capabilities:
        raise HTTPException(
            status_code=409,
            detail=f"No family-scoped {expected_evidence_family} capability is registered for this exact institutional connection.",
        )

    runtime = build_persisted_institutional_source_iec_runtime(
        provider_connections_service=provider_connections_service,
        institutional_connection_repository=institutional_system_repository,
        topology_repository=topology_repository,
        grant_repository=grant_repository,
        claim_operations_service=ucs_service,
        requirement_mapping_registry=mapping_registry,
        selected_requirement_mapping_ids=selected_mapping_ids,
        source_id_resolver=_resolve_source_ids,
        institutional_connection_test_max_age_seconds=max_age_seconds,
        institutional_provider_dispatch_session_factory=request_scoped_session_factory(db),
        institutional_provider_dispatch_metering_exempt=True,
    )
    scoped_idempotency_key = _scoped_idempotency_key(
        workspace_id=workspace_id,
        profile_id=profile_id,
        connection_id=system_connection_id,
        claim_id=claim_id,
        claim_version_number=claim_version_number,
        client_key=body.idempotency_key,
    )
    # The source contract rejects reuse of an idempotency key with a different
    # request payload. Stable request/correlation/route IDs make an identical API
    # retry byte-equivalent at the UEC level; the original key remains scoped to
    # workspace, profile, connection, claim version and client token.
    stable_request_id = _stable_claim_request_id(scoped_idempotency_key)
    stable_correlation_id = body.correlation_id or _stable_claim_correlation_id(scoped_idempotency_key)

    try:
        planned = runtime.plan_claim_acquisition(
            workspace_id=workspace_id,
            claim_id=claim_id,
            claim_version_number=claim_version_number,
            institutional_profile_id=profile_id,
            capabilities=tuple(capabilities),
            route_policy=RoutePolicy(max_routes_per_requirement=1, allow_declared_capabilities=True),
            idempotency_key=scoped_idempotency_key,
            correlation_id=stable_correlation_id,
            request_id=stable_request_id,
        )
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_SCOPED_IEC_PLAN_AUTHORIZATION_DENIED", "message": str(exc)},
        ) from exc
    except (UCSRequirementMappingError, UCSClaimRequestBridgeError, PersistedClaimAcquisitionError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=409, detail={"code": "CLAIM_SCOPED_IEC_PLAN_REJECTED", "message": str(exc)}) from exc

    mapped_requirements = planned.request.requirements
    if len(mapped_requirements) != 1 or mapped_requirements[0].metadata.get("fixture_marker") != _STAGING_FIXTURE_MARKER:
        raise HTTPException(status_code=409, detail="Staging mapping did not resolve exactly one SYNTHETIC_FIXTURE_ONLY requirement.")
    if mapped_requirements[0].metadata.get("not_for_production") is not True or mapped_requirements[0].metadata.get("deployment_tier") != "STAGING_ONLY":
        raise HTTPException(status_code=409, detail="Selected mapping metadata is not marked staging-only.")
    source_scope = planned.request.source_environment_scope
    if source_scope is None or source_scope.mode.value != "INCLUDE" or tuple(source_scope.values) != ("TEST",):
        raise HTTPException(status_code=409, detail="Persisted canonical UCS scope must explicitly INCLUDE only source environment TEST.")
    if not planned.request.scope.account_ids:
        raise HTTPException(status_code=409, detail="Persisted canonical UCS claim scope must contain explicit account scope for the fixture.")
    requirement = mapped_requirements[0]
    if requirement.time_scope.start is None or requirement.time_scope.end is None:
        raise HTTPException(status_code=409, detail="Persisted canonical UCS claim scope must contain a bounded start/end period.")

    route_plan = _stable_claim_route_plan(planned.route_plan, scoped_idempotency_key)
    if route_plan.unrouteable_requirement_ids or len(route_plan.routes) != 1:
        raise HTTPException(status_code=409, detail={"code": "IEC_ROUTE_PLAN_NOT_EXACTLY_BOUNDED", "message": "The selected requirement did not resolve to exactly one eligible source route."})
    selected_route = route_plan.routes[0]
    if (
        selected_route.dispatch_family != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER
        or selected_route.adapter_ref != "institutional-https-json-v1"
        or selected_route.source_node_id != row.source_node_id
        or selected_route.psc_id != row.psc_id
        or selected_route.connection_id != system_connection_id
        or selected_route.workspace_id != workspace_id
        or selected_route.institutional_profile_id != profile_id
    ):
        raise HTTPException(status_code=409, detail="IEC route does not bind to the exact staging connection selected by the operator.")

    # Claim versions are immutable, but lifecycle can advance independently. Re-read immediately before dispatch.
    _claim_identity_and_lifecycle(
        ucs_service,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version=claim_version_number,
    )
    try:
        result = runtime.acquire(request=planned.request, plan=route_plan)
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "IEC_ACQUISITION_AUTHORIZATION_DENIED", "message": str(exc)}) from exc
    except (InstitutionalApiContractError, ValueError) as exc:
        raise HTTPException(status_code=409, detail={"code": "IEC_ACQUISITION_REJECTED", "message": str(exc)}) from exc

    route_outputs: list[ClaimAcquisitionRouteOutput] = []
    for item in getattr(result, "route_results", ()) or ():
        route_outputs.append(ClaimAcquisitionRouteOutput(
            route_id=str(getattr(item, "route_id", "")),
            requirement_id=str(getattr(item, "requirement_id", selected_route.requirement_id)),
            source_node_id=str(getattr(item, "source_node_id", row.source_node_id)),
            psc_id=str(getattr(item, "psc_id", row.psc_id)),
            connection_id=system_connection_id,
            adapter_ref=str(getattr(item, "adapter_ref", selected_route.adapter_ref)),
            dispatch_family=_safe_text(getattr(item, "dispatch_family", selected_route.dispatch_family)),
            transport_outcome=_safe_text(getattr(item, "transport_outcome", result.transport_outcome)),
            registration_outcome=_safe_text(getattr(item, "registration_outcome", result.registration_outcome)),
            registered_evidence_refs=list(getattr(item, "registered_evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))
    requirement_outputs: list[ClaimAcquisitionRequirementOutput] = []
    for item in getattr(result, "requirement_outcomes", ()) or ():
        requirement_outputs.append(ClaimAcquisitionRequirementOutput(
            requirement_id=str(getattr(item, "requirement_id", "")),
            availability_state=_safe_text(getattr(item, "availability_state", "UNKNOWN")),
            requested=bool(getattr(item, "requested", True)),
            supported=getattr(item, "supported", None),
            authorized=getattr(item, "authorized", None),
            returned=bool(getattr(item, "returned", False)),
            registered=bool(getattr(item, "registered", False)),
            records_returned=int(getattr(item, "records_returned", 0) or 0),
            observed_fields=list(getattr(item, "observed_fields", ()) or ()),
            observed_record_types=list(getattr(item, "observed_record_types", ()) or ()),
            coverage_ratio=getattr(item, "coverage_ratio", None),
            limitations=list(getattr(item, "limitations", ()) or ()),
            reason_codes=list(getattr(item, "reason_codes", ()) or ()),
            evidence_refs=list(getattr(item, "evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))

    transport_outcome = _safe_text(getattr(result, "transport_outcome", "FAILED"))
    registration_outcome = _safe_text(getattr(result, "registration_outcome", "FAILED"))
    if transport_outcome == "SUCCEEDED" and registration_outcome == "REGISTERED":
        status: Literal["COMPLETED", "PARTIAL", "FAILED"] = "COMPLETED"
    elif registration_outcome in {"PARTIAL", "REGISTERED"} or transport_outcome == "PARTIAL":
        status = "PARTIAL"
    else:
        status = "FAILED"

    return ClaimScopedAcquisitionResponse(
        status=status,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        system_connection_id=system_connection_id,
        source_node_id=row.source_node_id,
        psc_id=row.psc_id,
        claim_id=claim_id,
        claim_version_number=claim_version_number,
        mapping_registry_version=planned.mapping_registry_version,
        selected_mapping_ids=list(planned.selected_mapping_ids),
        selected_requirement_count=planned.selected_requirement_count,
        request_id=str(getattr(result, "request_id", planned.request.request_id)),
        correlation_id=str(getattr(result, "correlation_id", planned.request.correlation_id)),
        idempotency_key=planned.request.idempotency_key,
        transport_outcome=transport_outcome,
        registration_outcome=registration_outcome,
        canonical_availability_state=_safe_text(getattr(result, "canonical_availability_state", "UNKNOWN")),
        routes=route_outputs,
        requirements=requirement_outputs,
        registered_evidence_refs=list(getattr(result, "registered_evidence_refs", ()) or ()),
        registered_source_metric_refs=list(getattr(result, "registered_source_metric_refs", ()) or ()),
        errors=_safe_errors(getattr(result, "errors", ()) or ()),
    )


__all__ = [
    "ClaimScopedAcquisitionBody",
    "ClaimScopedAcquisitionResponse",
    "_build_staging_deal_mapping_registry",
    "_build_staging_risk_mapping_registry",
    "_staging_mapping_binding",
    "_claim_identity_and_lifecycle",
    "_invalidate_canonical_claim_cache",
    "_resolve_source_ids",
    "_stable_claim_correlation_id",
    "_stable_claim_request_id",
    "_stable_claim_route_plan",
    "_stable_route_id",
    "_validate_staging_fixture_connection_contract",
    "router",
    "validate_staging_activation",
]
