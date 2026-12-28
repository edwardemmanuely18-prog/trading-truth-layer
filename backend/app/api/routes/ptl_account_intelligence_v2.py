from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, or_, union_all
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_v2_domain_access,
    require_v2_optional_mapped_entitlement,
)
from app.api.evidence_registry_entitlement import require_registry_core_access
from app.api.deps import get_ucs_service
from app.api.route_policy_dependencies import require_route_policy
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.db import get_db
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.public_trust_layer_v2 import PTLSubjectV2
from app.services.authorization_v2.capabilities import CLAIMS_READ
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.services.public_trust_layer_v2.account_intelligence import (
    account_pillar_mappings_for_claim,
    canonical_account_pillars,
    classify_account_claim_scope,
    safe_account_claim_projection,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence",
    tags=["PTL Account Intelligence"],
)

_PTL_SUBJECT_READ = require_route_policy("ptl.subjects.read")
_PTL_PROFILE_PAGE_KEY = "feature.public_trust.page.fund_institution_strategy_profile.access"
_PTL_PROFILE_PAGE = require_v2_optional_mapped_entitlement(
    _PTL_PROFILE_PAGE_KEY,
    *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[_PTL_PROFILE_PAGE_KEY],
)
_CLAIMS_READ = require_v2_capability_and_optional_entitlement(
    CLAIMS_READ,
    "feature.claim_operations.access",
)
_MAX_ACCOUNT_CLAIM_CANDIDATES = 1000
_ACCOUNT_EVIDENCE_DOMAIN_FIELDS = {
    "holder_relationship": (
        "account_holder", "account_holder_entity", "account_holder_name",
        "declared_account_holder", "legal_account_holder", "legal_holder",
        "holder_entity", "holder_relationship", "associated_institution",
        "associated_entity", "account_signatory",
    ),
    "ownership_and_authorised_parties": (
        "account_owner", "legal_owner", "legal_ownership", "beneficial_owner",
        "beneficial_ownership", "ownership", "ownership_structure",
        "controlling_party", "controller", "signatory", "trustee",
        "authorized_party", "authorised_party", "mandate_holder",
        "ownership_percentage", "voting_rights",
    ),
    "account_mandate_and_configuration": (
        "account_mandate", "trading_mandate", "investment_mandate",
        "investment_objective", "permitted_activities", "trading_restrictions",
        "account_permissions", "allowed_instruments", "risk_limits", "leverage_limit",
        "delegation_terms", "account_purpose", "mandate_document_id",
    ),
    "provider_account_configuration": (
        "margin_mode", "leverage", "is_limited_risk", "french_risk",
        "access_rights", "access_rights_code",
    ),
    "account_documentation": (
        "document_id", "document_type", "agreement", "agreement_id", "agreement_type",
        "contract_id", "contract_type", "fee_schedule", "fee_schedule_id",
        "disclosure_document", "account_agreement", "document_reference",
        "canonical_document_id",
    ),
    "access_and_administration": (
        "access_role", "account_role", "administrator", "authorized_user",
        "authorised_user", "role_assignment", "account_access", "access_control",
        "permission_id", "account_permission", "access_history",
        "administration_history", "access_restrictions", "admin_user_id",
        "owner_user_id",
    ),
}
_EVIDENCE_READ = require_v2_domain_access("evidence_registry", "read_only")
_REGISTRY_CORE_ACCESS = require_registry_core_access


def _active_account_subject(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID,
) -> tuple[PTLSubjectV2, WorkspaceAccountModel]:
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
    if str(subject.subject_type).upper() != "ACCOUNT":
        raise HTTPException(status_code=422, detail={"code": "account_intelligence_requires_account_subject"})
    if str(subject.profile_status).upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail={"code": "account_profile_not_active"})
    canonical_id = str(subject.workspace_account_id or "").strip()
    if not canonical_id:
        raise HTTPException(status_code=409, detail={"code": "canonical_account_identity_not_linked"})

    account = (
        db.query(WorkspaceAccountModel)
        .filter(
            WorkspaceAccountModel.workspace_id == workspace_id,
            WorkspaceAccountModel.workspace_account_id == canonical_id,
        )
        .first()
    )
    if account is None:
        raise HTTPException(status_code=409, detail={"code": "canonical_account_identity_unavailable"})
    return subject, account


