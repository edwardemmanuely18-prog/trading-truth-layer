from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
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
from app.models.ucs_audit_event import UCSAuditEvent
from app.models.claim_governance import UCSClaimGovernanceRecord
from app.services.market_environment.models.claim_context import MarketEnvironmentClaimContextSnapshot
from app.services.market_environment.api.dependencies import require_market_environment_page_access
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.temporal_trust_v2 import TemporalTrustError, TemporalTrustService
from app.services.investigation_center_v2.policies.access_policy import (
    CaseAccessDenied,
    require_case_access,
)
from app.services.investigation_center_v2.service import InvestigationCenterService
from app.services.investigation_center_v2.services.temporal_reconstruction import TemporalReconstructionService
from app.api.routes.investigation_center_v2 import _IIS_READ, _IIS_TEMPORAL_READ
from app.services.public_trust_layer_v2.services.profile_snapshot_projection import (
    profile_current_snapshot_row,
    profile_safe_value,
    profile_iso,
)
from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
    get_public_claim_cei_detail,
)
from app.services.public_trust_layer_v2.services.public_claims_service import (
    get_institutional_claim_tvs_detail,
)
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
_PTL_MARKET_CONTEXT_ACCESS = require_market_environment_page_access(
    "claim_context",
    operation_entitlements=("feature.market_environment.claim_context.read",),
    requires_market_data=True,
    requires_advanced_mode=False,
)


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


def _load_exact_account_claim_version(
    *,
    db: Session,
    ucs: Any,
    workspace_id: int,
    subject_id: UUID,
    claim_id: int,
    version_number: int,
    pillar_number: int,
) -> tuple[Any, WorkspaceAccountModel, dict[str, Any]]:
    """Prove exact Account attribution and pillar relevance before any claim detail read."""
    if claim_id < 1 or version_number < 1 or pillar_number < 1 or pillar_number > 12:
        raise HTTPException(status_code=422, detail={"code": "account_claim_version_identity_invalid"})
    subject, account = _active_account_subject(
        db, workspace_id=workspace_id, subject_id=subject_id
    )
    canonical_account_id = str(account.workspace_account_id)
    native_account_id = str(account.provider_account_id or "").strip() or None
    native_unique = True
    if native_account_id:
        matches = (
            db.query(WorkspaceAccountModel.workspace_account_id)
            .filter(
                WorkspaceAccountModel.workspace_id == workspace_id,
                WorkspaceAccountModel.provider_account_id == native_account_id,
            )
            .limit(2)
            .all()
        )
        native_unique = len(matches) == 1 and str(matches[0][0]) == canonical_account_id
    try:
        loaded = ucs.load_claim_state(
            workspace_id=workspace_id,
            claim_id=int(claim_id),
            version_number=int(version_number),
            load_snapshot=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "account_claim_source_unavailable", "message": "The exact canonical Account claim version is temporarily unavailable."},
        ) from exc
    claim = getattr(loaded, "claim", None)
    if not bool(getattr(loaded, "found", False)) or claim is None:
        raise HTTPException(status_code=404, detail={"code": "account_claim_version_not_found"})
    identity = getattr(getattr(claim, "specification", None), "identity", None)
    try:
        exact_identity = (
            int(getattr(identity, "workspace_id", 0) or 0) == workspace_id
            and int(getattr(identity, "claim_id", 0) or 0) == claim_id
            and int(getattr(identity, "version_number", 0) or 0) == version_number
        )
    except (TypeError, ValueError):
        exact_identity = False
    if not exact_identity:
        raise HTTPException(status_code=404, detail={"code": "account_claim_version_not_found"})
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id=canonical_account_id,
        native_account_id=native_account_id,
        native_account_id_is_unique=native_unique,
    )
    if attribution not in {"DIRECT_ACCOUNT_SCOPE", "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE"}:
        # Do not expose aggregate or mixed-source claim detail through an Account route.
        raise HTTPException(status_code=404, detail={"code": "account_claim_version_not_found"})
    mappings = {
        int(item["pillar_number"]): item
        for item in account_pillar_mappings_for_claim(claim)
    }
    mapping = mappings.get(int(pillar_number))
    if mapping is None:
        raise HTTPException(status_code=404, detail={"code": "account_claim_not_mapped_to_pillar"})
    return claim, account, {
        "attribution": attribution,
        "mapping": mapping,
        "canonical_account_id": canonical_account_id,
    }


