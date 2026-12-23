from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_v2_domain_access,
    require_v2_optional_mapped_entitlement,
)
from app.api.deps import get_ucs_service
from app.api.evidence_registry_entitlement import require_registry_core_access
from app.api.route_policy_dependencies import require_route_policy
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.services.dashboard_v2.diagnostics import timed_stage
from app.core.db import get_db
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalProfileModel,
    IECInstitutionalSystemConnectionModel,
    IECSourceNodeModel,
)
from app.models.public_trust_layer_v2 import PTLSubjectV2
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.claim_operations_v2.models import ClaimType
from app.services.temporal_trust_v2 import TemporalTrustError, TemporalTrustService
from app.services.investigation_center_v2.policies.access_policy import (
    CaseAccessDenied,
    require_case_access,
)
from app.services.investigation_center_v2.service import InvestigationCenterService
from app.services.public_trust_layer_v2.institutional_intelligence import (
    canonical_institutional_pillars,
    claim_matches_institutional_connections,
    safe_claim_projection,
)
from app.services.public_trust_layer_v2.institutional_source_projection import (
    safe_system_connection_projection,
)
from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
    load_claim_cei_summaries,
)
from app.services.public_trust_layer_v2.services.public_claims_service import (
    get_public_claim_cei_detail,
    get_institutional_claim_tvs_detail,
    PTLClaimSourceUnavailable,
    load_institutional_claim_tvs_availability_summaries,
)
from app.services.authorization_v2.capabilities import CLAIMS_READ
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS

# Reuse the same canonical IIS read dependency as the Investigation Centre.
# It includes the parent IIS commercial entitlement and the INVESTIGATION_READ capability.
from app.api.routes.investigation_center_v2 import _IIS_READ
from app.api.routes.trust_intelligence_v2 import (
    _TI_CORE_MAPPED_ACCESS,
    _get_institutional_profile_ti_projection,
)
from app.api.authorization_v2_deps import require_v2_intelligence_access


router = APIRouter(
    prefix="/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence",
    tags=["PTL Institutional Intelligence"],
)

_PTL_SUBJECT_READ = require_route_policy("ptl.subjects.read")
_PTL_PROFILE_PAGE_KEY = "feature.public_trust.page.fund_institution_strategy_profile.access"
_PTL_CLAIMS_PAGE_KEY = "feature.public_trust.page.public_claims_verification_records.access"
_PTL_PROFILE_PAGE = require_v2_optional_mapped_entitlement(
    _PTL_PROFILE_PAGE_KEY,
    *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[_PTL_PROFILE_PAGE_KEY],
)
_PTL_CLAIMS_PAGE = require_v2_optional_mapped_entitlement(
    _PTL_CLAIMS_PAGE_KEY,
    *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[_PTL_CLAIMS_PAGE_KEY],
)
_EVIDENCE_READ = require_v2_domain_access("evidence_registry", "read_only")
_CLAIMS_READ = require_v2_capability_and_optional_entitlement(
    CLAIMS_READ,
    "feature.claim_operations.access",
)
_INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT = 6
_MAX_IIS_CASES = 200
_MAX_CLAIM_CANDIDATES = 1000


def _active_institution_subject(db: Session, *, workspace_id: int, subject_id: UUID) -> tuple[PTLSubjectV2, IECInstitutionalProfileModel]:
    subject = (
        db.query(PTLSubjectV2)
        .filter(
            PTLSubjectV2.workspace_id == workspace_id,
            PTLSubjectV2.subject_id == subject_id,
        )
        .first()
    )
    if subject is None:
        raise HTTPException(status_code=404, detail={"code": "ptl_subject_not_found"})
    if str(subject.subject_type).upper() != "INSTITUTION":
        raise HTTPException(status_code=422, detail={"code": "institutional_intelligence_requires_institution_subject"})
    if str(subject.profile_status).upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail={"code": "institutional_profile_not_active"})
    profile_id = str(subject.iec_institutional_profile_id or "").strip()
    if not profile_id:
        raise HTTPException(status_code=409, detail={"code": "iec_institutional_identity_not_linked"})

    profile = (
        db.query(IECInstitutionalProfileModel)
        .filter(
            IECInstitutionalProfileModel.workspace_id == workspace_id,
            IECInstitutionalProfileModel.institutional_profile_id == profile_id,
        )
        .first()
    )
    if profile is None:
        raise HTTPException(status_code=409, detail={"code": "iec_institutional_identity_unavailable"})
    return subject, profile


