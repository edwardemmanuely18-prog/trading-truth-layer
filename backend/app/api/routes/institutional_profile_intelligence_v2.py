from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import and_, cast, func, or_
from sqlalchemy.dialects.postgresql import JSONPATH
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
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent
from app.services.market_environment.models.claim_context import MarketEnvironmentClaimContextSnapshot
from app.services.market_environment.api.dependencies import require_market_environment_page_access
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.claim_operations_v2.models import ClaimType
from app.services.temporal_trust_v2 import TemporalTrustError, TemporalTrustService
from app.services.investigation_center_v2.policies.access_policy import (
    CaseAccessDenied,
    require_case_access,
)
from app.services.investigation_center_v2.service import InvestigationCenterService
from app.services.investigation_center_v2.services.temporal_reconstruction import TemporalReconstructionService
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
from app.api.routes.investigation_center_v2 import _IIS_READ, _IIS_TEMPORAL_READ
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
_PTL_MARKET_CONTEXT_ACCESS = require_market_environment_page_access(
    "claim_context",
    operation_entitlements=("feature.market_environment.claim_context.read",),
    requires_market_data=True,
    requires_advanced_mode=False,
)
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



_PROFILE_BLOCKED_KEYS = frozenset({
    "password", "passcode", "secret", "token", "authorization", "credential",
    "api_key", "access_key", "private_key", "session", "email", "phone",
    "mobile", "contact", "address", "ssn", "passport", "national_id",
    "tax_id", "bank_account", "account_number", "routing_number", "iban",
    "bic", "swift_code", "date_of_birth", "birth_date", "first_name",
    "last_name", "full_name", "person_name", "owner_name", "actor_id",
    "actor_user_id", "principal_id", "initiated_by_user_id", "assigned_by_user_id",
    "account_id", "account_name", "broker_account_id", "broker_account_name", "provider_account_id",
    "customer_id", "client_id", "user_id", "member_id",
    "canonical_payload", "provenance_payload", "raw_payload",
    "payload_transport",
})



_MARKET_OBSERVATION_REFERENCE_FIELDS = (
    "observation_id", "series_id", "dimension_code", "dimension_name",
    "series_code", "series_name", "source_series_key", "provider_code",
    "provider_name", "producer_authority", "dataset_code", "dataset_name",
    "frequency", "seasonal_adjustment", "period", "period_end", "observed_at",
    "value", "unit", "vintage_date", "released_at",
    "temporal_availability_basis", "evidence_timestamp_source",
    "revision_number", "release_id", "release_name",
    "release_published_at", "release_vintage_date",
)
_MARKET_STATE_REFERENCE_FIELDS = (
    "id", "snapshot_id", "scope_code", "dimension_code", "dimension_name",
    "as_of_date", "generated_at", "state_label", "directional_state",
    "confidence_band", "series_observed", "series_expected",
    "freshness_status", "coherence_status", "methodology_version",
    "scope_mapping",
)


def _profile_market_reference(value: Any, fields: tuple[str, ...]) -> dict[str, Any] | None:
    """Expose only the safe, self-describing fields from one exact ME snapshot reference."""
    if not isinstance(value, Mapping):
        return None
    projected: dict[str, Any] = {}
    for key in fields:
        item = value.get(key)
        if item is None:
            continue
        if isinstance(item, bool | int | float):
            projected[key] = item
        elif isinstance(item, str):
            rendered = item.strip()
            if rendered:
                projected[key] = rendered[:400]
        elif key == "scope_mapping" and isinstance(item, Mapping):
            projected[key] = _profile_safe_value(item, depth=1, max_list_items=12)
    return projected or None