def _account_claim_lifecycle_visibility(claim: Any) -> tuple[str, str]:
    lifecycle_object = getattr(claim, "lifecycle", None)
    lifecycle = _token(getattr(lifecycle_object, "lifecycle", lifecycle_object))
    visibility = _token(getattr(lifecycle_object, "visibility", getattr(claim, "visibility", None)))
    return lifecycle, visibility


def _account_claim_identity(
    *,
    workspace_id: int,
    subject_id: UUID,
    claim: Any,
    claim_id: int,
    version_number: int,
    pillar_number: int,
    mapping: dict[str, Any],
    attribution: str,
) -> dict[str, Any]:
    spec = claim.specification
    identity = spec.identity
    return {
        "workspace_id": int(workspace_id),
        "subject_id": str(subject_id),
        "claim": {
            "claim_id": int(claim_id),
            "claim_number": getattr(identity, "claim_number", None),
            "name": str(getattr(spec, "name", "")),
            "claim_type": _token(getattr(spec, "claim_type", None)),
            "canonical_claim_pillar_number": int(getattr(spec, "pillar_number", 0) or 0),
            "pillar_number": int(pillar_number),
            "pillar_key": str(mapping["pillar_key"]),
            "version_number": int(version_number),
            "lifecycle": _account_claim_lifecycle_visibility(claim)[0],
            "visibility": _account_claim_lifecycle_visibility(claim)[1],
            "claim_hash": getattr(getattr(claim, "lineage", None), "claim_hash", None),
            "account_scope_attribution": attribution,
        },
    }


def _account_snapshot_or_none(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
):
    try:
        row = profile_current_snapshot_row(
            db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
        )
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "account_claim_snapshot_unavailable", "message": "The exact Account claim snapshot projection is temporarily unavailable."},
        ) from exc
    return row