def _institution_topology(
    db: Session,
    *,
    workspace_id: int,
    profile_id: str,
    include_nodes: bool = True,
) -> tuple[list[Any], list[Any]]:
    """Load only the IEC identity fields consumed by the profile projection.

    Claims needs only exact system-connection IDs. Evidence additionally needs
    source-node PSC/label fields and presentation-safe connection labels. Full
    IEC ORM entities are intentionally not hydrated by this read-only profile.
    """
    nodes: list[Any] = []
    if include_nodes:
        with timed_stage("ptl.profile.iec_topology.source_node_projection"):
            nodes = (
                db.query(
                    IECSourceNodeModel.source_node_id,
                    IECSourceNodeModel.psc_id,
                    IECSourceNodeModel.source_label,
                    IECSourceNodeModel.state,
                )
                .filter(
                    IECSourceNodeModel.workspace_id == workspace_id,
                    IECSourceNodeModel.institutional_profile_id == profile_id,
                )
                .all()
            )

    connection_columns = (
        (
            IECInstitutionalSystemConnectionModel.system_connection_id,
            IECInstitutionalSystemConnectionModel.system_name,
            IECInstitutionalSystemConnectionModel.vendor_name,
            IECInstitutionalSystemConnectionModel.source_role,
            IECInstitutionalSystemConnectionModel.state,
            IECInstitutionalSystemConnectionModel.source_node_id,
            IECInstitutionalSystemConnectionModel.environment,
            IECInstitutionalSystemConnectionModel.transport_type,
            IECInstitutionalSystemConnectionModel.auth_mode,
            IECInstitutionalSystemConnectionModel.last_http_status,
            IECInstitutionalSystemConnectionModel.last_test_at,
            IECInstitutionalSystemConnectionModel.last_discovery_at,
        )
        if include_nodes
        else (IECInstitutionalSystemConnectionModel.system_connection_id,)
    )
    with timed_stage("ptl.profile.iec_topology.connection_projection"):
        connections = (
            db.query(*connection_columns)
            .filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
            )
            .all()
        )
    return nodes, connections


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _json_text_marker(key: str):
    """Return a trimmed, blank-as-NULL text expression for one JSON marker."""
    return func.nullif(func.btrim(EvidenceRegistryModel.metadata_payload[key].as_string()), "")


def _institutional_evidence_predicates(
    *,
    workspace_id: int,
    profile_id: str,
    connection_ids: set[str],
    node_ids: set[str],
    psc_ids: set[str],
):
    """Build the SQL equivalent of evidence_matches_institution.

    At least one exact IEC marker must match. Every other populated identity
    marker must also agree with the selected institution's topology. This
    keeps the authoritative Python semantics while filtering before ORM rows
    or payloads are materialized.
    """
    metadata = EvidenceRegistryModel.metadata_payload
    profile_marker = _json_text_marker("institutional_profile_id")
    connection_marker = _json_text_marker("institutional_source_connection_id")
    node_marker = _json_text_marker("source_node_id")
    # Match the canonical Python rule: psc_id takes precedence when present;
    # provider_source_context_id is the fallback, not an independent OR marker.
    psc_marker = func.nullif(
        func.btrim(func.coalesce(
            func.nullif(metadata["psc_id"].as_string(), ""),
            metadata["provider_source_context_id"].as_string(),
            "",
        )),
        "",
    )

    def marker_allowed(expression, allowed_values: set[str]):
        if not allowed_values:
            return expression.is_(None)
        return or_(expression.is_(None), expression.in_(sorted(allowed_values)))

    exact_matches = [profile_marker == profile_id]
    if connection_ids:
        exact_matches.append(connection_marker.in_(sorted(connection_ids)))
    if node_ids:
        exact_matches.append(node_marker.in_(sorted(node_ids)))
    if psc_ids:
        exact_matches.append(psc_marker.in_(sorted(psc_ids)))

    return [
        EvidenceRegistryModel.workspace_id == workspace_id,
        and_(
            marker_allowed(profile_marker, {profile_id}),
            marker_allowed(connection_marker, connection_ids),
            marker_allowed(node_marker, node_ids),
            marker_allowed(psc_marker, psc_ids),
            or_(*exact_matches),
        ),
    ]