def _profile_safe_value(value: Any, *, depth: int = 0, max_list_items: int = 40) -> Any:
    """Bound JSON-safe domain output for the internal, read-only PTL profile."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        rendered = value.strip()
        return rendered[:700] if rendered else None
    if depth >= 4:
        return None
    if isinstance(value, Mapping):
        output: dict[str, Any] = {}
        for raw_key, raw_value in list(value.items())[:80]:
            key = str(raw_key).strip()
            normalized = key.lower().replace("-", "_")
            if not key or normalized in _PROFILE_BLOCKED_KEYS:
                continue
            safe = _profile_safe_value(raw_value, depth=depth + 1, max_list_items=max_list_items)
            if safe is not None:
                output[key] = safe
        return output
    if isinstance(value, (list, tuple)):
        return [
            safe for raw in list(value)[:max(0, min(int(max_list_items), 200))]
            if (safe := _profile_safe_value(raw, depth=depth + 1, max_list_items=max_list_items)) is not None
        ]
    if hasattr(value, "value"):
        return _profile_safe_value(value.value, depth=depth + 1, max_list_items=max_list_items)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return None
    return None


def _profile_current_snapshot_row(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
):
    """Select only bounded source-owned projections, never the complete UCS bundle."""
    bundle = UCSClaimSnapshotCurrent.bundle_json
    analytics = bundle["analytics"]
    performance = bundle["performance"]
    observed_scope = bundle["observed_scope"]
    evidence = bundle["evidence"]
    relationships = bundle["relationships"]

    analytics_fields = (
        "domain_outputs",
        "domain_output_states",
        "domain_output_metadata",
        "metric_contexts",
        "population_context",
        "metrics",
        "equity_curve",
        "timeline",
        "trade_distribution",
        "pnl",
        "exposure",
        "domain_output_count",
        "domain_computed_count",
        "domain_unavailable_count",
        "domain_insufficient_count",
        "domain_not_applicable_count",
        "domain_unknown_count",
        "analytical_coverage_ratio",
        "claim_profile_version",
        "analytics_version",
        "analytics_families",
        "domains_executed",
        "interpretation",
        "applicable_output_count",
        "applicable_output_coverage_ratio",
        "warnings",
        "limitations",
        "generated_at",
    )
    performance_fields = (
        "available",
        "version",
        "trade_count",
        "net_profit",
        "gross_profit",
        "gross_loss",
        "profit_factor",
        "expectancy",
        "average_win",
        "average_loss",
        "payoff_ratio",
        "winning_trades",
        "losing_trades",
        "win_rate",
        "loss_rate",
        "max_drawdown",
        "recovery_factor",
        "volatility",
        "sharpe",
        "sortino",
        "performance_band",
        "workspace_scope",
        "generated_at",
        "derived_outputs",
        "derived_output_states",
        "derived_output_metadata",
    )
    observed_fields = (
        "registry_evidence_ids",
        "registry_snapshot_id",
        "evidence_count",
        "source_count",
        "evidence_types",
        "resolution_status",
        "generated_at",
    )
    evidence_fields = (
        "source_count",
        "evidence_count",
        "evidence_type_count",
        "evidence_type_counts",
        "eligible_evidence_type_counts",
        "coverage_ratio",
        "object_coverage_ratio",
        "eligible_object_coverage_ratio",
        "evidence_class_coverage_ratio",
        "observed_required_evidence_class_count",
        "required_evidence_class_count",
        "eligible_required_evidence_class_count",
        "eligible_evidence_class_coverage_ratio",
        "required_evidence_coverage_ratio",
        "source_count_state",
        "independent_source_count",
        "coverage_basis",
        "mapped_count",
        "eligible_count",
        "excluded_count",
        "mapped_excluded_count",
        "unmapped_count",
        "non_eligible_or_unmapped_count",
        "required_requirement_count",
        "mapped_required_requirement_count",
        "requirement_mapping_coverage_ratio",
        "matched_required_requirement_count",
        "missing_required_requirement_count",
        "requirement_status",
        "evidence_quality",
        "primary_tier",
        "freshness_status",
        "reconciliation_status",
        "missing_required",
        "conflicts",
        "capabilities",
        "registry_snapshot_id",
        "registry_generated_at",
        "generated_at",
    )
    relationship_fields = (
        "supports",
        "consumed_by",
        "depends_on",
        "related_claims",
        "relationship_edges",
        "relationship_summary",
        "materialization_status",
        "intelligence_version",
        "generated_at",
    )
    columns = [
        UCSClaimSnapshotCurrent.snapshot_revision_id,
        UCSClaimSnapshotCurrent.composite_snapshot_id,
        UCSClaimSnapshotCurrent.source_claim_hash,
        UCSClaimSnapshotCurrent.provenance_status,
        UCSClaimSnapshotCurrent.generated_at,
    ]
    columns.extend(
        (
            func.jsonb_path_query_array(analytics[key], cast("$[0 to 14]", JSONPATH)).label(f"analytics__{key}")
            if key == "metrics"
            else func.jsonb_path_query_array(analytics[key], cast("$[0 to 39]", JSONPATH)).label(f"analytics__{key}")
            if key in {"equity_curve", "timeline"}
            else analytics[key].label(f"analytics__{key}")
        )
        for key in analytics_fields
    )
    columns.extend(performance[key].label(f"performance__{key}") for key in performance_fields)
    columns.extend(observed_scope[key].label(f"observed__{key}") for key in observed_fields)
    columns.extend(evidence[key].label(f"evidence__{key}") for key in evidence_fields)
    columns.extend(relationships[key].label(f"relationships__{key}") for key in relationship_fields)

    row = (
        db.query(*columns)
        .filter(
            UCSClaimSnapshotCurrent.workspace_id == int(workspace_id),
            UCSClaimSnapshotCurrent.claim_id == int(claim_id),
            UCSClaimSnapshotCurrent.version_number == int(version_number),
        )
        .limit(1)
        .first()
    )
    if row is None:
        return None

    values = row._mapping if hasattr(row, "_mapping") else {}
    offset = 5

    def collect(fields: tuple[str, ...], prefix: str) -> dict[str, Any]:
        nonlocal offset
        result: dict[str, Any] = {}
        for field in fields:
            result[field] = values.get(f"{prefix}__{field}") if values else row[offset]
            offset += 1
        return {key: value for key, value in result.items() if value is not None}

    analytics_projection = collect(analytics_fields, "analytics")
    performance_projection = collect(performance_fields, "performance")
    observed_projection = collect(observed_fields, "observed")
    evidence_projection = collect(evidence_fields, "evidence")
    relationship_projection = collect(relationship_fields, "relationships")
    return (
        row[0],
        row[1],
        row[2],
        row[3],
        row[4],
        analytics_projection,
        performance_projection,
        observed_projection,
        evidence_projection,
        relationship_projection,
    )


@router.get("/claims/{claim_id}/versions/{version_number}/analytics")
@with_workspace_rls_context
def get_institutional_subject_claim_version_analytics(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Return exact-version, source-owned DAS/TPS analytics without hydrating the full UCS bundle."""
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    specification = claim.specification
    claim_type = str(getattr(specification.claim_type, "value", specification.claim_type) or "").upper()
    pillar_number = int(specification.pillar_number)
    expected_owners = (
        ("TPS", "DAS") if claim_type in {"FINANCIAL", "TRADING", "RISK"} else ("DAS",)
    )
    row = _profile_current_snapshot_row(
        db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
    )
    base = {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim": {
            "claim_id": claim_id,
            "claim_number": specification.identity.claim_number,
            "claim_type": claim_type,
            "pillar_number": pillar_number,
            "version_number": version_number,
            "name": str(specification.name),
        },
        "authority": {"expected_owners": list(expected_owners), "read_mode": "EXACT_VERSION_CURRENT_SNAPSHOT"},
    }
    if row is None:
        return {
            **base,
            "availability": "NO_CURRENT_HASH_MATCH",
            "analytics": None,
            "performance": None,
            "provenance": None,
            "notice": "No current source-hash-matched canonical snapshot is available for this exact claim version. No analytics are inferred.",
        }

    lineage = getattr(claim, "lineage", None)
    canonical_hash = str(getattr(lineage, "claim_hash", "") or "").strip().lower()
    source_hash = str(row[2] or "").strip().lower()
    provenance_status = str(row[3] or "").strip().upper()
    if (
        provenance_status != "CURRENT_HASH_MATCH"
        or not source_hash
        or not canonical_hash
        or source_hash != canonical_hash
    ):
        return {
            **base,
            "availability": "NO_CURRENT_HASH_MATCH",
            "analytics": None,
            "performance": None,
            "provenance": {
                "snapshot_revision_id": str(row[0]) if row[0] else None,
                "composite_snapshot_id": str(row[1]) if row[1] else None,
                "provenance_status": provenance_status or "UNKNOWN",
                "generated_at": _iso(row[4]),
            },
            "notice": "The selected snapshot does not reconcile to the current canonical claim hash. Stale analytical values are withheld.",
        }

    analytics_raw = row[5] if isinstance(row[5], Mapping) else {}
    performance_raw = row[6] if isinstance(row[6], Mapping) else {}
    metrics = analytics_raw.get("metrics") if isinstance(analytics_raw.get("metrics"), (list, tuple)) else ()
    domain_outputs = analytics_raw.get("domain_outputs") if isinstance(analytics_raw.get("domain_outputs"), Mapping) else {}
    domain_states = analytics_raw.get("domain_output_states") if isinstance(analytics_raw.get("domain_output_states"), Mapping) else {}
    domain_metadata = analytics_raw.get("domain_output_metadata") if isinstance(analytics_raw.get("domain_output_metadata"), Mapping) else {}
    das_available = bool(domain_outputs) or bool(domain_states)
    tps_expected = "TPS" in expected_owners
    tps_scalar_fields = (
        "trade_count", "net_profit", "gross_profit", "gross_loss",
        "profit_factor", "expectancy", "average_win", "average_loss",
        "payoff_ratio", "winning_trades", "losing_trades", "win_rate",
        "loss_rate", "max_drawdown", "recovery_factor", "volatility",
        "sharpe", "sortino", "performance_band",
    )
    tps_has_scalar_output = any(
        performance_raw.get(key) is not None for key in tps_scalar_fields
    )
    tps_available = tps_expected and bool(
        performance_raw.get("available")
        or tps_has_scalar_output
        or performance_raw.get("derived_outputs")
        or performance_raw.get("derived_output_states")
        or analytics_raw.get("metrics")
        or analytics_raw.get("performance")
        or analytics_raw.get("equity_curve")
        or analytics_raw.get("pnl")
    )
    das_projection = {
        "availability": "AVAILABLE" if das_available else "NOT_REPORTED",
        "owner": "DAS",
        "output_count": int(analytics_raw.get("domain_output_count") or len(domain_outputs)),
        "computed_count": int(analytics_raw.get("domain_computed_count") or 0),
        "unavailable_count": int(analytics_raw.get("domain_unavailable_count") or 0),
        "insufficient_count": int(analytics_raw.get("domain_insufficient_count") or 0),
        "not_applicable_count": int(analytics_raw.get("domain_not_applicable_count") or 0),
        "unknown_count": int(analytics_raw.get("domain_unknown_count") or 0),
        "coverage_ratio": analytics_raw.get("analytical_coverage_ratio"),
        "outputs": _profile_safe_value(domain_outputs) or {},
        "output_states": _profile_safe_value(domain_states) or {},
        "output_metadata": _profile_safe_value(domain_metadata) or {},
        "metric_contexts": _profile_safe_value(analytics_raw.get("metric_contexts")) or {},
        "population_context": _profile_safe_value(analytics_raw.get("population_context")) or {},
    }
    tps_projection = {
        "availability": "AVAILABLE" if tps_available else ("NOT_APPLICABLE" if "TPS" not in expected_owners else "NOT_REPORTED"),
        "owner": "TPS",
        "performance": _profile_safe_value(performance_raw) or {},
        "metrics": _profile_safe_value(metrics) or [],
        "equity_curve": _profile_safe_value(analytics_raw.get("equity_curve")),
        "timeline": _profile_safe_value(analytics_raw.get("timeline")) or [],
        "trade_distribution": _profile_safe_value(analytics_raw.get("trade_distribution")),
        "pnl": _profile_safe_value(analytics_raw.get("pnl")),
        "exposure": _profile_safe_value(analytics_raw.get("exposure")),
    }
    analytics_projection = {
        "availability": "AVAILABLE" if das_available or tps_available else "NOT_REPORTED",
        "claim_type": claim_type,
        "claim_profile_version": analytics_raw.get("claim_profile_version"),
        "analytics_version": analytics_raw.get("analytics_version"),
        "analytics_families": _profile_safe_value(analytics_raw.get("analytics_families")) or [],
        "domains_executed": _profile_safe_value(analytics_raw.get("domains_executed")) or [],
        "interpretation": _profile_safe_value(analytics_raw.get("interpretation")),
        "applicable_output_count": analytics_raw.get("applicable_output_count"),
        "applicable_output_coverage_ratio": analytics_raw.get("applicable_output_coverage_ratio"),
        "das": das_projection,
        "tps": tps_projection,
        "warnings": _profile_safe_value(analytics_raw.get("warnings")) or [],
        "limitations": _profile_safe_value(analytics_raw.get("limitations")) or [],
        "generated_at": _iso(analytics_raw.get("generated_at") or row[4]),
        "boundary": "Values are read from the exact current Claim Operations snapshot. PTL does not calculate DAS/TPS analytics or promote source-reported metrics to verified facts.",
    }
    return {
        **base,
        "availability": analytics_projection["availability"],
        "analytics": analytics_projection,
        "performance": None,
        "provenance": {
            "snapshot_revision_id": str(row[0]) if row[0] else None,
            "composite_snapshot_id": str(row[1]) if row[1] else None,
            "source_claim_hash": source_hash,
            "provenance_status": provenance_status,
            "generated_at": _iso(row[4]),
        },
        "notice": "Analytics are owner-attributed and exact-version scoped. Missing outputs remain NOT_REPORTED; they are not treated as zero or calculated by PTL.",
    }