def _account_snapshot_matches_claim(row: Any, claim: Any) -> bool:
    lineage_hash = str(getattr(getattr(claim, "lineage", None), "claim_hash", "") or "").strip().lower()
    source_hash = str(row[2] or "").strip().lower() if row is not None else ""
    return bool(
        row is not None
        and str(row[3] or "").upper() == "CURRENT_HASH_MATCH"
        and lineage_hash
        and source_hash
        and lineage_hash == source_hash
    )


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/analytics")
@with_workspace_rls_context
def get_account_claim_version_analytics(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    claim, _account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    row = _account_snapshot_or_none(db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
    if row is None or not _account_snapshot_matches_claim(row, claim):
        return {
            **identity,
            "availability": "NO_CURRENT_HASH_MATCH",
            "analytics": None,
            "performance": None,
            "provenance": None,
            "notice": "No current hash-matched immutable snapshot is available for this exact Account claim version. No analytics are inferred.",
        }
    analytics_raw = row[5] if isinstance(row[5], dict) else {}
    performance_raw = row[6] if isinstance(row[6], dict) else {}
    claim_type = _token(claim.specification.claim_type)
    expected_owners = ["TPS", "DAS"] if claim_type in {"FINANCIAL", "TRADING", "RISK"} else ["DAS"]
    domain_outputs = analytics_raw.get("domain_outputs") if isinstance(analytics_raw.get("domain_outputs"), dict) else {}
    domain_states = analytics_raw.get("domain_output_states") if isinstance(analytics_raw.get("domain_output_states"), dict) else {}
    das_available = bool(domain_outputs or domain_states)
    tps_fields = (
        "trade_count", "net_profit", "gross_profit", "gross_loss", "profit_factor",
        "expectancy", "average_win", "average_loss", "payoff_ratio", "winning_trades",
        "losing_trades", "win_rate", "loss_rate", "max_drawdown", "recovery_factor",
        "volatility", "sharpe", "sortino", "performance_band",
    )
    tps_available = "TPS" in expected_owners and bool(
        performance_raw.get("available")
        or any(performance_raw.get(key) is not None for key in tps_fields)
        or performance_raw.get("derived_outputs")
        or performance_raw.get("derived_output_states")
    )
    das = {
        "availability": "AVAILABLE" if das_available else "NOT_REPORTED",
        "owner": "DAS",
        "output_count": int(analytics_raw.get("domain_output_count") or len(domain_outputs)),
        "computed_count": int(analytics_raw.get("domain_computed_count") or 0),
        "unavailable_count": int(analytics_raw.get("domain_unavailable_count") or 0),
        "insufficient_count": int(analytics_raw.get("domain_insufficient_count") or 0),
        "not_applicable_count": int(analytics_raw.get("domain_not_applicable_count") or 0),
        "unknown_count": int(analytics_raw.get("domain_unknown_count") or 0),
        "coverage_ratio": analytics_raw.get("analytical_coverage_ratio"),
        "outputs": profile_safe_value(domain_outputs) or {},
        "output_states": profile_safe_value(domain_states) or {},
        "output_metadata": profile_safe_value(analytics_raw.get("domain_output_metadata")) or {},
        "metric_contexts": profile_safe_value(analytics_raw.get("metric_contexts")) or {},
        "population_context": profile_safe_value(analytics_raw.get("population_context")) or {},
    }
    tps = {
        "availability": "AVAILABLE" if tps_available else ("NOT_APPLICABLE" if "TPS" not in expected_owners else "NOT_REPORTED"),
        "owner": "TPS",
        "performance": profile_safe_value(performance_raw) or {},
        "metrics": profile_safe_value(analytics_raw.get("metrics")) or [],
        "equity_curve": profile_safe_value(analytics_raw.get("equity_curve")),
        "timeline": profile_safe_value(analytics_raw.get("timeline")) or [],
        "trade_distribution": profile_safe_value(analytics_raw.get("trade_distribution")),
        "pnl": profile_safe_value(analytics_raw.get("pnl")),
        "exposure": profile_safe_value(analytics_raw.get("exposure")),
    }
    availability = "AVAILABLE" if das_available or tps_available else "NOT_REPORTED"
    return {
        **identity,
        "availability": availability,
        "analytics": {
            "availability": availability,
            "claim_type": claim_type,
            "claim_profile_version": analytics_raw.get("claim_profile_version"),
            "analytics_version": analytics_raw.get("analytics_version"),
            "analytics_families": profile_safe_value(analytics_raw.get("analytics_families")) or [],
            "domains_executed": profile_safe_value(analytics_raw.get("domains_executed")) or [],
            "interpretation": profile_safe_value(analytics_raw.get("interpretation")),
            "applicable_output_count": analytics_raw.get("applicable_output_count"),
            "applicable_output_coverage_ratio": analytics_raw.get("applicable_output_coverage_ratio"),
            "das": das,
            "tps": tps,
            "warnings": profile_safe_value(analytics_raw.get("warnings")) or [],
            "limitations": profile_safe_value(analytics_raw.get("limitations")) or [],
            "generated_at": profile_iso(analytics_raw.get("generated_at") or row[4]),
            "boundary": "Exact Account claim version and current immutable Claim Operations snapshot. PTL does not compute DAS/TPS analytics.",
        },
        "performance": None,
        "provenance": {
            "snapshot_revision_id": str(row[0]) if row[0] else None,
            "composite_snapshot_id": str(row[1]) if row[1] else None,
            "source_claim_hash": str(row[2]),
            "provenance_status": str(row[3]),
            "generated_at": profile_iso(row[4]),
        },
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_CURRENT_SNAPSHOT_READ_ONLY",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/evidence-market-dependencies")
@with_workspace_rls_context
def get_account_claim_version_evidence_dependencies(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
    _evidence_access: Any = Depends(_EVIDENCE_READ),
    _registry_core_access: Any = Depends(_REGISTRY_CORE_ACCESS),
) -> dict[str, Any]:
    claim, account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    row = _account_snapshot_or_none(db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
    if row is None or not _account_snapshot_matches_claim(row, claim):
        return {
            **identity,
            "availability": "NO_CURRENT_HASH_MATCH",
            "evidence": {"availability": "NOT_AVAILABLE", "references": [], "reference_count": None},
            "market_context": {"availability": "NOT_MATERIALIZED"},
            "dependencies": {"availability": "NOT_AVAILABLE", "items": []},
            "provenance": None,
            "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_BOUNDED_READ_ONLY",
        }
    observed = row[7] if isinstance(row[7], dict) else {}
    evidence_summary = row[8] if isinstance(row[8], dict) else {}
    relationships = row[9] if isinstance(row[9], dict) else {}
    raw_ids = observed.get("registry_evidence_ids")
    registry_ids = tuple(dict.fromkeys(
        str(value).strip() for value in raw_ids
        if isinstance(value, (str, int)) and str(value).strip()
    )) if isinstance(raw_ids, (list, tuple)) else ()
    exact_filters = _account_evidence_scope_filters(workspace_id, account)
    evidence_rows = []
    if registry_ids and exact_filters is not None:
        evidence_rows = (
            db.query(
                EvidenceRegistryModel.canonical_evidence_id,
                EvidenceRegistryModel.evidence_type,
                EvidenceRegistryModel.evidence_version,
                EvidenceRegistryModel.evidence_hash,
                EvidenceRegistryModel.lifecycle,
                EvidenceRegistryModel.registered_at,
                EvidenceRegistryModel.provider_name,
                EvidenceRegistryModel.provider_platform,
            )
            .filter(
                *exact_filters,
                EvidenceRegistryModel.canonical_evidence_id.in_(registry_ids[:500]),
            )
            .order_by(EvidenceRegistryModel.registered_at.desc(), EvidenceRegistryModel.canonical_evidence_id.desc())
            .limit(26)
            .all()
        )
    refs = [
        {
            "canonical_evidence_id": str(item.canonical_evidence_id),
            "evidence_type": _token(item.evidence_type),
            "evidence_version": int(item.evidence_version),
            "evidence_hash": str(item.evidence_hash),
            "lifecycle": _token(item.lifecycle),
            "registered_at": profile_iso(item.registered_at),
            "provider_name": str(item.provider_name),
            "provider_platform": str(item.provider_platform),
        }
        for item in evidence_rows[:25]
    ]
    edges = relationships.get("relationship_edges") if isinstance(relationships.get("relationship_edges"), (list, tuple)) else []
    dependencies = {
        "availability": "AVAILABLE" if relationships else "NOT_REPORTED",
        "owner": "CLAIM_OPERATIONS",
        "supports": profile_safe_value(relationships.get("supports")) or [],
        "consumed_by": profile_safe_value(relationships.get("consumed_by")) or [],
        "depends_on": profile_safe_value(relationships.get("depends_on")) or [],
        "related_claims": profile_safe_value(relationships.get("related_claims")) or [],
        "relationship_edges": profile_safe_value(edges, max_list_items=100) or [],
        "relationship_edges_total": len(edges),
        "relationship_edges_truncated": len(edges) > 100,
        "relationship_summary": profile_safe_value(relationships.get("relationship_summary")),
        "materialization_status": profile_safe_value(relationships.get("materialization_status")),
        "intelligence_version": profile_safe_value(relationships.get("intelligence_version")),
        "generated_at": profile_iso(relationships.get("generated_at")),
    }
    return {
        **identity,
        "availability": "AVAILABLE",
        "evidence": {
            "availability": "AVAILABLE" if refs else ("NO_MATCHING_EXACT_ACCOUNT_REFERENCES" if registry_ids else "NOT_REPORTED"),
            "owner": "EVIDENCE_REGISTRY",
            "observed_registry_object_count": int(evidence_summary.get("evidence_count") or observed.get("evidence_count") or len(registry_ids)),
            "canonical_reference_id_count": len(registry_ids),
            "exact_account_reference_count": len(refs),
            "references": refs,
            "references_returned": len(refs),
            "sample_limit": 25,
            "references_truncated": len(registry_ids) > len(refs) or len(evidence_rows) > 25,
            "evidence_type_counts": profile_safe_value(evidence_summary.get("evidence_type_counts")) or {},
            "eligible_evidence_type_counts": profile_safe_value(evidence_summary.get("eligible_evidence_type_counts")) or {},
            "eligible_count": evidence_summary.get("eligible_count"),
            "excluded_count": evidence_summary.get("excluded_count"),
            "mapped_count": evidence_summary.get("mapped_count"),
            "unmapped_count": evidence_summary.get("unmapped_count"),
            "independent_source_count": evidence_summary.get("independent_source_count"),
            "object_coverage_ratio": evidence_summary.get("object_coverage_ratio"),
            "eligible_object_coverage_ratio": evidence_summary.get("eligible_object_coverage_ratio"),
            "eligible_evidence_class_coverage_ratio": evidence_summary.get("eligible_evidence_class_coverage_ratio"),
            "requirement_status": profile_safe_value(evidence_summary.get("requirement_status")) or {},
            "missing_required": profile_safe_value(evidence_summary.get("missing_required")) or [],
            "conflicts": profile_safe_value(evidence_summary.get("conflicts")) or [],
            "evidence_quality": evidence_summary.get("evidence_quality"),
            "freshness_status": evidence_summary.get("freshness_status"),
            "reconciliation_status": evidence_summary.get("reconciliation_status"),
            "registry_snapshot_id": evidence_summary.get("registry_snapshot_id") or observed.get("registry_snapshot_id"),
            "generated_at": profile_iso(evidence_summary.get("registry_generated_at") or evidence_summary.get("generated_at")),
            "scope_basis": "EXACT_WORKSPACE_ACCOUNT_PROVIDER_PLATFORM_NATIVE_ID_AND_DEMO_LIVE_ENVIRONMENT",
            "notice": "Evidence references are re-filtered against this Account's canonical provider/platform/native identity/environment. Snapshot coverage remains Claim Operations' assessment; PTL does not recalculate eligibility.",
        },
        "market_context": {
            "availability": "READ_FROM_SEPARATELY_AUTHORIZED_ACCOUNT_CLAIM_ENDPOINT",
            "owner": "MARKET_ENVIRONMENT",
            "notice": "Market Environment context is loaded separately under its own domain and market-data authorization.",
        },
        "dependencies": dependencies,
        "provenance": {
            "snapshot_revision_id": str(row[0]) if row[0] else None,
            "composite_snapshot_id": str(row[1]) if row[1] else None,
            "provenance_status": str(row[3]),
            "generated_at": profile_iso(row[4]),
        },
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_BOUNDED_READ_ONLY",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/market-context")
@with_workspace_rls_context
def get_account_claim_version_market_context(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
    _market_access: Any = Depends(_PTL_MARKET_CONTEXT_ACCESS),
) -> dict[str, Any]:
    claim, _account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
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
            func.jsonb_array_length(MarketEnvironmentClaimContextSnapshot.observation_references),
            func.jsonb_array_length(MarketEnvironmentClaimContextSnapshot.environment_state_references),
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
    if market is None:
        return {
            **identity,
            "availability": "NOT_MATERIALIZED",
            "owner": "MARKET_ENVIRONMENT",
            "market_context": None,
            "notice": "No Market Environment snapshot exists for this exact Account-scoped claim version.",
        }
    observations = profile_safe_value(market[12], max_list_items=100) or []
    environment_states = profile_safe_value(market[13], max_list_items=50) or []
    return {
        **identity,
        "availability": _token(market[3]) if _token(market[3]) not in {"AVAILABLE", "PARTIAL", "CONTEXTUAL"} else "AVAILABLE",
        "owner": "MARKET_ENVIRONMENT",
        "market_context": {
            "snapshot_id": str(market[0]),
            "snapshot_version": int(market[1]),
            "snapshot_hash": str(market[2]),
            "context_status": str(market[3]),
            "market_scope_code": str(market[4]),
            "period_start": market[5].isoformat() if market[5] else None,
            "period_end": market[6].isoformat() if market[6] else None,
            "dimension_codes": profile_safe_value(market[7]) or [],
            "observation_reference_count": int(market[8] or 0),
            "environment_state_reference_count": int(market[9] or 0),
            "materialized_at": profile_iso(market[10]),
            "relevance_basis": profile_safe_value(market[11]) or {},
            "observation_references": observations,
            "observation_references_truncated": int(market[8] or 0) > len(observations),
            "environment_state_references": environment_states,
            "environment_state_references_truncated": int(market[9] or 0) > len(environment_states),
        },
        "notice": "Market Environment remains the authority for market observations and contextual state; PTL does not infer context.",
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_MARKET_ENVIRONMENT_READ_ONLY",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/events-timeline")
@with_workspace_rls_context
def get_account_claim_version_events(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    limit: int = Query(default=100, ge=1, le=100),
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    claim, _account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    try:
        events = TemporalTrustService(db).list_claim_version_event_timeline(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            limit=limit,
        )
    except TemporalTrustError as exc:
        raise HTTPException(status_code=503, detail={"code": "temporal_trust_source_unavailable", "message": "The Temporal Trust event ledger is temporarily unavailable."}) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"code": "temporal_trust_source_unavailable", "message": "The Temporal Trust event ledger is temporarily unavailable."}) from exc
    event_fields = (
        "event_type", "source_type", "materiality", "effective_at", "observed_at",
        "timestamp_basis", "affected_pillars", "revalidation_scope", "trigger_family",
        "state_observation",
    )
    projected = []
    for raw in events or ():
        if not isinstance(raw, dict):
            continue
        item = {
            key: profile_safe_value(raw.get(key))
            for key in event_fields
            if raw.get(key) is not None
        }
        if item:
            projected.append(item)
    return {
        **identity,
        "count": len(projected),
        "limit": int(limit),
        "may_be_truncated": len(projected) >= int(limit),
        "events": projected,
        "source": "TTL_TEMPORAL_CHANGE_EVENT_LEDGER",
        "owner": "TEMPORAL_TRUST",
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_BOUNDED_READ_ONLY",
        "historical_state_preserved": True,
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/investigations")
@with_workspace_rls_context
def get_account_claim_version_investigations(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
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
    claim, account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    principal_id = str(getattr(authorization, "user_id", "") or "")
    if not principal_id:
        raise HTTPException(status_code=401, detail={"code": "iis_principal_required"})
    reference = {"type": "ACCOUNT", "id": str(account.workspace_account_id)}
    try:
        accessible = InvestigationCenterService(db).list_accessible(
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=None,
            claim_id=claim_id,
            limit=200,
            subject_reference=reference,
            version_number=version_number,
        )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc
    output = []
    for candidate in accessible:
        if int(candidate.get("claim_id") or 0) != claim_id or int(candidate.get("version_number") or 0) != version_number:
            continue
        subject_ref = candidate.get("subject_reference_json")
        if not isinstance(subject_ref, dict) or _token(subject_ref.get("type")) != "ACCOUNT" or str(subject_ref.get("id") or "") != str(account.workspace_account_id):
            continue
        investigation_id = str(candidate.get("investigation_id") or "")
        if not investigation_id:
            continue
        try:
            require_case_access(
                db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=principal_id, action="READ", purpose=access_purpose,
            )
            detail = InvestigationCenterService(db).get_case_detail(
                workspace_id=workspace_id, investigation_id=investigation_id,
            )
        except (CaseAccessDenied, KeyError):
            continue
        except EntitlementError as exc:
            raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc
        raw_case = detail.get("case") if isinstance(detail.get("case"), dict) else candidate
        case_fields = ("investigation_id", "title", "case_type", "status", "case_classification", "materiality", "detected_at", "created_at", "updated_at")
        case = {
            key: profile_iso(raw_case.get(key)) if key.endswith("_at") else profile_safe_value(raw_case.get(key))
            for key in case_fields if raw_case.get(key) is not None
        }
        def rows(raw_rows: Any, fields: tuple[str, ...], limit_rows: int) -> list[dict[str, Any]]:
            result = []
            for raw in (raw_rows if isinstance(raw_rows, (list, tuple)) else [])[:limit_rows]:
                if not isinstance(raw, dict):
                    continue
                item = {}
                for key in fields:
                    value = raw.get(key)
                    if value is not None:
                        item[key] = profile_iso(value) if key.endswith("_at") else profile_safe_value(value)
                if item:
                    result.append(item)
            return result
        output.append({
            "case": case,
            "findings": rows(detail.get("findings"), ("finding_id","finding_type","title","summary","description","status","materiality","severity","detected_at","evidence_count","recommendation"), 20),
            "remediations": rows(detail.get("remediations"), ("remediation_id","title","summary","description","status","priority","due_at","completed_at"), 20),
            "events": rows(detail.get("events"), ("event_id","event_type","event_sequence","event_time","occurred_at","from_state","to_state","summary","description","reason_code","action"), 30),
            "read_mode": "EXACT_ACCOUNT_SUBJECT_CLAIM_VERSION_CASE_ACCESS_REVALIDATED",
        })
    return {
        **identity,
        "availability": "AVAILABLE" if output else "NO_AUTHORIZED_MATCHING_CASES",
        "investigation_count": len(output),
        "investigations": output,
        "candidate_limit": 200,
        "may_have_more": len(accessible) == 200,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": "Only cases explicitly tied to this Account and exact claim version passing current IIS case-level READ and purpose checks are returned. Empty results do not prove that no restricted case exists.",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/investigation-timeline")
@with_workspace_rls_context
def get_account_claim_version_investigation_timeline(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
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
    claim, account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    principal_id = str(getattr(authorization, "user_id", "") or "")
    if not principal_id:
        raise HTTPException(status_code=401, detail={"code": "iis_principal_required"})
    reference = {"type": "ACCOUNT", "id": str(account.workspace_account_id)}
    try:
        candidates = InvestigationCenterService(db).list_accessible(
            workspace_id=workspace_id, principal_id=principal_id, status=None,
            claim_id=claim_id, limit=200, subject_reference=reference,
            version_number=version_number,
        )
    except EntitlementError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": exc.message}) from exc
    output = []
    for candidate in candidates:
        ref = candidate.get("subject_reference_json")
        if (
            int(candidate.get("claim_id") or 0) != claim_id
            or int(candidate.get("version_number") or 0) != version_number
            or not isinstance(ref, dict)
            or _token(ref.get("type")) != "ACCOUNT"
            or str(ref.get("id") or "") != str(account.workspace_account_id)
        ):
            continue
        investigation_id = str(candidate.get("investigation_id") or "")
        if not investigation_id:
            continue
        case = {
            "investigation_id": investigation_id,
            "title": profile_safe_value(candidate.get("title") or "Account investigation"),
            "case_type": profile_safe_value(candidate.get("case_type")),
            "status": profile_safe_value(candidate.get("status")),
            "materiality": profile_safe_value(candidate.get("materiality")),
            "detected_at": profile_iso(candidate.get("detected_at")),
        }
        try:
            timeline = TemporalReconstructionService(db).get_timeline(
                workspace_id=workspace_id, investigation_id=investigation_id,
                actor_id=principal_id, purpose=access_purpose, limit=200, offset=0,
            )
        except (CaseAccessDenied, KeyError):
            continue
        except ValueError:
            output.append({
                "case": case, "temporal_availability": "TEMPORAL_AUTHORITY_NOT_ESTABLISHED",
                "episode_windows": [], "temporal_records": [],
                "notice": "The current IIS mandate, authority or scope does not authorize temporal reconstruction.",
            })
            continue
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
        windows: list[dict[str, Any]] = []
        raw_windows = timeline.get("episode_windows", [])
        for raw in raw_windows[:200] if isinstance(raw_windows, (list, tuple)) else ():
            if not isinstance(raw, dict):
                continue
            item: dict[str, Any] = {}
            for key in safe_window_fields:
                value = raw.get(key)
                if value is not None:
                    item[key] = profile_iso(value) if key in {"starts_at", "ends_at"} else profile_safe_value(value)
            if item.get("window_type") in {"PRE_EVENT", "DURING_EVENT", "POST_EVENT"}:
                windows.append(item)

        records: list[dict[str, Any]] = []
        raw_records = timeline.get("temporal_records", [])
        for raw in raw_records[:200] if isinstance(raw_records, (list, tuple)) else ():
            if not isinstance(raw, dict):
                continue
            item: dict[str, Any] = {}
            for key in safe_record_fields:
                if raw.get(key) is not None:
                    item[key] = profile_safe_value(raw.get(key))
            for key in timestamp_fields:
                if raw.get(key) is not None:
                    item[key] = profile_iso(raw.get(key))
            context = raw.get("safe_context_json")
            if isinstance(context, dict):
                item["safe_context"] = {
                    key: profile_safe_value(value)
                    for key, value in context.items()
                    if key in safe_context_fields and value is not None and isinstance(value, (str, int, float, bool))
                }
            if item:
                records.append(item)
        output.append({
            "case": case,
            "temporal_availability": "AVAILABLE" if windows or records else "NO_CANONICAL_TEMPORAL_WINDOWS_OR_RECORDS",
            "episode_windows": windows,
            "temporal_records": records,
            "notice": "IIS owns episode windows and temporal reconstruction; PTL returns only allowlisted source-owned records and does not infer phases, timestamps or causal relationships.",
        })
    return {
        **identity,
        "availability": "AVAILABLE" if output else "NO_AUTHORIZED_TEMPORAL_CASES",
        "investigation_count": len(output),
        "investigations": output,
        "candidate_limit": 200,
        "may_have_more": len(candidates) == 200,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": "Only cases linked to this Account and exact claim version and passing current IIS READ_TEMPORAL authorization are returned.",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/evidence-assurance-detail")
@with_workspace_rls_context
def get_account_claim_version_evidence_assurance(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    claim, _account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    lifecycle, visibility = _account_claim_lifecycle_visibility(claim)
    if lifecycle == "LOCKED" and visibility == "PUBLIC":
        cei = get_public_claim_cei_detail(
            db, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
        )
    else:
        cei = {
            "availability": "NOT_IN_LOCKED_PUBLIC_SCOPE",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": "This exact claim version is outside the LOCKED/PUBLIC CEI detail scope. This is not a negative evidence or verification result.",
        }
    tvs = get_institutional_claim_tvs_detail(
        db,
        workspace_id=workspace_id,
        library_claim={
            "id": claim_id,
            "version_number": version_number,
            "claim_hash": getattr(getattr(claim, "lineage", None), "claim_hash", None),
            "lifecycle": lifecycle,
            "visibility": visibility,
            "claim_type": _token(getattr(claim.specification, "claim_type", None)),
            "pillar_number": int(pillar_number),
        },
    )
    return {
        **identity,
        "availability": "AVAILABLE",
        "claim_evidence_intelligence": profile_safe_value(cei) or {},
        "tvs_verification": profile_safe_value(tvs) or {},
        "assurance": {
            "availability": "AVAILABLE" if cei.get("availability") == "AVAILABLE" else str(cei.get("availability") or "NOT_REPORTED"),
            "authority": "CLAIM_OPERATIONS_CEI",
            "notice": "CEI and TVS remain separate authoritative services. This projection does not promote missing or unavailable assurance to a failed verification result.",
        },
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_BOUNDED_READ_ONLY",
    }


@router.get("/pillars/{pillar_number}/claims/{claim_id}/versions/{version_number}/governance")
@with_workspace_rls_context
def get_account_claim_version_governance(
    workspace_id: int,
    subject_id: UUID,
    pillar_number: int,
    claim_id: int,
    version_number: int,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    claim, _account, verified = _load_exact_account_claim_version(
        db=db, ucs=ucs, workspace_id=workspace_id, subject_id=subject_id,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
    )
    identity = _account_claim_identity(
        workspace_id=workspace_id, subject_id=subject_id, claim=claim,
        claim_id=claim_id, version_number=version_number, pillar_number=pillar_number,
        mapping=verified["mapping"], attribution=verified["attribution"],
    )
    audit = (
        db.query(UCSAuditEvent)
        .filter(
            UCSAuditEvent.workspace_id == workspace_id,
            UCSAuditEvent.claim_id == claim_id,
            UCSAuditEvent.version_number == version_number,
        )
        .order_by(UCSAuditEvent.occurred_at.desc(), UCSAuditEvent.id.desc())
        .limit(100)
        .all()
    )
    governance = (
        db.query(UCSClaimGovernanceRecord)
        .filter(
            UCSClaimGovernanceRecord.workspace_id == workspace_id,
            UCSClaimGovernanceRecord.claim_id == claim_id,
            UCSClaimGovernanceRecord.version_number == version_number,
        )
        .order_by(UCSClaimGovernanceRecord.created_at.desc(), UCSClaimGovernanceRecord.id.desc())
        .limit(100)
        .all()
    )
    return {
        **identity,
        "availability": "AVAILABLE",
        "audit_timeline": [
            {
                "event_type": str(item.event_type),
                "event_category": str(item.event_category),
                "occurred_at": profile_iso(item.occurred_at),
                "summary": profile_safe_value(item.summary),
                "old_state": profile_safe_value(item.old_state),
                "new_state": profile_safe_value(item.new_state),
                "old_visibility": profile_safe_value(item.old_visibility),
                "new_visibility": profile_safe_value(item.new_visibility),
            }
            for item in audit
        ],
        "governance_records": [
            {
                "record_type": str(item.record_type),
                "status": str(item.status),
                "title": profile_safe_value(item.title),
                "summary": profile_safe_value(item.summary),
                "reason": profile_safe_value(item.reason),
                "outcome": profile_safe_value(item.outcome),
                "created_at": profile_iso(item.created_at),
                "resolved_at": profile_iso(item.resolved_at),
            }
            for item in governance
        ],
        "read_mode": "EXACT_ACCOUNT_CLAIM_VERSION_GOVERNANCE_READ_ONLY",
    }