def _distribution_rows(rows, key_names: tuple[str, ...]):
    from collections import Counter

    counts = Counter()
    for row in rows:
        values = tuple(str(getattr(row, name) or "Unspecified").strip() or "Unspecified" for name in key_names)
        counts[values] += int(row.record_count or 0)
    return counts


@router.get("/evidence")
@with_workspace_rls_context
def get_institutional_subject_evidence(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _evidence_domain_access: Any = Depends(_EVIDENCE_READ),
    _registry_core_access: Any = Depends(require_registry_core_access),
) -> dict[str, Any]:
    """Return exact institution-scoped aggregates and six recent safe records.

    The profile is a summary surface. It must not hydrate up to 1,000 complete
    Evidence Registry ORM objects merely to render six recent record cards.
    Full record inspection remains in the authoritative Evidence Registry.
    """
    with timed_stage("ptl.profile.evidence.subject_profile_lookup"):
        subject, profile = _active_institution_subject(db, workspace_id=workspace_id, subject_id=subject_id)
    profile_id = str(profile.institutional_profile_id)
    with timed_stage("ptl.profile.evidence.iec_topology_lookup"):
        nodes, connections = _institution_topology(db, workspace_id=workspace_id, profile_id=profile_id)

    node_ids = {str(node.source_node_id) for node in nodes}
    psc_ids = {str(node.psc_id) for node in nodes if str(node.psc_id or "").strip()}
    connection_ids = {str(item.system_connection_id) for item in connections}
    node_by_id = {str(item.source_node_id): item for item in nodes}
    connection_by_id = {str(item.system_connection_id): item for item in connections}
    predicates = _institutional_evidence_predicates(
        workspace_id=workspace_id,
        profile_id=profile_id,
        connection_ids=connection_ids,
        node_ids=node_ids,
        psc_ids=psc_ids,
    )

    source_environment = _json_text_marker("institutional_source_environment")
    with timed_stage("ptl.profile.evidence.aggregate_query"):
        grouped_rows = (
            db.query(
                EvidenceRegistryModel.evidence_type.label("evidence_type"),
                EvidenceRegistryModel.lifecycle.label("lifecycle"),
                EvidenceRegistryModel.provider_name.label("provider_name"),
                EvidenceRegistryModel.provider_platform.label("provider_platform"),
                source_environment.label("source_environment"),
                func.count(EvidenceRegistryModel.canonical_evidence_id).label("record_count"),
            )
            .filter(*predicates)
            .group_by(
                EvidenceRegistryModel.evidence_type,
                EvidenceRegistryModel.lifecycle,
                EvidenceRegistryModel.provider_name,
                EvidenceRegistryModel.provider_platform,
                source_environment,
            )
            .all()
        )

    evidence_type_counts = _distribution_rows(grouped_rows, ("evidence_type",))
    lifecycle_counts = _distribution_rows(grouped_rows, ("lifecycle",))
    provider_counts = _distribution_rows(grouped_rows, ("provider_name", "provider_platform"))
    environment_counts = _distribution_rows(grouped_rows, ("source_environment",))
    evidence_count = sum(int(row.record_count or 0) for row in grouped_rows)

    def label_distribution(counts):
        return [
            {"label": key[0], "count": count}
            for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

    providers = [
        {"provider_name": key[0], "provider_platform": key[1], "count": count}
        for key, count in sorted(provider_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    # Select only the safe columns needed by the six cards. Canonical payload,
    # provenance payload, broker/account identifiers and raw metadata are not
    # loaded into Python or serialized by this endpoint.
    with timed_stage("ptl.profile.evidence.recent_sample_query"):
        sample_rows = (
            db.query(
                EvidenceRegistryModel.canonical_evidence_id,
                EvidenceRegistryModel.evidence_type,
                EvidenceRegistryModel.evidence_version,
                EvidenceRegistryModel.evidence_hash,
                EvidenceRegistryModel.lifecycle,
                EvidenceRegistryModel.registered_at,
                _json_text_marker("source_node_id").label("source_node_id"),
                _json_text_marker("institutional_source_connection_id").label("connection_id"),
                _json_text_marker("institutional_source_record_type").label("record_type"),
                source_environment.label("source_environment"),
            )
            .filter(*predicates)
            .order_by(EvidenceRegistryModel.registered_at.desc(), EvidenceRegistryModel.canonical_evidence_id.desc())
            .limit(_INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT)
            .all()
        )

    with timed_stage("ptl.profile.evidence.safe_sample_projection"):
        evidence: list[dict[str, Any]] = []
        for record in sample_rows:
            source_node_id = str(record.source_node_id or "").strip()
            connection_id = str(record.connection_id or "").strip()
            node = node_by_id.get(source_node_id)
            connection = connection_by_id.get(connection_id)
            source_label = (
                node.source_label if node is not None else
                connection.system_name if connection is not None else
                "Institutional source"
            )
            evidence.append({
                "canonical_evidence_id": str(record.canonical_evidence_id),
                "evidence_type": str(record.evidence_type),
                "evidence_version": int(record.evidence_version),
                "evidence_hash": str(record.evidence_hash),
                "lifecycle": str(getattr(record.lifecycle, "value", record.lifecycle)),
                "registered_at": _iso(record.registered_at),
                "source_label": str(source_label),
                "record_type": str(record.record_type) if record.record_type else None,
                "source_environment": str(record.source_environment) if record.source_environment else None,
            })

    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject.subject_id),
        "institutional_profile_id": profile_id,
        "source_topology": {
            "source_node_count": len(nodes),
            "system_connection_count": len(connections),
            "system_connections": [
                safe_system_connection_projection(
                    item,
                    source_node_state=(
                        node_by_id.get(str(item.source_node_id)).state
                        if node_by_id.get(str(item.source_node_id)) is not None
                        else None
                    ),
                )
                for item in connections
            ],
        },
        "availability": "AVAILABLE" if evidence_count else ("NO_MATCHING_RECORDS" if connections or nodes else "NOT_CONNECTED"),
        "evidence_count": evidence_count,
        "evidence": evidence,
        "distributions": {
            "evidence_types": label_distribution(evidence_type_counts),
            "lifecycles": label_distribution(lifecycle_counts),
            "providers": providers,
            "source_environments": label_distribution(environment_counts),
        },
        "scan": {
            "strategy": "DATABASE_FILTERED_EXACT_MATCH",
            "matching_record_count": evidence_count,
            "sample_limit": _INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT,
            "sample_truncated": evidence_count > _INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT,
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/claims")
@with_workspace_rls_context
def get_institutional_subject_claims(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Return canonical claims explicitly scoped to the institution's IEC connections."""
    with timed_stage("ptl.profile.claims.subject_profile_lookup"):
        _, profile = _active_institution_subject(db, workspace_id=workspace_id, subject_id=subject_id)
    profile_id = str(profile.institutional_profile_id)
    with timed_stage("ptl.profile.claims.iec_topology_lookup"):
        _, connections = _institution_topology(
            db,
            workspace_id=workspace_id,
            profile_id=profile_id,
            include_nodes=False,
        )
    connection_ids = {str(item.system_connection_id) for item in connections}

    with timed_stage("ptl.profile.claims.ucs_canonical_load"):
        try:
            if connection_ids:
                claims, claims_truncated = ucs.list_claims_for_institutional_source_connections(
                    workspace_id=workspace_id,
                    connection_ids=tuple(sorted(connection_ids)),
                    limit=_MAX_CLAIM_CANDIDATES,
                )
            else:
                claims, claims_truncated = (), False
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "institutional_claim_inventory_unavailable", "message": "The institution-scoped canonical claim query is temporarily unavailable."},
            ) from exc

    with timed_stage("ptl.profile.claims.safe_claim_projection"):
        grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
        matched_total = 0
        matched_claim_versions: list[tuple[int, int]] = []
        matched_claim_rows: list[dict[str, Any]] = []
        for claim in claims:
            matched, matched_connections = claim_matches_institutional_connections(
                claim,
                connection_ids=connection_ids,
            )
            if not matched:
                continue
            projected = safe_claim_projection(claim, matched_connection_count=matched_connections)
            pillar_number = int(projected["pillar_number"])
            if pillar_number not in range(1, 13):
                continue
            grouped[pillar_number].append(projected)
            matched_claim_rows.append(projected)
            claim_id = projected.get("claim_id")
            version_number = projected.get("version_number")
            if isinstance(claim_id, int) and claim_id > 0 and isinstance(version_number, int) and version_number > 0:
                matched_claim_versions.append((claim_id, version_number))
            matched_total += 1

    # One batched, scalar-only CEI read for all claims explicitly mapped to this
    # institution. PTL Profile receives compact summaries; full CEI detail stays
    # in PTL-02 / Claim Operations and is never hydrated here.
    with timed_stage("ptl.profile.claims.claim_cei_summary_projection"):
        cei_summaries = load_claim_cei_summaries(
            db,
            workspace_id=workspace_id,
            claim_versions=tuple(matched_claim_versions),
        )
        for pillar_claims in grouped.values():
            for projected_claim in pillar_claims:
                identity = (projected_claim.get("claim_id"), projected_claim.get("version_number"))
                projected_claim["claim_evidence_intelligence"] = cei_summaries.get(identity)

    # TVS is exposed here as availability only. Result state/band/score remain
    # in canonical PTL-02; drafts/private claims are explicitly out of scope.
    with timed_stage("ptl.profile.claims.tvs_availability_projection"):
        try:
            tvs_summaries = load_institutional_claim_tvs_availability_summaries(
                db,
                workspace_id=workspace_id,
                claims=tuple(matched_claim_rows),
            )
        except PTLClaimSourceUnavailable as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "institutional_claim_tvs_projection_unavailable",
                    "message": "The canonical TVS availability could not be reconciled to the exact institutional claim versions.",
                },
            ) from exc
        for pillar_claims in grouped.values():
            for projected_claim in pillar_claims:
                identity = (projected_claim.get("claim_id"), projected_claim.get("version_number"))
                projected_claim["tvs_verification"] = tvs_summaries.get(identity)

    with timed_stage("ptl.profile.claims.pillar_catalogue_projection"):
        for rows in grouped.values():
            rows.sort(key=lambda row: (row.get("claim_number") or 0, row.get("version_number") or 0, row.get("claim_id") or 0))

        pillars = canonical_institutional_pillars(grouped)
    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "institutional_profile_id": profile_id,
        "availability": "AVAILABLE" if matched_total else ("NO_MATCHING_RECORDS" if connection_ids else "NOT_CONNECTED"),
        "total_mapped_claim_versions": matched_total,
        "source_connection_count": len(connection_ids),
        "pillar_count": 12,
        "pillars": pillars,
        "trust_intelligence_role": "CROSS_PILLAR_SYNTHESIS",
        "trust_intelligence_synthesizes_pillars": list(range(1, 12)),
        "claim_scan": {
            "candidate_limit": _MAX_CLAIM_CANDIDATES,
            "may_have_more": claims_truncated,
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }



def _load_exact_subject_claim_version(
    *,
    db: Session,
    ucs: Any,
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
) -> Any:
    """Resolve one canonical claim version only after proving subject linkage."""
    if int(claim_id) < 1 or int(version_number) < 1:
        raise HTTPException(status_code=404, detail={"code": "institutional_claim_version_not_found"})

    _, profile = _active_institution_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    _, connections = _institution_topology(
        db,
        workspace_id=workspace_id,
        profile_id=str(profile.institutional_profile_id),
        include_nodes=False,
    )
    connection_ids = {
        str(item.system_connection_id)
        for item in connections
        if getattr(item, "system_connection_id", None)
    }
    if not connection_ids:
        raise HTTPException(status_code=404, detail={"code": "institutional_claim_version_not_found"})

    try:
        result = ucs.load_claim_state(
            workspace_id=workspace_id,
            claim_id=int(claim_id),
            version_number=int(version_number),
            load_snapshot=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "institutional_claim_source_unavailable",
                "message": "The exact canonical Claim Operations version is temporarily unavailable.",
            },
        ) from exc

    claim = getattr(result, "claim", None)
    if not bool(getattr(result, "found", False)) or claim is None:
        raise HTTPException(status_code=404, detail={"code": "institutional_claim_version_not_found"})

    identity = getattr(getattr(claim, "specification", None), "identity", None)
    try:
        exact_identity = (
            int(getattr(identity, "workspace_id", 0) or 0) == int(workspace_id)
            and int(getattr(identity, "claim_id", 0) or 0) == int(claim_id)
            and int(getattr(identity, "version_number", 0) or 0) == int(version_number)
        )
    except (TypeError, ValueError):
        exact_identity = False
    if not exact_identity:
        raise HTTPException(status_code=404, detail={"code": "institutional_claim_version_not_found"})

    matched, _ = claim_matches_institutional_connections(
        claim,
        connection_ids=connection_ids,
    )
    if not matched:
        # Avoid confirming the existence of a claim version outside this subject.
        raise HTTPException(status_code=404, detail={"code": "institutional_claim_version_not_found"})
    return claim