@router.get("/claims/{claim_id}/versions/{version_number}/evidence-market-dependencies")
@with_workspace_rls_context
def get_institutional_subject_claim_version_evidence_market_dependencies(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
    _evidence_domain_access: Any = Depends(_EVIDENCE_READ),
    _registry_core_access: Any = Depends(require_registry_core_access),
) -> dict[str, Any]:
    """Return exact-version Registry references, Market Environment context and canonical dependencies."""
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    row = _profile_current_snapshot_row(
        db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
    )
    identity = {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim_id": claim_id,
        "version_number": version_number,
        "claim_type": str(getattr(claim.specification.claim_type, "value", claim.specification.claim_type)),
        "pillar_number": int(claim.specification.pillar_number),
    }
    lineage = getattr(claim, "lineage", None)
    canonical_hash = str(getattr(lineage, "claim_hash", "") or "").strip().lower()
    source_hash = str(row[2] or "").strip().lower() if row is not None else ""
    if (
        row is None
        or str(row[3] or "").upper() != "CURRENT_HASH_MATCH"
        or not source_hash
        or not canonical_hash
        or source_hash != canonical_hash
    ):
        return {
            **identity,
            "availability": "NO_CURRENT_HASH_MATCH",
            "evidence": {"availability": "NOT_AVAILABLE", "references": [], "reference_count": None},
            "market_context": {"availability": "NOT_MATERIALIZED"},
            "dependencies": {"availability": "NOT_AVAILABLE", "items": []},
            "provenance": None,
        }

    observed_scope = row[7] if isinstance(row[7], Mapping) else {}
    evidence_summary = row[8] if isinstance(row[8], Mapping) else {}
    relationships = row[9] if isinstance(row[9], Mapping) else {}
    raw_ids = observed_scope.get("registry_evidence_ids")
    registry_ids = tuple(dict.fromkeys(
        str(value).strip() for value in raw_ids
        if isinstance(value, (str, int)) and str(value).strip()
    )) if isinstance(raw_ids, (list, tuple)) else ()
    reference_limit = 25
    evidence_rows = []
    if registry_ids:
        evidence_rows = (
            db.query(
                EvidenceRegistryModel.canonical_evidence_id,
                EvidenceRegistryModel.evidence_type,
                EvidenceRegistryModel.evidence_version,
                EvidenceRegistryModel.evidence_hash,
                EvidenceRegistryModel.lifecycle,
                EvidenceRegistryModel.registered_at,
            )
            .filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.canonical_evidence_id.in_(registry_ids[:500]),
            )
            .order_by(EvidenceRegistryModel.registered_at.desc(), EvidenceRegistryModel.canonical_evidence_id.desc())
            .limit(reference_limit)
            .all()
        )
    evidence = []
    for item in evidence_rows:
        evidence.append({
            "canonical_evidence_id": str(item.canonical_evidence_id),
            "evidence_type": str(getattr(item.evidence_type, "value", item.evidence_type)),
            "evidence_version": int(item.evidence_version),
            "evidence_hash": str(item.evidence_hash),
            "lifecycle": str(getattr(item.lifecycle, "value", item.lifecycle)),
            "registered_at": _iso(item.registered_at),
        })

    market_context = {
        "availability": "READ_FROM_SEPARATELY_AUTHORIZED_MARKET_ENVIRONMENT_ENDPOINT",
        "owner": "MARKET_ENVIRONMENT",
        "notice": "Market Environment is loaded separately under its own domain, page, operation and market-data access controls.",
    }

    dependency_fields = (
        "supports", "consumed_by", "depends_on", "related_claims",
        "relationship_edges", "relationship_summary", "materialization_status",
        "intelligence_version", "generated_at",
    )
    raw_relationship_edges = relationships.get("relationship_edges")
    relationship_edges_total = (
        len(raw_relationship_edges) if isinstance(raw_relationship_edges, (list, tuple)) else 0
    )
    projected_relationship_edges = _profile_safe_value(raw_relationship_edges, max_list_items=160) or []
    dependencies = {
        "availability": "AVAILABLE" if any(relationships.get(key) for key in dependency_fields) else "NOT_REPORTED",
        "owner": "CLAIM_OPERATIONS",
        "supports": _profile_safe_value(relationships.get("supports")) or [],
        "consumed_by": _profile_safe_value(relationships.get("consumed_by")) or [],
        "depends_on": _profile_safe_value(relationships.get("depends_on")) or [],
        "related_claims": _profile_safe_value(relationships.get("related_claims")) or [],
        "relationship_edges": projected_relationship_edges,
        "relationship_edges_total": relationship_edges_total,
        "relationship_edges_truncated": relationship_edges_total > len(projected_relationship_edges),
        "relationship_summary": _profile_safe_value(relationships.get("relationship_summary")),
        "materialization_status": _profile_safe_value(relationships.get("materialization_status")),
        "intelligence_version": _profile_safe_value(relationships.get("intelligence_version")),
        "generated_at": _iso(relationships.get("generated_at")),
    }
    return {
        **identity,
        "availability": "AVAILABLE",
        "evidence": {
            "availability": "AVAILABLE" if evidence_rows else ("NO_MATCHING_REFERENCES" if registry_ids else "NOT_REPORTED"),
            "observed_registry_object_count": int(evidence_summary.get("evidence_count") or observed_scope.get("evidence_count") or len(registry_ids)),
            "canonical_reference_id_count": len(registry_ids),
            "source_count": evidence_summary.get("source_count", observed_scope.get("source_count")),
            "mapped_object_count": evidence_summary.get("mapped_count"),
            "eligible_object_count": evidence_summary.get("eligible_count"),
            "excluded_object_count": evidence_summary.get("excluded_count"),
            "mapped_excluded_object_count": evidence_summary.get("mapped_excluded_count"),
            "unmapped_count": evidence_summary.get("unmapped_count"),
            "non_eligible_or_unmapped_count": evidence_summary.get("non_eligible_or_unmapped_count"),
            "independent_source_count": evidence_summary.get("independent_source_count"),
            "evidence_type_counts": _profile_safe_value(evidence_summary.get("evidence_type_counts")) or {},
            "eligible_evidence_type_counts": _profile_safe_value(evidence_summary.get("eligible_evidence_type_counts")) or {},
            "object_coverage_ratio": evidence_summary.get("object_coverage_ratio"),
            "eligible_object_coverage_ratio": evidence_summary.get("eligible_object_coverage_ratio"),
            "evidence_class_coverage_ratio": evidence_summary.get("evidence_class_coverage_ratio"),
            "required_evidence_class_count": evidence_summary.get("required_evidence_class_count"),
            "observed_required_evidence_class_count": evidence_summary.get("observed_required_evidence_class_count"),
            "eligible_required_evidence_class_count": evidence_summary.get("eligible_required_evidence_class_count"),
            "eligible_evidence_class_coverage_ratio": evidence_summary.get("eligible_evidence_class_coverage_ratio"),
            "required_requirement_count": evidence_summary.get("required_requirement_count"),
            "mapped_required_requirement_count": evidence_summary.get("mapped_required_requirement_count"),
            "matched_required_requirement_count": evidence_summary.get("matched_required_requirement_count"),
            "missing_required_requirement_count": evidence_summary.get("missing_required_requirement_count"),
            "requirement_mapping_coverage_ratio": evidence_summary.get("requirement_mapping_coverage_ratio"),
            "requirement_status": _profile_safe_value(evidence_summary.get("requirement_status")) or {},
            "missing_required": _profile_safe_value(evidence_summary.get("missing_required")) or [],
            "conflicts": _profile_safe_value(evidence_summary.get("conflicts")) or [],
            "capabilities": _profile_safe_value(evidence_summary.get("capabilities")) or [],
            "evidence_quality": evidence_summary.get("evidence_quality"),
            "primary_tier": evidence_summary.get("primary_tier"),
            "freshness_status": evidence_summary.get("freshness_status"),
            "reconciliation_status": evidence_summary.get("reconciliation_status"),
            "coverage_basis": evidence_summary.get("coverage_basis"),
            "source_count_state": evidence_summary.get("source_count_state"),
            "registry_generated_at": _iso(evidence_summary.get("registry_generated_at")),
            "registry_snapshot_id": evidence_summary.get("registry_snapshot_id") or observed_scope.get("registry_snapshot_id"),
            "owner": "EVIDENCE_REGISTRY",
            "reference_count": int(evidence_summary.get("evidence_count") or len(registry_ids)),
            "eligible_reference_count": evidence_summary.get("eligible_count"),
            "excluded_reference_count": evidence_summary.get("excluded_count"),
            "required_coverage_ratio": evidence_summary.get("required_evidence_coverage_ratio"),
            "registry_snapshot_id": evidence_summary.get("registry_snapshot_id") or observed_scope.get("registry_snapshot_id"),
            "references": evidence,
            "references_returned": len(evidence),
            "sample_limit": reference_limit,
            "references_truncated": len(registry_ids) > len(evidence),
            "notice": "Registry references originate from the exact current canonical claim snapshot. They are identifiers and lifecycle metadata, not a browser-side evidence sufficiency assessment.",
        },
        "market_context": market_context,
        "dependencies": dependencies,
        "provenance": {
            "snapshot_revision_id": str(row[0]) if row[0] else None,
            "composite_snapshot_id": str(row[1]) if row[1] else None,
            "provenance_status": str(row[3]),
            "generated_at": _iso(row[4]),
        },
        "read_mode": "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY",
    }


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




