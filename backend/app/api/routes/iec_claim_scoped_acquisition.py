"""Production-safe, claim-scoped IEC acquisition using approved source-native proofs.

This route dispatches only the institutional source adapter. It reuses the
canonical UCS claim scope, approved UCS-to-UEC mappings, PSC capability
projection, persisted read grants, the shared IEC orchestrator, and UEA-backed
Evidence Registry registration. It never verifies or mutates the claim lifecycle.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_v2_optional_mapped_entitlement,
)
from app.api.deps import get_db, get_ucs_service
from app.api.route_policy_dependencies import require_route_policy
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.config import get_iec_runtime_environment, settings
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_MANAGE
from app.services.api_clients_v2.provider_dispatch_lifecycle import request_scoped_session_factory
from app.api.acquisition_entitlement import ensure_acquisition_adapter_access
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    AuthorizationDenied,
    NoEligibleRoute,
)
from app.services.institutional_evidence_connectivity.contracts.request import RoutePolicy
from app.services.institutional_evidence_connectivity.contracts.source_environment import normalize_source_environment
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GeneralAcquisitionPolicyError,
    source_profile_qualified_claim_mapping_registry,
)
from app.services.institutional_evidence_connectivity.general_acquisition_use_case import (
    _require_runtime_scope,
    _source_environment_allowed,
    validate_general_acquisition_activation,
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
from app.services.institutional_evidence_connectivity.pagination_checkpoint import (
    CursorProtectionError,
    FernetCursorProtector,
    SQLAlchemyIECCheckpointRepository,
)
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    SQLAlchemyTopologyRepository,
)
from app.services.institutional_evidence_connectivity.services.psc_adapter import capability_profiles_from_psc
from app.services.institutional_evidence_connectivity.claim_scoped_helpers import (
    claim_identity_and_lifecycle,
    resolve_claim_source_ids,
)
from app.services.provider_source_context import provider_source_context_service

router = APIRouter(tags=["Institutional Evidence Connectivity — Claim-Scoped Acquisition"])

_IEC_STANDARD_SUBMISSION = require_v2_optional_mapped_entitlement(
    "feature.iec.standard_submission",
    "operation",
    "iec.general_acquisition.submit",
)


class ClaimScopedIECBody(BaseModel):
    """Only idempotency/correlation tokens are client-controlled."""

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


class ClaimScopedIECRouteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route_id: str
    requirement_id: str
    source_node_id: str
    psc_id: str
    system_connection_id: str
    adapter_ref: str
    dispatch_family: str
    transport_outcome: str
    registration_outcome: str
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class ClaimScopedIECRequirementOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: str
    availability_state: str
    requested: bool = True
    supported: bool | None = None
    authorized: bool | None = None
    returned: bool = False
    registered: bool = False
    records_returned: int = 0
    observed_fields: list[str] = Field(default_factory=list)
    observed_record_types: list[str] = Field(default_factory=list)
    source_metric_keys_returned: list[str] = Field(default_factory=list)
    coverage_ratio: float | None = None
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)


class ClaimScopedIECErrorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str
    reason: str


class ClaimScopedIECResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contract: Literal["TTL_IEC_CLAIM_SCOPED_ACQUISITION_RESPONSE"] = "TTL_IEC_CLAIM_SCOPED_ACQUISITION_RESPONSE"
    contract_version: Literal["1.0"] = "1.0"
    status: Literal["COMPLETED", "PARTIAL", "FAILED"]
    workspace_id: int
    institutional_profile_id: str
    system_connection_id: str
    source_node_id: str
    psc_id: str
    source_environment: str
    claim_id: int
    claim_version_number: int
    claim_type: str
    mapping_registry_version: str
    selected_mapping_ids: list[str] = Field(default_factory=list)
    selected_requirement_count: int
    request_id: str
    correlation_id: str
    idempotency_key: str
    transport_outcome: str
    registration_outcome: str
    canonical_availability_state: str
    routes: list[ClaimScopedIECRouteOutput] = Field(default_factory=list)
    requirements: list[ClaimScopedIECRequirementOutput] = Field(default_factory=list)
    registered_evidence_refs: list[str] = Field(default_factory=list)
    registered_source_metric_refs: list[str] = Field(default_factory=list)
    errors: list[ClaimScopedIECErrorOutput] = Field(default_factory=list)
    claim_sufficiency_evaluated: Literal[False] = False
    claim_lifecycle_mutated: Literal[False] = False
    next_action: Literal["MATERIALIZE_CLAIM"] = "MATERIALIZE_CLAIM"


def _token(value: Any, default: str = "UNKNOWN") -> str:
    raw = getattr(value, "value", value)
    return str(raw if raw is not None else default)


def _scoped_idempotency_key(
    *,
    workspace_id: int,
    profile_id: str,
    connection_id: str,
    claim_id: int,
    version: int,
    client_key: str,
) -> str:
    material = "\0".join((
        str(workspace_id), profile_id, connection_id,
        str(claim_id), str(version), client_key,
    ))
    return "iec-claim-" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _stable_request_id(scoped_key: str) -> str:
    digest = hashlib.sha256(("request\0" + scoped_key).encode("utf-8")).hexdigest()[:32]
    return "iec-request:" + digest


def _stable_correlation_id(scoped_key: str) -> str:
    digest = hashlib.sha256(("correlation\0" + scoped_key).encode("utf-8")).hexdigest()[:32]
    return "iec-correlation:" + digest


def _stable_route_plan(route_plan: Any, scoped_key: str) -> Any:
    from dataclasses import replace

    stable_routes = []
    for route in route_plan.routes:
        family = getattr(route.dispatch_family, "value", route.dispatch_family)
        material = "\0".join((
            scoped_key,
            str(route.requirement_id),
            str(route.source_node_id),
            str(route.psc_id),
            str(route.connection_id or ""),
            str(route.adapter_ref),
            str(family),
        ))
        route_id = "iec-route:" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
        stable_routes.append(replace(route, route_id=route_id))
    return replace(route_plan, routes=tuple(stable_routes))


def _safe_errors(errors: Any) -> list[ClaimScopedIECErrorOutput]:
    output = []
    safe = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
    for item in errors or ():
        if not isinstance(item, dict):
            continue
        stage = str(item.get("stage") or "ACQUISITION").upper()
        reason = str(item.get("reason") or item.get("code") or "ACQUISITION_FAILURE").upper()
        output.append(ClaimScopedIECErrorOutput(
            stage=stage if safe.fullmatch(stage) else "ACQUISITION",
            reason=reason if safe.fullmatch(reason) else "ACQUISITION_FAILURE",
        ))
    return output


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/claim-acquisitions/{claim_id}/versions/{claim_version_number}",
    response_model=ClaimScopedIECResponse,
    summary="Acquire approved institutional proof for one persisted UCS claim version",
)
@with_workspace_rls_context
def acquire_claim_scoped_institutional_evidence(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    claim_id: int,
    claim_version_number: int,
    body: ClaimScopedIECBody,
    route_access: Any = Depends(require_route_policy("iec.general_acquisition")),
    capability_access: Any = Depends(require_v2_capability_and_optional_entitlement(
        EVIDENCE_ACQUISITION_MANAGE,
        "feature.evidence.acquisition.engine.iec",
    )),
    commercial_access: Any = Depends(_IEC_STANDARD_SUBMISSION),
    ucs_service: Any = Depends(get_ucs_service),
    db: Session = Depends(get_db),
) -> ClaimScopedIECResponse:
    """Acquire source-qualified proof without claiming sufficiency or verifying the claim."""
    if min(workspace_id, claim_id, claim_version_number) < 1 or not profile_id.strip() or not system_connection_id.strip():
        raise HTTPException(status_code=422, detail="Workspace, profile, connection, claim and version identifiers are required.")

    runtime_environment, max_age_seconds = validate_general_acquisition_activation(
        environ=get_iec_runtime_environment()
    )
    row = institutional_system_repository.get_model(workspace_id, profile_id, system_connection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Institutional source connection was not found in this workspace/profile.")
    if (
        row.workspace_id != workspace_id
        or row.institutional_profile_id != profile_id
        or row.system_connection_id != system_connection_id
    ):
        raise HTTPException(status_code=403, detail="Institutional source connection identity does not match the requested workspace scope.")
    if str(getattr(row, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional source system is decommissioned; acquisition is disabled.")
    if str(row.state or "").upper() != "CAPABILITIES_DISCOVERED" or row.last_discovery_at is None:
        raise HTTPException(status_code=409, detail="Complete connection testing and capability discovery before requesting claim proof.")
    try:
        ensure_acquisition_adapter_access(
            db, workspace_id=workspace_id, engine_key="iec", adapter_key="institutional-https-json-v1"
        )
    except Exception as exc:
        raise HTTPException(status_code=403, detail={"code": "IEC_ADAPTER_ACCESS_DENIED"}) from exc

    source_environment, _label = normalize_source_environment(row.environment)
    if not _source_environment_allowed(source_environment, runtime_environment):
        raise HTTPException(status_code=403, detail="Institutional source environment is not permitted by this deployment tier.")
    try:
        base_url = normalize_base_url(str(row.base_url or ""), environ=get_iec_runtime_environment())
    except (InstitutionalApiContractError, ValueError) as exc:
        raise HTTPException(status_code=403, detail={"code": "IEC_SOURCE_URL_POLICY_REJECTED"}) from exc

    topology_repository = SQLAlchemyTopologyRepository()
    profile = topology_repository.get_profile(workspace_id, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace.")
    if str(getattr(profile, "lifecycle_status", "ACTIVE") or "ACTIVE").upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional profile is retired; acquisition is disabled.")
    try:
        ensure_connection_test_proof_fresh(
            row, now=datetime.now(timezone.utc), max_age_seconds=max_age_seconds,
        )
    except (AuthorizationDenied, ValueError) as exc:
        raise HTTPException(status_code=409, detail={"code": "CONNECTION_TEST_PROOF_STALE_OR_INVALID"}) from exc

    # Invalidate the shared Plane-A claim cache before each lifecycle read.
    # The helper re-reads the exact persisted workspace/claim/version and requires
    # DRAFT; the route never upgrades lifecycle or treats transport success as
    # claim sufficiency.
    claim = claim_identity_and_lifecycle(
        ucs_service,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version=claim_version_number,
    )
    specification = claim.specification

    try:
        evidence_profiles = provider_source_context_service.evidence_profiles(
            workspace_id=workspace_id, psc_id=row.psc_id,
        )
        matching_profiles = tuple(
            item for item in evidence_profiles
            if getattr(item, "workspace_id", None) == workspace_id
            and str(getattr(item, "psc_id", "") or "") == str(row.psc_id)
            and getattr(item, "active", False) is True
            and str(getattr(item, "schema_identity", "") or "").strip()
                == str(getattr(row, "expected_schema_version", "") or "").strip()
        )
    except KeyError as exc:
        raise HTTPException(status_code=409, detail={"code": "IEC_SOURCE_EVIDENCE_PROFILE_NOT_FOUND"}) from exc
    if len(matching_profiles) != 1:
        raise HTTPException(status_code=409, detail={"code": "IEC_SOURCE_EVIDENCE_PROFILE_NOT_UNIQUE"})
    source_profile = matching_profiles[0]

    try:
        mapping_registry, mapping_ids = source_profile_qualified_claim_mapping_registry(
            row, source_profile,
        )
    except GeneralAcquisitionPolicyError as exc:
        raise HTTPException(status_code=503, detail={
            "code": "IEC_CLAIM_MAPPING_NOT_APPROVED",
            "message": "No approved source-specific semantic mapping is available for this exact system, schema, role and active evidence profile.",
        }) from exc

    try:
        psc_capabilities = provider_source_context_service.capabilities(
            workspace_id=workspace_id, psc_id=row.psc_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=409, detail={"code": "IEC_SOURCE_CAPABILITY_NOT_FOUND"}) from exc
    node = topology_repository.get_node(workspace_id, profile_id, row.source_node_id)
    if node is None:
        raise HTTPException(status_code=409, detail="Institutional source has no persisted topology node.")
    try:
        _profile, node = _require_runtime_scope(
            workspace_id, profile_id, row, topology_repository, source_environment,
        )
    except HTTPException:
        raise

    # Project only the exact institutional source connection and approved mapping
    # families. PSC declarations establish routing capability, not semantic approval.
    approved_mapping_families = {
        str(entry.evidence_family).strip().upper()
        for entry in mapping_registry._mappings_by_id.values()
    }
    expected_prefix = f"iec-institutional-api:{system_connection_id}:"
    capabilities = []
    for source_capability in psc_capabilities:
        history = getattr(source_capability, "historical_coverage", None) or {}
        if not isinstance(history, dict):
            continue
        if history.get("dispatch_family") != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value:
            continue
        if history.get("adapter_ref") != "institutional-https-json-v1":
            continue
        if not str(getattr(source_capability, "capability_key", "") or "").startswith(expected_prefix):
            continue
        if str(getattr(source_capability, "evidence_domain", "") or "").upper() not in approved_mapping_families:
            continue
        try:
            capabilities.extend(capability_profiles_from_psc(
                source_capability,
                source_node=node,
                adapter_ref_resolver=lambda _engine: None,
                source_evidence_profile=source_profile,
            ))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={
                "code": "IEC_SOURCE_EVIDENCE_PROFILE_INVALID",
            }) from exc
    if not capabilities:
        raise HTTPException(status_code=409, detail={"code": "IEC_SOURCE_CAPABILITY_NOT_REGISTERED"})

    try:
        checkpoint_repository = SQLAlchemyIECCheckpointRepository(
            cursor_protector=FernetCursorProtector.from_environment(),
        )
    except (CursorProtectionError, RuntimeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={"code": "IEC_PAGINATION_CHECKPOINT_UNAVAILABLE"}) from exc

    scoped_key = _scoped_idempotency_key(
        workspace_id=workspace_id,
        profile_id=profile_id,
        connection_id=system_connection_id,
        claim_id=claim_id,
        version=claim_version_number,
        client_key=body.idempotency_key,
    )
    request_id = _stable_request_id(scoped_key)
    correlation_id = body.correlation_id or _stable_correlation_id(scoped_key)

    runtime = build_persisted_institutional_source_iec_runtime(
        institutional_connection_repository=institutional_system_repository,
        topology_repository=topology_repository,
        grant_repository=IECAuthorizationGrantRepository(),
        claim_operations_service=ucs_service,
        requirement_mapping_registry=mapping_registry,
        selected_requirement_mapping_ids=mapping_ids,
        source_id_resolver=lambda w, p, ids: resolve_claim_source_ids(w, p, tuple(ids), topology_repository=topology_repository),
        institutional_connection_test_max_age_seconds=max_age_seconds,
        institutional_checkpoint_repository=checkpoint_repository,
        institutional_provider_dispatch_session_factory=request_scoped_session_factory(db),
        institutional_provider_dispatch_metering_exempt=False,
    )
    try:
        plan = runtime.plan_claim_acquisition(
            workspace_id=workspace_id,
            claim_id=claim_id,
            claim_version_number=claim_version_number,
            institutional_profile_id=profile_id,
            capabilities=tuple(capabilities),
            route_policy=RoutePolicy(
                max_routes_per_requirement=1,
                allow_declared_capabilities=True,
            ),
            idempotency_key=scoped_key,
            correlation_id=correlation_id,
            request_id=request_id,
        )
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "IEC_CLAIM_ACQUISITION_AUTHORIZATION_DENIED"}) from exc
    except (PersistedClaimAcquisitionError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ACQUISITION_PLAN_REJECTED"}) from exc

    route_plan = _stable_route_plan(plan.route_plan, scoped_key)
    selected_requirements = tuple(plan.request.requirements)
    requirements_by_id = {
        str(item.requirement_id): item for item in selected_requirements
    }
    if len(requirements_by_id) != len(selected_requirements):
        raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_MAPPING_REQUIREMENT_IDS_NOT_UNIQUE"})
    routed_requirement_ids = {
        str(item.requirement_id) for item in route_plan.routes
    }
    if any(item not in requirements_by_id for item in routed_requirement_ids):
        raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ROUTE_REFERENCES_UNKNOWN_REQUIREMENT"})

    # One routeable alternative satisfies an OR group. Distinct groups and
    # ungrouped requirements remain AND-composed. RoutePlanner deliberately
    # removes unrouteable sibling alternatives when a group has one routeable
    # path; do not reimpose provider-by-provider completeness here.
    required_units: set[tuple[str, str]] = set()
    routed_units: set[tuple[str, str]] = set()
    for requirement in selected_requirements:
        group_id = str(getattr(requirement, "proof_alternative_group_id", None) or "").strip()
        requirement_id = str(requirement.requirement_id)
        unit = ("PROOF_GROUP", group_id) if group_id else ("REQUIREMENT", requirement_id)
        required_units.add(unit)
        if requirement_id in routed_requirement_ids:
            routed_units.add(unit)
    if not route_plan.routes or routed_units != required_units:
        raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ACQUISITION_ROUTE_INCOMPLETE"})
    if route_plan.unrouteable_requirement_ids:
        unrouteable_ids = {
            str(value) for value in route_plan.unrouteable_requirement_ids
        }
        unrouteable_units = {
            (
                "PROOF_GROUP",
                str(getattr(requirements_by_id[value], "proof_alternative_group_id", "") or ""),
            )
            if getattr(requirements_by_id[value], "proof_alternative_group_id", None)
            else ("REQUIREMENT", value)
            for value in unrouteable_ids
            if value in requirements_by_id
        }
        if unrouteable_units & required_units:
            raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ACQUISITION_ROUTE_INCOMPLETE"})

    # Every route must remain bound to the one exact institutional connection
    # and the separately registered institutional adapter family. Never fall
    # back to a trading engine, a sibling connection, or a source-node alias.
    for planned_route in route_plan.routes:
        if (
            planned_route.dispatch_family != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER
            or planned_route.adapter_ref != "institutional-https-json-v1"
            or planned_route.source_node_id != row.source_node_id
            or planned_route.psc_id != row.psc_id
            or planned_route.connection_id != system_connection_id
            or planned_route.workspace_id != workspace_id
            or planned_route.institutional_profile_id != profile_id
        ):
            raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ROUTE_BINDING_MISMATCH"})

    # Commercial external-request access is evaluated after exact source/grant
    # routing and immediately before any remote source request.
    if bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        from app.api.authorization_v2_deps import _require_mapped_feature_entitlement

        _require_mapped_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key="feature.iec.external_requests",
            resource_type="operation",
            resource_key="iec.external_provider.request.dispatch",
        )

    # Re-read lifecycle immediately before dispatch to prevent an intervening
    # draft -> verified/published/locked transition from racing source acquisition.
    claim_identity_and_lifecycle(
        ucs_service,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version=claim_version_number,
    )

    try:
        result = runtime.acquire(request=plan.request, plan=route_plan)
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail={"code": "IEC_CLAIM_ACQUISITION_AUTHORIZATION_DENIED"}) from exc
    except (InstitutionalApiContractError, ValueError, KeyError, NoEligibleRoute) as exc:
        raise HTTPException(status_code=409, detail={"code": "IEC_CLAIM_ACQUISITION_FAILED"}) from exc

    route_outputs = []
    for item in getattr(result, "route_results", ()) or ():
        route_outputs.append(ClaimScopedIECRouteOutput(
            route_id=str(getattr(item, "route_id", "")),
            requirement_id=str(getattr(item, "requirement_id", "")),
            source_node_id=str(getattr(item, "source_node_id", row.source_node_id)),
            psc_id=str(getattr(item, "psc_id", row.psc_id)),
            system_connection_id=system_connection_id,
            adapter_ref=str(getattr(item, "adapter_ref", "institutional-https-json-v1")),
            dispatch_family=_token(getattr(item, "dispatch_family", AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER)),
            transport_outcome=_token(getattr(item, "transport_outcome", "FAILED")),
            registration_outcome=_token(getattr(item, "registration_outcome", "FAILED")),
            registered_evidence_refs=list(getattr(item, "registered_evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))
    requirement_outputs = []
    for item in getattr(result, "requirement_outcomes", ()) or ():
        requirement_outputs.append(ClaimScopedIECRequirementOutput(
            requirement_id=str(getattr(item, "requirement_id", "")),
            availability_state=_token(getattr(item, "availability_state", "UNKNOWN")),
            requested=bool(getattr(item, "requested", True)),
            supported=getattr(item, "supported", None),
            authorized=getattr(item, "authorized", None),
            returned=bool(getattr(item, "returned", False)),
            registered=bool(getattr(item, "registered", False)),
            records_returned=int(getattr(item, "records_returned", 0) or 0),
            observed_fields=list(getattr(item, "observed_fields", ()) or ()),
            observed_record_types=list(getattr(item, "observed_record_types", ()) or ()),
            source_metric_keys_returned=list(getattr(item, "source_metric_keys_returned", ()) or ()),
            coverage_ratio=getattr(item, "coverage_ratio", None),
            limitations=list(getattr(item, "limitations", ()) or ()),
            reason_codes=list(getattr(item, "reason_codes", ()) or ()),
            evidence_refs=list(getattr(item, "evidence_refs", ()) or ()),
            registered_source_metric_refs=list(getattr(item, "registered_source_metric_refs", ()) or ()),
        ))

    transport = _token(getattr(result, "transport_outcome", "FAILED"))
    registration = _token(getattr(result, "registration_outcome", "FAILED"))
    if transport == "SUCCEEDED" and registration == "REGISTERED":
        status: Literal["COMPLETED", "PARTIAL", "FAILED"] = "COMPLETED"
    elif registration in {"PARTIAL", "REGISTERED"} or transport == "PARTIAL":
        status = "PARTIAL"
    else:
        status = "FAILED"

    return ClaimScopedIECResponse(
        status=status,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        system_connection_id=system_connection_id,
        source_node_id=row.source_node_id,
        psc_id=row.psc_id,
        source_environment=source_environment,
        claim_id=claim_id,
        claim_version_number=claim_version_number,
        claim_type=_token(specification.claim_type),
        mapping_registry_version=plan.mapping_registry_version,
        selected_mapping_ids=list(plan.selected_mapping_ids),
        selected_requirement_count=plan.selected_requirement_count,
        request_id=str(getattr(result, "request_id", request_id)),
        correlation_id=str(getattr(result, "correlation_id", correlation_id)),
        idempotency_key=plan.request.idempotency_key,
        transport_outcome=transport,
        registration_outcome=registration,
        canonical_availability_state=_token(getattr(result, "canonical_availability_state", "UNKNOWN")),
        routes=route_outputs,
        requirements=requirement_outputs,
        registered_evidence_refs=list(getattr(result, "registered_evidence_refs", ()) or ()),
        registered_source_metric_refs=list(getattr(result, "registered_source_metric_refs", ()) or ()),
        errors=_safe_errors(getattr(result, "errors", ()) or ()),
    )