def _masked_account_reference(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if len(raw) <= 4:
        return "••••"
    return f"••••{raw[-4:]}"





def _account_evidence_scope_filters(
    workspace_id: int,
    account: WorkspaceAccountModel,
) -> list[Any] | None:
    """Build a fail-closed Account evidence scope from canonical identity.

    Provider-native IDs can be reused across environments. A registry row is
    directly attributed only when workspace, provider, platform, native
    Account ID and an explicit environment marker all match. Ambiguous legacy
    rows without an environment marker are deliberately excluded.
    """
    native_account_id = str(account.provider_account_id or "").strip()
    provider_name = str(account.provider_name or account.provider_id or "").strip().lower()
    platform = str(account.platform or "").strip().lower()
    environment = str(account.environment or "").strip().lower()
    if not native_account_id or not provider_name or not platform or environment not in {"live", "demo", "paper"}:
        return None

    metadata = EvidenceRegistryModel.metadata_payload
    canonical = EvidenceRegistryModel.canonical_payload
    raw_environment_markers = (
        metadata["environment"].as_string(),
        metadata["account_environment"].as_string(),
        canonical["provider"]["environment"].as_string(),
        canonical["identity"]["environment"].as_string(),
    )
    environment_markers = tuple(
        func.nullif(func.lower(func.btrim(marker)), "")
        for marker in raw_environment_markers
    )

    filters: list[Any] = [
        EvidenceRegistryModel.workspace_id == int(workspace_id),
        func.upper(func.btrim(EvidenceRegistryModel.lifecycle)) == "REGISTERED",
        func.lower(func.btrim(EvidenceRegistryModel.provider_name)) == provider_name,
        func.lower(func.btrim(EvidenceRegistryModel.provider_platform)) == platform,
        EvidenceRegistryModel.broker_account_id == native_account_id,
        func.lower(func.btrim(EvidenceRegistryModel.account_state)) == environment,
        or_(*(marker == environment for marker in environment_markers)),
        *(
            or_(marker.is_(None), marker == environment)
            for marker in environment_markers
        ),
    ]

    # Do not let an Account-scoped record inherit IEC/institutional provenance.
    for key in (
        "institutional_profile_id",
        "institutional_source_connection_id",
        "source_node_id",
        "psc_id",
    ):
        marker = func.nullif(func.btrim(metadata[key].as_string()), "")
        filters.append(marker.is_(None))

    # When the canonical provider payload also carries an Account reference,
    # it must agree with the persisted provider column.
    canonical_account_id = func.nullif(
        func.btrim(canonical["provider"]["broker_account_id"].as_string()),
        "",
    )
    filters.append(
        or_(canonical_account_id.is_(None), canonical_account_id == native_account_id)
    )
    return filters


def _account_evidence_value_projection(
    db: Session,
    *,
    filters: list[Any],
    candidates: tuple[Any, ...],
    normalization: str,
    evidence_types: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Return one value only when every matched record agrees."""
    normalized = tuple(
        func.nullif(
            func.btrim(func.upper(candidate) if normalization == "UPPER" else func.lower(candidate)),
            "",
        )
        for candidate in candidates
    )
    # Keep every explicit source field as a separate value candidate. COALESCE
    # would hide disagreements between metadata and canonical provider payloads.
    evidence_type_filters = (
        (func.upper(func.btrim(EvidenceRegistryModel.evidence_type)).in_(evidence_types),)
        if evidence_types
        else ()
    )
    candidate_queries = [
        db.query(
            EvidenceRegistryModel.canonical_evidence_id.label("canonical_evidence_id"),
            candidate.label("candidate_value"),
        ).filter(*filters, *evidence_type_filters, candidate.isnot(None))
        for candidate in normalized
    ]
    candidate_values = union_all(*candidate_queries).subquery()
    row = (
        db.query(
            func.count(func.distinct(candidate_values.c.candidate_value)).label("distinct_value_count"),
            func.min(candidate_values.c.candidate_value).label("single_value"),
            func.count(func.distinct(candidate_values.c.canonical_evidence_id)).label("record_count"),
        )
        .select_from(candidate_values)
        .one()
    )
    distinct_count = int(row.distinct_value_count or 0)
    record_count = int(row.record_count or 0)
    if distinct_count == 0:
        return {
            "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
            "value": None,
            "record_count": 0,
            "distinct_value_count": 0,
        }
    if distinct_count != 1:
        return {
            "availability": "CONFLICTING_VALUES",
            "value": None,
            "record_count": record_count,
            "distinct_value_count": distinct_count,
        }
    return {
        "availability": "AVAILABLE",
        "value": str(row.single_value),
        "record_count": record_count,
        "distinct_value_count": 1,
    }


def _account_evidence_field_present(columns: tuple[Any, ...], field_names: tuple[str, ...]) -> Any:
    """Return a SQL predicate for explicit non-empty structured fields only."""
    return or_(
        *(
            func.nullif(func.btrim(column[field_name].as_string()), "").isnot(None)
            for column in columns
            for field_name in field_names
        )
    )


@router.get("/evidence")
@with_workspace_rls_context
def get_account_subject_evidence(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _evidence_access: Any = Depends(_EVIDENCE_READ),
    _registry_core_access: Any = Depends(_REGISTRY_CORE_ACCESS),
) -> dict[str, Any]:
    """Return a safe Account-scoped Evidence Registry coverage projection.

    This is an identity/provenance summary only. Raw canonical/provenance
    payloads, native Account IDs, provider credentials and financial values are
    never returned. Institutional/IEC evidence and legacy rows without an
    explicit environment marker are excluded.
    """
    _subject, account = _active_account_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    filters = _account_evidence_scope_filters(workspace_id, account)
    if filters is None:
        return {
            "workspace_id": workspace_id,
            "subject_id": str(subject_id),
            "subject_type": "ACCOUNT",
            "workspace_account_id": str(account.workspace_account_id),
            "availability": "ACCOUNT_IDENTITY_NOT_RESOLVED",
            "evidence_count": 0,
            "evidence_type_count": 0,
            "evidence_types": [],
            "section_coverage": {},
            "account_type": {
                "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
                "value": None,
                "record_count": 0,
                "distinct_value_count": 0,
            },
            "broker": {
                "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
                "value": None,
                "record_count": 0,
                "distinct_value_count": 0,
            },
            "broker_server": {
                "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
                "value": None,
                "record_count": 0,
                "distinct_value_count": 0,
            },
            "provider_account_configuration": {
                key: {
                    "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
                    "value": None,
                    "record_count": 0,
                    "distinct_value_count": 0,
                }
                for key in (
                    "margin_mode",
                    "leverage",
                    "limited_risk",
                    "french_risk",
                    "provider_access_rights",
                )
            },
            "first_registered_at": None,
            "last_registered_at": None,
            "scope_basis": "NONE",
            "mapping_notice": "A provider, native Account ID and recognized LIVE/DEMO/PAPER environment are required for direct Account evidence attribution. No workspace-wide or unresolved native-ID fallback is used.",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    try:
        grouped = (
            db.query(
                func.upper(EvidenceRegistryModel.evidence_type).label("evidence_type"),
                func.count(EvidenceRegistryModel.canonical_evidence_id).label("record_count"),
                func.min(EvidenceRegistryModel.registered_at).label("first_registered_at"),
                func.max(EvidenceRegistryModel.registered_at).label("last_registered_at"),
            )
            .filter(*filters)
            .group_by(func.upper(EvidenceRegistryModel.evidence_type))
            .order_by(
                func.count(EvidenceRegistryModel.canonical_evidence_id).desc(),
                func.upper(EvidenceRegistryModel.evidence_type).asc(),
            )
            .all()
        )

        json_sections = (
            EvidenceRegistryModel.metadata_payload,
            EvidenceRegistryModel.canonical_payload,
            EvidenceRegistryModel.canonical_payload["identity"],
            EvidenceRegistryModel.canonical_payload["provider"],
            EvidenceRegistryModel.canonical_payload["financial"],
            EvidenceRegistryModel.canonical_payload["metadata"],
            EvidenceRegistryModel.canonical_payload["custom_fields"],
        )
        coverage_columns = [
            func.sum(
                case(
                    (_account_evidence_field_present(json_sections, field_names), 1),
                    else_=0,
                )
            ).label(section_name)
            for section_name, field_names in _ACCOUNT_EVIDENCE_DOMAIN_FIELDS.items()
        ]
        account_snapshot_filters = [
            *filters,
            func.upper(func.btrim(EvidenceRegistryModel.evidence_type)) == "ACCOUNT",
        ]
        coverage_row = db.query(*coverage_columns).filter(*account_snapshot_filters).one()

        provider_metadata = EvidenceRegistryModel.metadata_payload
        provider_payload = EvidenceRegistryModel.canonical_payload["provider"]
        canonical_metadata = EvidenceRegistryModel.canonical_payload["metadata"]
        account_snapshot_only = ("ACCOUNT",)
        account_type_projection = _account_evidence_value_projection(
            db,
            filters=filters,
            candidates=(
                provider_metadata["account_type"].as_string(),
                provider_payload["account_type"].as_string(),
                canonical_metadata["account_type"].as_string(),
            ),
            normalization="UPPER",
            evidence_types=account_snapshot_only,
        )
        broker_projection = _account_evidence_value_projection(
            db,
            filters=filters,
            candidates=(canonical_metadata["broker"].as_string(),),
            normalization="LOWER",
            evidence_types=account_snapshot_only,
        )
        broker_server_projection = _account_evidence_value_projection(
            db,
            filters=filters,
            candidates=(
                EvidenceRegistryModel.broker_server,
                provider_metadata["broker_server"].as_string(),
                provider_payload["broker_server"].as_string(),
                canonical_metadata["broker_server"].as_string(),
            ),
            normalization="LOWER",
            evidence_types=account_snapshot_only,
        )
        account_settings = {
            "margin_mode": _account_evidence_value_projection(
                db, filters=filters, candidates=(canonical_metadata["margin_mode"].as_string(),),
                normalization="UPPER", evidence_types=account_snapshot_only,
            ),
            "leverage": _account_evidence_value_projection(
                db, filters=filters, candidates=(canonical_metadata["leverage"].as_string(),),
                normalization="LOWER", evidence_types=account_snapshot_only,
            ),
            "limited_risk": _account_evidence_value_projection(
                db, filters=filters, candidates=(canonical_metadata["is_limited_risk"].as_string(),),
                normalization="LOWER", evidence_types=account_snapshot_only,
            ),
            "french_risk": _account_evidence_value_projection(
                db, filters=filters, candidates=(canonical_metadata["french_risk"].as_string(),),
                normalization="LOWER", evidence_types=account_snapshot_only,
            ),
            "provider_access_rights": _account_evidence_value_projection(
                db, filters=filters, candidates=(canonical_metadata["access_rights"].as_string(),),
                normalization="UPPER", evidence_types=account_snapshot_only,
            ),
        }
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "account_evidence_inventory_unavailable",
                "message": "The exact Account-scoped Evidence Registry summary is temporarily unavailable.",
            },
        ) from exc

    evidence_types = [
        {
            "evidence_type": str(row.evidence_type),
            "record_count": int(row.record_count or 0),
            "first_registered_at": row.first_registered_at.isoformat() if row.first_registered_at else None,
            "last_registered_at": row.last_registered_at.isoformat() if row.last_registered_at else None,
        }
        for row in grouped
    ]
    evidence_count = sum(item["record_count"] for item in evidence_types)
    first_values = [row.first_registered_at for row in grouped if row.first_registered_at is not None]
    last_values = [row.last_registered_at for row in grouped if row.last_registered_at is not None]
    reference_limit = 25
    reference_rows = (
        db.query(
            EvidenceRegistryModel.canonical_evidence_id,
            EvidenceRegistryModel.evidence_type,
            EvidenceRegistryModel.evidence_version,
            EvidenceRegistryModel.evidence_hash,
            EvidenceRegistryModel.lifecycle,
            EvidenceRegistryModel.registered_at,
            EvidenceRegistryModel.provider_name,
            EvidenceRegistryModel.provider_platform,
            EvidenceRegistryModel.broker_server,
        )
        .filter(*filters)
        .order_by(
            EvidenceRegistryModel.registered_at.desc(),
            EvidenceRegistryModel.canonical_evidence_id.desc(),
        )
        .limit(reference_limit + 1)
        .all()
    )
    evidence_references = [
        {
            "canonical_evidence_id": str(row.canonical_evidence_id),
            "evidence_type": str(getattr(row.evidence_type, "value", row.evidence_type)),
            "evidence_version": int(row.evidence_version),
            "evidence_hash": str(row.evidence_hash),
            "lifecycle": str(getattr(row.lifecycle, "value", row.lifecycle)),
            "registered_at": row.registered_at.isoformat() if row.registered_at else None,
            "provider_name": str(row.provider_name),
            "provider_platform": str(row.provider_platform),
            "broker_server": str(row.broker_server) if row.broker_server else None,
        }
        for row in reference_rows[:reference_limit]
    ]
    coverage = {
        section_name: {
            "record_count": int(getattr(coverage_row, section_name) or 0),
            "availability": (
                "AVAILABLE"
                if int(getattr(coverage_row, section_name) or 0) > 0
                else "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE"
            ),
        }
        for section_name in _ACCOUNT_EVIDENCE_DOMAIN_FIELDS
    }
    type_counts = {item["evidence_type"]: item["record_count"] for item in evidence_types}

    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "subject_type": "ACCOUNT",
        "workspace_account_id": str(account.workspace_account_id),
        "availability": "AVAILABLE" if evidence_count else "NO_MATCHING_ACCOUNT_EVIDENCE",
        "evidence_count": evidence_count,
        "evidence_type_count": len(evidence_types),
        "evidence_types": evidence_types,
        "evidence_references": evidence_references,
        "evidence_reference_sample_limit": reference_limit,
        "evidence_references_truncated": len(reference_rows) > reference_limit,
        "section_coverage": coverage,
        "account_type": account_type_projection,
        "broker": broker_projection,
        "broker_server": broker_server_projection,
        "provider_account_configuration": account_settings,
        "provider_user_evidence_count": int(type_counts.get("USER", 0)),
        "account_snapshot_evidence_count": int(type_counts.get("ACCOUNT", 0)),
        "financial_snapshot_evidence_count": sum(
            int(type_counts.get(name, 0))
            for name in ("BALANCE", "EQUITY", "MARGIN", "BUYING_POWER")
        ),
        "first_registered_at": min(first_values).isoformat() if first_values else None,
        "last_registered_at": max(last_values).isoformat() if last_values else None,
        "scope_basis": "EXACT_WORKSPACE_PROVIDER_PLATFORM_NATIVE_ACCOUNT_AND_ENVIRONMENT",
        "mapping_notice": (
            "Only Evidence Registry records with the exact workspace, provider, platform and native Account ID, "
            "a matching explicit LIVE/DEMO/PAPER environment, and no institutional/IEC identity markers are included. "
            "Unmarked or conflicting legacy records are excluded. This projection reports evidence coverage only; "
            "it does not expose raw payloads or infer legal ownership, account-holder relationships, mandate, documents or user permissions."
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/claims")
@with_workspace_rls_context
def get_account_subject_claims(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Project exact Account-scoped canonical claim versions without mutation."""
    subject, account = _active_account_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    canonical_account_id = str(account.workspace_account_id)
    native_account_id = str(account.provider_account_id or "").strip() or None

    # Legacy native identifiers are resolvable only when unique within this
    # workspace, across provider and environment identities.
    native_id_is_unique = True
    if native_account_id:
        native_matches = (
            db.query(WorkspaceAccountModel.workspace_account_id)
            .filter(
                WorkspaceAccountModel.workspace_id == workspace_id,
                WorkspaceAccountModel.provider_account_id == native_account_id,
            )
            .limit(2)
            .all()
        )
        native_id_is_unique = len(native_matches) == 1 and str(native_matches[0][0]) == canonical_account_id

    active_binding_count = (
        db.query(WorkspaceAccountSourceBindingModel.binding_id)
        .filter(
            WorkspaceAccountSourceBindingModel.workspace_id == workspace_id,
            WorkspaceAccountSourceBindingModel.workspace_account_id == canonical_account_id,
            WorkspaceAccountSourceBindingModel.state == "ACTIVE",
        )
        .count()
    )

    try:
        claims, claims_truncated = ucs.list_claims_for_account_scope(
            workspace_id=workspace_id,
            workspace_account_id=canonical_account_id,
            native_account_id=native_account_id,
            limit=_MAX_ACCOUNT_CLAIM_CANDIDATES,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "account_claim_inventory_unavailable",
                "message": "The canonical Account-scoped Claim Operations projection is temporarily unavailable.",
            },
        ) from exc

    direct_by_pillar: dict[int, list[dict[str, Any]]] = defaultdict(list)
    contextual_by_pillar: dict[int, list[dict[str, Any]]] = defaultdict(list)
    direct_versions: set[tuple[int, int]] = set()
    contextual_versions: set[tuple[int, int]] = set()

    for claim in claims:
        identity = claim.specification.identity
        if int(getattr(identity, "workspace_id", 0) or 0) != workspace_id:
            continue

        attribution = classify_account_claim_scope(
            claim,
            workspace_account_id=canonical_account_id,
            native_account_id=native_account_id,
            native_account_id_is_unique=native_id_is_unique,
        )
        if attribution is None:
            continue

        pillar_mappings = account_pillar_mappings_for_claim(claim)
        if not pillar_mappings:
            continue

        is_direct = attribution in {
            "DIRECT_ACCOUNT_SCOPE",
            "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE",
        }
        projection_target = direct_by_pillar if is_direct else contextual_by_pillar
        for mapping in pillar_mappings:
            pillar_number = int(mapping["pillar_number"])
            projected = safe_account_claim_projection(
                claim,
                attribution=attribution,
                account_pillar_number=pillar_number,
                mapping=mapping,
            )
            projection_target[pillar_number].append(projected)

        claim_id = identity.claim_id
        version_number = identity.version_number
        if isinstance(claim_id, int) and claim_id > 0 and isinstance(version_number, int) and version_number > 0:
            (direct_versions if is_direct else contextual_versions).add((claim_id, version_number))

    for grouped in (direct_by_pillar, contextual_by_pillar):
        for rows in grouped.values():
            rows.sort(
                key=lambda row: (
                    row.get("claim_number") or 0,
                    row.get("version_number") or 0,
                    row.get("claim_id") or 0,
                )
            )

    pillars = canonical_account_pillars(direct_by_pillar, contextual_by_pillar)
    generated_at = datetime.now(timezone.utc).isoformat()
    availability = "AVAILABLE" if direct_versions else "NO_DIRECT_MATCHING_RECORDS"

    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "subject_type": "ACCOUNT",
        "account": {
            "workspace_account_id": canonical_account_id,
            "provider_id": account.provider_id,
            "provider_name": account.provider_name,
            "platform": account.platform,
            "environment": account.environment,
            "account_type": account.account_type,
            "currency": account.currency,
            "identity_state": account.identity_state,
            "provider_account_reference_masked": _masked_account_reference(native_account_id),
            "source_binding_count": int(active_binding_count),
        },
        "availability": availability,
        "total_direct_mapped_claim_versions": len(direct_versions),
        "total_contextual_claim_versions": len(contextual_versions),
        "pillar_count": 12,
        "pillars": pillars,
        "trust_intelligence_role": None,
        "trust_intelligence_synthesizes_pillars": [],
        "claim_scan": {
            "candidate_limit": _MAX_ACCOUNT_CLAIM_CANDIDATES,
            "may_have_more": bool(claims_truncated),
        },
        "mapping_notice": (
            "Pillar placement is a relevance crosswalk from canonical Claim Operations claim type. "
            "It is not a pillar assessment, verification, sufficiency decision or trust score."
        ),
        "generated_at": generated_at,
    }


@router.get("/pillars")
@with_workspace_rls_context
def get_account_subject_pillars(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
) -> dict[str, Any]:
    """Return the twelve subject-specific Account pillar definitions."""
    _subject, account = _active_account_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "subject_type": "ACCOUNT",
        "workspace_account_id": str(account.workspace_account_id),
        "pillar_count": 12,
        "pillars": canonical_account_pillars(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