@router.get("/claims/{claim_id}/versions/{version_number}/market-context")
@with_workspace_rls_context
def get_institutional_subject_claim_version_market_context(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
    _market_context_access: Any = Depends(_PTL_MARKET_CONTEXT_ACCESS),
) -> dict[str, Any]:
    """Read exact-version Market Environment context under its own canonical data-access boundary."""
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    market = (
        db.query(
            MarketEnvironmentClaimContextSnapshot.id,
            MarketEnvironmentClaimContextSnapshot.snapshot_version,
            MarketEnvironmentClaimContextSnapshot.snapshot_hash,
            MarketEnvironmentClaimContextSnapshot.context_status,
            MarketEnvironmentClaimContextSnapshot.market_scope_code,
            MarketEnvironmentClaimContextSnapshot.scope_period_start,
            MarketEnvironmentClaimContextSnapshot.scope_period_end,
            MarketEnvironmentClaimContextSnapshot.dimension_codes,
            func.jsonb_array_length(MarketEnvironmentClaimContextSnapshot.observation_references).label("observation_reference_count"),
            func.jsonb_array_length(MarketEnvironmentClaimContextSnapshot.environment_state_references).label("environment_state_reference_count"),
            MarketEnvironmentClaimContextSnapshot.created_at,
            MarketEnvironmentClaimContextSnapshot.relevance_basis,
            MarketEnvironmentClaimContextSnapshot.observation_references,
            MarketEnvironmentClaimContextSnapshot.environment_state_references,
        )
        .filter(
            MarketEnvironmentClaimContextSnapshot.workspace_id == workspace_id,
            MarketEnvironmentClaimContextSnapshot.claim_id == claim_id,
            MarketEnvironmentClaimContextSnapshot.version_number == version_number,
        )
        .order_by(MarketEnvironmentClaimContextSnapshot.snapshot_version.desc())
        .limit(1)
        .first()
    )
    identity = {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim_id": claim_id,
        "version_number": version_number,
        "claim_type": str(getattr(claim.specification.claim_type, "value", claim.specification.claim_type)),
        "pillar_number": int(claim.specification.pillar_number),
    }
    if market is None:
        return {
            **identity,
            "availability": "NOT_MATERIALIZED",
            "owner": "MARKET_ENVIRONMENT",
            "market_context": None,
            "notice": "No Market Environment claim-context snapshot was returned for this exact claim version.",
        }
    return {
        **identity,
        "availability": "AVAILABLE" if str(market[3] or "").upper() in {"AVAILABLE", "PARTIAL", "CONTEXTUAL"} else str(market[3] or "UNKNOWN").upper(),
        "owner": "MARKET_ENVIRONMENT",
        "market_context": {
            "snapshot_id": str(market[0]),
            "snapshot_version": int(market[1]),
            "snapshot_hash": str(market[2]),
            "context_status": str(market[3]),
            "market_scope_code": str(market[4]),
            "period_start": market[5].isoformat() if market[5] else None,
            "period_end": market[6].isoformat() if market[6] else None,
            "dimension_codes": _profile_safe_value(market[7]) or [],
            "observation_reference_count": int(market[8] or 0),
            "environment_state_reference_count": int(market[9] or 0),
            "materialized_at": _iso(market[10]),
            "relevance_basis": _profile_safe_value(market[11]) or {},
            "observation_references": [
                projected for projected in (
                    _profile_market_reference(item, _MARKET_OBSERVATION_REFERENCE_FIELDS)
                    for item in (market[12] if isinstance(market[12], (list, tuple)) else [])
                ) if projected
            ][:100],
            "observation_references_truncated": (
                int(market[8] or 0) > 100
                or len(market[12] if isinstance(market[12], (list, tuple)) else []) > 100
            ),
            "environment_state_references": [
                projected for projected in (
                    _profile_market_reference(item, _MARKET_STATE_REFERENCE_FIELDS)
                    for item in (market[13] if isinstance(market[13], (list, tuple)) else [])
                ) if projected
            ][:50],
            "environment_state_references_truncated": (
                int(market[9] or 0) > 50
                or len(market[13] if isinstance(market[13], (list, tuple)) else []) > 50
            ),
        },
        "notice": "Market Environment context is source-owned and exact-version scoped. PTL does not derive market observations, eligibility or environment state.",
        "read_mode": "EXACT_CLAIM_VERSION_MARKET_ENVIRONMENT_READ_ONLY",
    }