@router.get("/claims/{claim_id}/versions/{version_number}/trust-intelligence-analytics")
@with_workspace_rls_context
def get_institutional_subject_claim_version_ti(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    access: Any = Depends(require_v2_intelligence_access),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
    _ti_core_access: Any = Depends(_TI_CORE_MAPPED_ACCESS),
) -> Any:
    """Read the bounded canonical TI projection for one subject-linked P12 version."""
    claim = _load_exact_subject_claim_version(
        db=db,
        ucs=ucs,
        workspace_id=workspace_id,
        subject_id=subject_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    claim_type = getattr(getattr(claim.specification, "claim_type", None), "value", getattr(claim.specification, "claim_type", None))
    if str(claim_type or "").strip().upper() != ClaimType.TRUST_INTELLIGENCE.value:
        raise HTTPException(
            status_code=404,
            detail={"code": "institutional_trust_intelligence_version_not_found"},
        )

    # Trust Intelligence owns the P12 state and bounded analytical read model.
    # PTL contributes only the verified subject boundary; it does not calculate
    # or duplicate TI state, scores, trends or analytics.
    return _get_institutional_profile_ti_projection(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        access=access,
        db=db,
        ucs=ucs,
    )


@router.get("/claims/{claim_id}/versions/{version_number}/events-timeline")
@with_workspace_rls_context
def get_institutional_subject_claim_version_events(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Read exact-version source events from the authoritative Temporal Trust ledger."""
    _load_exact_subject_claim_version(
        db=db,
        ucs=ucs,
        workspace_id=workspace_id,
        subject_id=subject_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if int(limit) < 1 or int(limit) > 100:
        raise HTTPException(status_code=422, detail={"code": "event_timeline_limit_out_of_range"})

    try:
        events = TemporalTrustService(db).list_claim_version_event_timeline(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            limit=limit,
        )
    except TemporalTrustError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "temporal_trust_source_unavailable", "message": "The Temporal Trust event ledger is temporarily unavailable."},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "temporal_trust_source_unavailable", "message": "The Temporal Trust event ledger is temporarily unavailable."},
        ) from exc

    return {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
        "count": len(events),
        "limit": int(limit),
        "may_be_truncated": len(events) >= int(limit),
        "events": list(events),
        "source": "TTL_TEMPORAL_CHANGE_EVENT_LEDGER",
        "owner": "TEMPORAL_TRUST",
        "read_mode": "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY",
        "historical_state_preserved": True,
    }


@router.get("/claims/{claim_id}/versions/{version_number}/evidence-assurance-detail")
@with_workspace_rls_context
def get_institutional_subject_claim_version_evidence_assurance(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_page_access: Any = Depends(_PTL_CLAIMS_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Read CEI, TVS and assurance for one exact IEC-linked claim version."""
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    specification = claim.specification
    identity = specification.identity
    lifecycle = getattr(getattr(claim, "lifecycle", None), "lifecycle", None)
    visibility = getattr(getattr(claim, "lifecycle", None), "visibility", None)
    lifecycle_value = str(getattr(lifecycle, "value", lifecycle) or "").strip().upper()
    visibility_value = str(getattr(visibility, "value", visibility) or "").strip().upper()
    claim_type = getattr(specification.claim_type, "value", specification.claim_type)
    lineage = getattr(claim, "lineage", None)
    library_claim = {
        "id": int(identity.claim_id), "claim_number": identity.claim_number,
        "name": str(specification.name), "claim_type": str(claim_type),
        "pillar_number": int(specification.pillar_number),
        "version_number": int(identity.version_number),
        "lifecycle": lifecycle_value, "visibility": visibility_value,
        "claim_hash": getattr(lineage, "claim_hash", None),
    }
    claim_projection = {
        "claim_id": int(identity.claim_id), "claim_number": identity.claim_number,
        "name": str(specification.name), "claim_type": str(claim_type),
        "pillar_number": int(specification.pillar_number),
        "version_number": int(identity.version_number),
        "lifecycle": lifecycle_value, "visibility": visibility_value,
    }
    if lifecycle_value == "LOCKED" and visibility_value == "PUBLIC":
        try:
            cei = get_public_claim_cei_detail(
                db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number,
            )
            tvs = get_institutional_claim_tvs_detail(
                db, workspace_id=workspace_id, library_claim=library_claim,
            )
        except PTLClaimSourceUnavailable as exc:
            raise HTTPException(status_code=409, detail={
                "code": "institutional_claim_evidence_assurance_unavailable",
                "message": "The canonical CEI/TVS detail could not be reconciled to this exact claim version.",
            }) from exc
        except SQLAlchemyError as exc:
            raise HTTPException(status_code=503, detail={
                "code": "institutional_claim_evidence_assurance_source_unavailable",
                "message": "The canonical CEI/TVS sources are temporarily unavailable.",
            }) from exc
    else:
        notice = (
            "Detailed CEI and TVS projections are restricted to exact LOCKED/PUBLIC claim versions. "
            "This is not a negative verification or evidence assessment."
        )
        cei = {
            "availability": "NOT_IN_LOCKED_PUBLIC_SCOPE", "authority": "CLAIM_OPERATIONS_CEI",
            "workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number,
            "groups": {}, "notice": notice,
        }
        tvs = {
            "availability": "NOT_IN_LOCKED_PUBLIC_SCOPE", "authority": "TVS",
            "workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number,
            "verification": {"available": False}, "verification_path": None,
            "canonical_snapshot": None, "notice": notice,
        }
    cei_groups = cei.get("groups") if isinstance(cei.get("groups"), Mapping) else {}
    continuous_assurance = cei_groups.get("continuous_assurance")
    if not isinstance(continuous_assurance, Mapping):
        continuous_assurance = None
    return {
        "workspace_id": int(workspace_id), "subject_id": str(subject_id),
        "claim": claim_projection,
        "subject_linkage": {"basis": "EXACT_ACTIVE_IEC_INSTITUTION_SOURCE_CONNECTION", "validated": True},
        "claim_evidence_intelligence": cei, "tvs_verification": tvs,
        "assurance": {
            "availability": "AVAILABLE" if continuous_assurance is not None else "NOT_AVAILABLE",
            "authority": "CLAIM_OPERATIONS_CEI", "continuous_assurance": continuous_assurance,
            "notice": "Assurance is projected from canonical CEI. PTL does not create or close assurance actions.",
        },
        "read_mode": "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/investigations")
@with_workspace_rls_context
def get_institutional_subject_investigations(
    workspace_id: int,
    subject_id: UUID,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
) -> dict[str, Any]:
    """Return only IIS cases whose canonical subject ref is this IEC institution
    and which pass the current actor's case-level READ/purpose policy.
    """
    with timed_stage("ptl.profile.investigations.subject_profile_lookup"):
        _, profile = _active_institution_subject(db, workspace_id=workspace_id, subject_id=subject_id)
    profile_id = str(profile.institutional_profile_id)
    principal_id = str(getattr(authorization, "user_id", "") or "")
    if not principal_id:
        raise HTTPException(status_code=401, detail={"code": "iis_principal_required"})

    try:
        with timed_stage("ptl.profile.investigations.iis_candidate_listing"):
            accessible = InvestigationCenterService(db).list_accessible(
                workspace_id=workspace_id,
                principal_id=principal_id,
                status=None,
                claim_id=None,
                limit=_MAX_IIS_CASES,
                subject_reference={"type": "INSTITUTION", "id": profile_id},
            )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

    with timed_stage("ptl.profile.investigations.case_access_revalidation"):
        cases: list[dict[str, Any]] = []
        for case in accessible:
            subject_reference = case.get("subject_reference_json")
            if not isinstance(subject_reference, Mapping):
                continue
            if str(subject_reference.get("type") or "").upper() != "INSTITUTION":
                continue
            if str(subject_reference.get("id") or "") != profile_id:
                continue
            investigation_id = str(case.get("investigation_id") or "")
            if not investigation_id:
                continue
            try:
                require_case_access(
                    db,
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    principal_id=principal_id,
                    action="READ",
                    purpose=access_purpose,
                )
            except (CaseAccessDenied, KeyError):
                # A case revoked/deleted between candidate listing and per-case
                # revalidation is omitted, never exposed from a stale candidate.
                continue
            except EntitlementError as exc:
                raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

            # No case payload, findings, evidence, conflict declarations, actor IDs,
            # access boundary or internal metadata is serialized here.
            cases.append({
                "investigation_id": investigation_id,
                "title": str(case.get("title") or "Institutional investigation"),
                "case_type": str(case.get("case_type") or ""),
                "status": str(case.get("status") or ""),
                "case_classification": str(case.get("case_classification") or ""),
                "detected_at": _iso(case.get("detected_at")),
                "created_at": _iso(case.get("created_at")),
                "updated_at": _iso(case.get("updated_at")),
            })

    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "institutional_profile_id": profile_id,
        "availability": "AVAILABLE" if cases else "NO_AUTHORIZED_MATCHING_CASES",
        "accessible_case_count": len(cases),
        "cases": cases,
        "candidate_limit": _MAX_IIS_CASES,
        "may_have_more": len(accessible) == _MAX_IIS_CASES,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