@router.get("/claims/{claim_id}/versions/{version_number}/investigations")
@with_workspace_rls_context
def get_institutional_subject_claim_version_investigations(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_READ),
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Return only case-level-authorized IIS cases explicitly tied to this exact subject/claim version."""
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    profile_id = str(_active_institution_subject(
        db, workspace_id=workspace_id, subject_id=subject_id
    )[1].institutional_profile_id)
    principal_id = str(getattr(authorization, "user_id", "") or "")
    if not principal_id:
        raise HTTPException(status_code=401, detail={"code": "iis_principal_required"})
    try:
        accessible = InvestigationCenterService(db).list_accessible(
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=None,
            claim_id=claim_id,
            limit=_MAX_IIS_CASES,
            subject_reference={"type": "INSTITUTION", "id": profile_id},
            version_number=version_number,
        )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

    # Keep only exact version matches, then revalidate case-level purpose,
    # READ action, clearance, assignment boundary and conflicts immediately
    # before requesting the detail projection.
    output: list[dict[str, Any]] = []
    safe_case_fields = (
        "investigation_id", "title", "case_type", "status",
        "case_classification", "materiality", "detected_at",
        "created_at", "updated_at",
    )
    safe_finding_fields = (
        "finding_id", "finding_type", "title", "summary", "description",
        "status", "materiality", "severity", "detected_at", "created_at",
        "updated_at", "evidence_count", "source_reference_count",
        "recommendation",
    )
    safe_remediation_fields = (
        "remediation_id", "title", "summary", "description", "status",
        "priority", "due_at", "completed_at", "created_at", "updated_at",
    )
    safe_event_fields = (
        "event_id", "event_type", "event_sequence", "event_time",
        "occurred_at", "created_at", "from_state", "to_state",
        "summary", "description", "reason_code", "action",
    )
    for candidate in accessible:
        if int(candidate.get("claim_id") or 0) != claim_id:
            continue
        if int(candidate.get("version_number") or 0) != version_number:
            continue
        subject_reference = candidate.get("subject_reference_json")
        if not isinstance(subject_reference, Mapping):
            continue
        if str(subject_reference.get("type") or "").upper() != "INSTITUTION":
            continue
        if str(subject_reference.get("id") or "") != profile_id:
            continue
        investigation_id = str(candidate.get("investigation_id") or "")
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
            detail = InvestigationCenterService(db).get_case_detail(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
            )
        except (CaseAccessDenied, KeyError):
            continue
        except EntitlementError as exc:
            raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

        raw_case = detail.get("case") if isinstance(detail.get("case"), Mapping) else candidate
        case_projection = {
            key: _iso(raw_case.get(key)) if key.endswith("_at") else raw_case.get(key)
            for key in safe_case_fields if raw_case.get(key) is not None
        }
        def project_rows(raw_rows: Any, allowed: tuple[str, ...], limit: int) -> list[dict[str, Any]]:
            if not isinstance(raw_rows, (list, tuple)):
                return []
            rows: list[dict[str, Any]] = []
            for raw in raw_rows[:limit]:
                if not isinstance(raw, Mapping):
                    continue
                projected: dict[str, Any] = {}
                for key in allowed:
                    value = raw.get(key)
                    if value is None:
                        continue
                    projected[key] = _iso(value) if key.endswith("_at") else _profile_safe_value(value)
                if projected:
                    rows.append(projected)
            return rows

        output.append({
            "case": case_projection,
            "findings": project_rows(detail.get("findings"), safe_finding_fields, 20),
            "remediations": project_rows(detail.get("remediations"), safe_remediation_fields, 20),
            "events": project_rows(detail.get("events"), safe_event_fields, 30),
            "read_mode": "EXACT_SUBJECT_CLAIM_VERSION_CASE_ACCESS_REVALIDATED",
        })

    return {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim_id": claim_id,
        "version_number": version_number,
        "pillar_number": int(claim.specification.pillar_number),
        "availability": "AVAILABLE" if output else "NO_AUTHORIZED_MATCHING_CASES",
        "investigation_count": len(output),
        "investigations": output,
        "candidate_limit": _MAX_IIS_CASES,
        "may_have_more": len(accessible) == _MAX_IIS_CASES,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": "Only exact subject/claim/version cases passing current IIS case-level READ and purpose checks are returned. Empty results do not establish that no other restricted case exists.",
    }



@router.get("/claims/{claim_id}/versions/{version_number}/investigation-timeline")
@with_workspace_rls_context
def get_institutional_subject_claim_version_investigation_timeline(
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    access_purpose: str = Header(..., alias="X-IIS-Access-Purpose", min_length=8, max_length=2_000),
    authorization: Any = Depends(_IIS_TEMPORAL_READ),
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Project exact subject/claim-version IIS windows after READ_TEMPORAL revalidation.

    IIS remains authoritative for pre/during/post boundaries and temporal records.
    PTL never infers episode windows from event timestamps.
    """
    if claim_id < 1 or version_number < 1:
        raise HTTPException(status_code=422, detail={"code": "institutional_claim_version_identity_invalid"})
    claim = _load_exact_subject_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number,
    )
    profile_id = str(_active_institution_subject(
        db, workspace_id=workspace_id, subject_id=subject_id
    )[1].institutional_profile_id)
    principal_id = str(getattr(authorization, "user_id", "") or "")
    if not principal_id:
        raise HTTPException(status_code=401, detail={"code": "iis_principal_required"})

    try:
        candidates = InvestigationCenterService(db).list_accessible(
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=None,
            claim_id=claim_id,
            limit=_MAX_IIS_CASES,
            subject_reference={"type": "INSTITUTION", "id": profile_id},
            version_number=version_number,
        )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc

    safe_window_fields = (
        "window_type", "starts_at", "ends_at", "timezone", "calendar_code",
        "boundary_semantics", "methodology_name", "methodology_version",
        "allow_overlap", "overlap_reason",
    )
    safe_record_fields = (
        "record_type", "title", "description", "source_domain", "source_timezone",
        "event_time_precision", "epistemic_support", "evidence_condition", "processing_lifecycle",
    )
    timestamp_fields = (
        "event_occurred_at", "effective_from", "effective_to",
        "observation_period_start", "observation_period_end", "source_published_at",
        "source_as_of_at", "source_vintage_date", "acquired_at", "registered_at",
        "processed_at", "analyzed_at",
    )
    safe_context_fields = {
        "calendar_code", "event_category", "market_scope_code", "dimension_code",
        "methodology_name", "methodology_version", "engine_version", "time_source",
        "source_timezone", "availability_basis", "revision_number",
    }

    output: list[dict[str, Any]] = []
    for candidate in candidates:
        if int(candidate.get("claim_id") or 0) != claim_id:
            continue
        if int(candidate.get("version_number") or 0) != version_number:
            continue
        subject_reference = candidate.get("subject_reference_json")
        if not isinstance(subject_reference, Mapping):
            continue
        if str(subject_reference.get("type") or "").upper() != "INSTITUTION":
            continue
        if str(subject_reference.get("id") or "") != profile_id:
            continue
        investigation_id = str(candidate.get("investigation_id") or "")
        if not investigation_id:
            continue

        case_projection = {
            "investigation_id": investigation_id,
            "title": _profile_safe_value(candidate.get("title") or "Institutional investigation"),
            "case_type": _profile_safe_value(candidate.get("case_type")),
            "status": _profile_safe_value(candidate.get("status")),
            "case_classification": _profile_safe_value(candidate.get("case_classification")),
            "materiality": _profile_safe_value(candidate.get("materiality")),
            "detected_at": _iso(candidate.get("detected_at")),
        }
        try:
            # The canonical service rechecks case-level READ_TEMPORAL purpose,
            # approved mandate/scope and current case authority before returning data.
            timeline = TemporalReconstructionService(db).get_timeline(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                actor_id=principal_id,
                purpose=access_purpose,
                limit=200,
                offset=0,
            )
        except (CaseAccessDenied, KeyError):
            # A revoked or inaccessible case is omitted rather than returned from a stale candidate.
            continue
        except ValueError:
            output.append({
                "case": case_projection,
                "temporal_availability": "TEMPORAL_AUTHORITY_NOT_ESTABLISHED",
                "episode_windows": [],
                "temporal_records": [],
                "notice": "The current IIS mandate, authority or scope does not establish an authorized temporal reconstruction for this case.",
            })
            continue

        windows: list[dict[str, Any]] = []
        for raw in timeline.get("episode_windows", [])[:200]:
            if not isinstance(raw, Mapping):
                continue
            item: dict[str, Any] = {}
            for key in safe_window_fields:
                value = raw.get(key)
                if value is not None:
                    item[key] = _iso(value) if key in {"starts_at", "ends_at"} else _profile_safe_value(value)
            if item.get("window_type") in {"PRE_EVENT", "DURING_EVENT", "POST_EVENT"}:
                windows.append(item)

        records: list[dict[str, Any]] = []
        for raw in timeline.get("temporal_records", [])[:200]:
            if not isinstance(raw, Mapping):
                continue
            item: dict[str, Any] = {}
            for key in safe_record_fields:
                if raw.get(key) is not None:
                    item[key] = _profile_safe_value(raw.get(key))
            for key in timestamp_fields:
                if raw.get(key) is not None:
                    item[key] = _iso(raw.get(key))
            context = raw.get("safe_context_json")
            if isinstance(context, Mapping):
                item["safe_context"] = {
                    key: _profile_safe_value(value)
                    for key, value in context.items()
                    if key in safe_context_fields and value is not None and isinstance(value, (str, int, float, bool))
                }
            if item:
                records.append(item)

        output.append({
            "case": case_projection,
            "temporal_availability": "AVAILABLE" if (windows or records) else "NO_CANONICAL_TEMPORAL_WINDOWS_OR_RECORDS",
            "episode_windows": windows,
            "temporal_records": records,
            "notice": "Episode windows and event records are source-owned by IIS. Only windows explicitly recorded in the authorized case timeline are returned; PTL does not infer missing phases or causal relationships.",
        })

    return {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim_id": claim_id,
        "version_number": version_number,
        "pillar_number": int(claim.specification.pillar_number),
        "availability": "AVAILABLE" if output else "NO_AUTHORIZED_TEMPORAL_CASES",
        "investigation_count": len(output),
        "investigations": output,
        "candidate_limit": _MAX_IIS_CASES,
        "may_have_more": len(candidates) == _MAX_IIS_CASES,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": "Only cases explicitly linked to this institution and exact claim version, and passing current IIS READ_TEMPORAL purpose/authority checks, are returned. Confidential workpapers and raw canonical references are never projected.",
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
