from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import ptl_features_required

"""Workspace-internal PTL evidence transparency projection.

This service is a read-only projection over canonical UCS snapshots and
workspace-scoped Evidence Registry rows. It never stores evidence, exposes raw
payloads, or reclassifies canonical evidence/claim/verification state.
"""

import math
import re
from time import perf_counter
from typing import Any, Mapping

from sqlalchemy import case, func, literal
from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable

MAX_REFERENCE_CANDIDATES = 250
REFERENCE_QUERY_CHUNK = 100
MAX_PROJECTED_RECORDS = 100
_OBSERVED_SCOPE_PROJECTION_FIELDS = (
    "registry_evidence_ids",
    "period_start",
    "period_end",
    "period_timezone_state",
    "evidence_types",
    "evidence_count",
    "source_count",
    "resolution_status",
    "generated_at",
)
_FINDINGS_COVERAGE_PROJECTION_FIELDS = (
    "state",
    "status",
    "coverage_state",
    "basis",
    "coverage_ratio",
    "required_evidence_coverage_ratio",
    "eligible_object_coverage_ratio",
    "eligible_evidence_class_coverage_ratio",
    "required_evidence_class_count",
    "observed_required_evidence_class_count",
)
_FINDINGS_DENOMINATOR_PROJECTION_FIELDS = (
    "registered_objects",
    "mapped_objects",
    "eligible_objects",
    "required_requirements",
    "required_evidence_classes",
    "observed_required_evidence_classes",
    "eligible_required_evidence_classes",
)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_REGISTRY_LIFECYCLES = {"REGISTERED", "CANONICALIZED", "VERIFIED", "PUBLISHED"}


class PTLEvidenceSourceUnavailable(RuntimeError):
    """Canonical UCS/Registry inputs cannot safely support this projection."""


class PTLEvidenceNotFound(LookupError):
    """The exact workspace-scoped public claim version is not addressable."""


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _clean_text(value: Any, *, limit: int = 240) -> str | None:
    if value is None or isinstance(value, (Mapping, list, tuple, set, bool)):
        return None
    if not isinstance(value, (str, int, float)) and not hasattr(value, "isoformat"):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    normalized = " ".join(str(value).split())
    return normalized[:limit] or None


def _finite_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _nonnegative_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _safe_denominators(value: Any) -> dict[str, int]:
    source = _mapping(value)
    allowed = {
        "registered_objects",
        "mapped_objects",
        "eligible_objects",
        "required_requirements",
        "required_evidence_classes",
        "observed_required_evidence_classes",
        "eligible_required_evidence_classes",
    }
    return {
        key: count
        for key in allowed
        if (count := _nonnegative_count(source.get(key))) is not None
    }


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except (TypeError, ValueError):
            return None
    return _clean_text(value, limit=80)


def _string_list(value: Any, *, max_items: int = 12) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        value = [value] if isinstance(value, str) else []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _clean_text(item, limit=100)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
        if len(result) >= max_items:
            break
    return result


def _candidate_registry_ids(observed_scope: Mapping[str, Any]) -> list[str]:
    """Read only canonical Registry reference candidates from the exact UCS snapshot."""
    raw = observed_scope.get("registry_evidence_ids")
    if not isinstance(raw, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        candidate = item.strip()
        if not candidate or len(candidate) > 256 or candidate in seen:
            continue
        seen.add(candidate)
        result.append(candidate)
    return result


def _safe_provenance(row: EvidenceRegistryModel) -> dict[str, Any]:
    provenance = _mapping(getattr(row, "provenance_payload", None))
    nested_metadata = _mapping(provenance.get("metadata"))
    source_engine = _clean_text(
        provenance.get("source_engine") or nested_metadata.get("source_engine"),
        limit=100,
    )
    acquisition_engines = _string_list(
        provenance.get("acquisition_engines") or nested_metadata.get("acquisition_engines"),
        max_items=8,
    )
    if source_engine and source_engine not in acquisition_engines:
        acquisition_engines.insert(0, source_engine)
    acquisition_methods = _string_list(
        provenance.get("acquisition_methods")
        or nested_metadata.get("acquisition_methods")
        or provenance.get("acquisition_method")
        or nested_metadata.get("acquisition_method"),
        max_items=8,
    )
    transformation = _mapping(
        provenance.get("transformation") or nested_metadata.get("transformation")
    )
    transformation_fields = {
        key: _clean_text(transformation.get(key), limit=100)
        for key in (
            "transformation_name",
            "transformation_version",
            "normalization_version",
            "canonicalization_version",
        )
        if _clean_text(transformation.get(key), limit=100)
    }
    provenance_status = _clean_text(
        provenance.get("status") or nested_metadata.get("status"), limit=64
    )
    provider_controlled = provenance.get("provider_controlled")
    if not isinstance(provider_controlled, bool):
        provider_controlled = nested_metadata.get("provider_controlled")
    if not isinstance(provider_controlled, bool):
        provider_controlled = None
    return {
        "status": provenance_status or "PARTIAL_OR_NOT_RECORDED",
        "acquisition_engines": acquisition_engines,
        "acquisition_methods": acquisition_methods,
        "transformation": transformation_fields,
        "transformation_status": (
            "RECORDED" if transformation_fields else "NOT_ESTABLISHED_IN_CANONICAL_PROVENANCE"
        ),
        # Different clocks remain separately labelled.
        "provenance_received_at": _iso(provenance.get("received_at")),
        "source_observed_at": _iso(provenance.get("observed_at") or nested_metadata.get("observed_at")),
        "provider_controlled": provider_controlled,
    }


def _safe_source_context(row: EvidenceRegistryModel) -> dict[str, Any]:
    return {
        "status": "EVIDENCE_REGISTRY_PROVIDER_ATTRIBUTION_ONLY",
        "provider_name": _clean_text(getattr(row, "provider_name", None)),
        "provider_platform": _clean_text(getattr(row, "provider_platform", None)),
        "authority": "EVIDENCE_REGISTRY_PROVIDER_ATTRIBUTION",
        "provider_source_context_detail": "NOT_JOINED_IN_THIS_PROJECTION",
    }


def _safe_integrity(row: EvidenceRegistryModel) -> dict[str, Any]:
    evidence_hash = _clean_text(getattr(row, "evidence_hash", None), limit=128)
    payload_hash = _clean_text(getattr(row, "payload_hash", None), limit=128)
    if evidence_hash and _SHA256_RE.fullmatch(evidence_hash):
        return {
            "reference_available": True,
            "reference_type": "EVIDENCE_CONTENT_FINGERPRINT",
            "algorithm": "SHA-256",
            "fingerprint_prefix": evidence_hash[:12].lower(),
            "full_reference_exposed": False,
            "semantic_limit": "A content fingerprint identifies the registered content representation; it does not establish issuer authenticity, evidence completeness, claim substantiation or factual truth.",
        }
    if payload_hash and _SHA256_RE.fullmatch(payload_hash):
        return {
            "reference_available": True,
            "reference_type": "REGISTERED_PAYLOAD_FINGERPRINT",
            "algorithm": "SHA-256",
            "fingerprint_prefix": payload_hash[:12].lower(),
            "full_reference_exposed": False,
            "semantic_limit": "A payload fingerprint supports integrity checking of the defined registered payload only; it does not establish issuer authenticity, evidence completeness, claim substantiation or factual truth.",
        }
    return {
        "reference_available": False,
        "reference_type": "NOT_AVAILABLE",
        "algorithm": None,
        "fingerprint_prefix": None,
        "full_reference_exposed": False,
        "semantic_limit": "No supported SHA-256 integrity reference was available in the canonical Registry fields inspected.",
    }


def _safe_registry_record(
    row: EvidenceRegistryModel,
    *,
    relationship_type: str,
) -> dict[str, Any]:
    lifecycle = str(getattr(row, "lifecycle", "UNKNOWN") or "UNKNOWN").strip().upper()
    evidence_version = getattr(row, "evidence_version", None)
    return {
        # Registry IDs, provider IDs, account IDs, native IDs, sync IDs and raw payloads are withheld.
        "evidence_type": _clean_text(getattr(row, "evidence_type", None), limit=80) or "UNCLASSIFIED",
        "registry_lifecycle": lifecycle,
        "registry_evidence_version": int(evidence_version) if evidence_version is not None else None,
        "relationship": {
            "type": relationship_type,
            "authority": "UCS_CLAIM_SNAPSHOT_OBSERVED_SCOPE",
            "interpretation": "This record was included in the claim version's observed evidence scope. This relationship alone does not state that the record proves, supports, causes or substantiates the claim.",
        },
        "source": _safe_source_context(row),
        "provenance": _safe_provenance(row),
        "integrity": _safe_integrity(row),
        "timestamps": {
            "registry_registered_at": _iso(getattr(row, "registered_at", None)),
        },
        "version_history": {
            "current_registry_version": int(evidence_version) if evidence_version is not None else None,
            "supersession_chain_status": "NOT_ESTABLISHED_BY_CANONICAL_REGISTRY_MODEL",
            "note": "The inspected canonical Registry record provides an evidence version number but no explicit predecessor/successor relation in this projection.",
        },
    }


@ptl_features_required('feature.public_trust.page.evidence_transparency_provenance.access', 'feature.public_trust.provenance.read')
def get_public_claim_evidence_transparency(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any]:
    """Build a bounded Level-1 summary for one exact LOCKED/PUBLIC UCS version."""
    if isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    if isinstance(claim_id, bool) or claim_id < 1:
        raise ValueError("claim_id must be positive.")
    if isinstance(version_number, bool) or version_number < 1:
        raise ValueError("version_number must be positive.")

    projection_started = perf_counter()
    claim_query_started = perf_counter()
    claim = (
        db.query(UCSClaim)
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.id == claim_id,
            UCSClaim.version_number == version_number,
        )
        .first()
    )
    print(
        "[PTL PERF]",
        {
            "stage": "evidence.claim_lookup",
            "elapsed_ms": round((perf_counter() - claim_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
        },
        flush=True,
    )
    if (
        claim is None
        or int(getattr(claim, "workspace_id", 0) or 0) != workspace_id
        or int(getattr(claim, "id", 0) or 0) != claim_id
        or int(getattr(claim, "version_number", 0) or 0) != version_number
        or str(getattr(claim, "lifecycle", "") or "").strip().upper() != "LOCKED"
        or str(getattr(claim, "visibility", "") or "").strip().upper() != "PUBLIC"
    ):
        raise PTLEvidenceNotFound("The exact workspace claim version is not available in the LOCKED/PUBLIC directory.")

    snapshot_query_started = perf_counter()
    bundle_json = UCSClaimSnapshotAvailable.bundle_json
    snapshot_columns = [
        UCSClaimSnapshotAvailable.workspace_id.label("workspace_id"),
        UCSClaimSnapshotAvailable.claim_id.label("claim_id"),
        UCSClaimSnapshotAvailable.version_number.label("version_number"),
        UCSClaimSnapshotAvailable.composite_snapshot_id.label("composite_snapshot_id"),
        UCSClaimSnapshotAvailable.generated_at.label("generated_at"),
        UCSClaimSnapshotAvailable.snapshot_revision_id.label("snapshot_revision_id"),
        UCSClaimSnapshotAvailable.source_relation.label("source_relation"),
        UCSClaimSnapshotAvailable.provenance_status.label("provenance_status"),
        UCSClaimSnapshotAvailable.is_current.label("is_current"),
    ]

    # Preserve the original source-fallback rule: observed_evidence_scope is
    # selected only when observed_scope is not a non-empty JSON object. The
    # presence predicate avoids transferring unrelated scope members (notably
    # the multi-megabyte timeline_events array).
    for scope_name in ("observed_scope", "observed_evidence_scope"):
        scope_json = bundle_json[scope_name]
        scope_is_nonempty_object = case(
            (
                func.jsonb_typeof(scope_json) == "object",
                scope_json != literal({}, type_=scope_json.type),
            ),
            else_=False,
        ).label(f"{scope_name}_is_nonempty")
        snapshot_columns.append(scope_is_nonempty_object)
        for field in _OBSERVED_SCOPE_PROJECTION_FIELDS:
            snapshot_columns.append(
                scope_json[field].label(f"{scope_name}_{field}")
            )

    findings_coverage = bundle_json["findings"]["coverage"]
    for field in _FINDINGS_COVERAGE_PROJECTION_FIELDS:
        snapshot_columns.append(
            findings_coverage[field].label(f"findings_coverage_{field}")
        )
    for field in _FINDINGS_DENOMINATOR_PROJECTION_FIELDS:
        snapshot_columns.append(
            findings_coverage["denominators"][field].label(
                f"findings_denominator_{field}"
            )
        )
    snapshot_columns.append(
        bundle_json["findings"]["freshness_status"].label(
            "findings_freshness_status"
        )
    )

    snapshot = (
        db.query(*snapshot_columns)
        .filter(
            UCSClaimSnapshotAvailable.workspace_id == workspace_id,
            UCSClaimSnapshotAvailable.claim_id == claim_id,
            UCSClaimSnapshotAvailable.version_number == version_number,
        )
        .first()
    )
    print(
        "[PTL PERF]",
        {
            "stage": "evidence.snapshot_projection",
            "elapsed_ms": round((perf_counter() - snapshot_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "projection_columns": len(snapshot_columns),
            "projected_scope_field_count": len(_OBSERVED_SCOPE_PROJECTION_FIELDS),
            "projected_coverage_field_count": (
                len(_FINDINGS_COVERAGE_PROJECTION_FIELDS)
                + len(_FINDINGS_DENOMINATOR_PROJECTION_FIELDS)
            ),
            "full_bundle_hydration": False,
            "full_member_hydration": False,
            "timeline_events_selected": False,
        },
        flush=True,
    )
    if (
        snapshot is None
        or int(getattr(snapshot, "workspace_id", 0) or 0) != workspace_id
        or int(getattr(snapshot, "claim_id", 0) or 0) != claim_id
        or int(getattr(snapshot, "version_number", 0) or 0) != version_number
    ):
        raise PTLEvidenceSourceUnavailable("The exact canonical UCS snapshot for this claim version is unavailable.")

    def _reconstruct_scope_projection(source_name: str) -> Mapping[str, Any]:
        if not bool(getattr(snapshot, f"{source_name}_is_nonempty", False)):
            return {}
        return {
            field: getattr(snapshot, f"{source_name}_{field}", None)
            for field in _OBSERVED_SCOPE_PROJECTION_FIELDS
        }

    observed_scope = _reconstruct_scope_projection("observed_scope")
    if not observed_scope:
        observed_scope = _reconstruct_scope_projection("observed_evidence_scope")
    raw_candidates = _candidate_registry_ids(observed_scope)
    scan_candidates = raw_candidates[:MAX_REFERENCE_CANDIDATES]
    truncated = len(raw_candidates) > len(scan_candidates)

    registry_by_id: dict[str, EvidenceRegistryModel] = {}
    registry_query_started = perf_counter()
    registry_query_count = 0
    registry_returned_rows = 0
    for offset in range(0, len(scan_candidates), REFERENCE_QUERY_CHUNK):
        chunk = scan_candidates[offset : offset + REFERENCE_QUERY_CHUNK]
        if not chunk:
            continue
        rows = (
            db.query(EvidenceRegistryModel)
            .filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.canonical_evidence_id.in_(chunk),
            )
            .all()
        )
        registry_query_count += 1
        registry_returned_rows += len(rows)
        for row in rows:
            canonical_id = _clean_text(getattr(row, "canonical_evidence_id", None), limit=256)
            if (
                canonical_id
                and canonical_id in chunk
                and int(getattr(row, "workspace_id", 0) or 0) == workspace_id
            ):
                registry_by_id[canonical_id] = row

    matched_count = len(registry_by_id)
    archived_count = sum(
        1 for row in registry_by_id.values()
        if str(getattr(row, "lifecycle", "") or "").strip().upper() == "ARCHIVED"
    )
    available_pairs_all = [
        (candidate, registry_by_id[candidate])
        for candidate in scan_candidates
        if candidate in registry_by_id
        and str(getattr(registry_by_id[candidate], "lifecycle", "") or "").strip().upper()
        in _ALLOWED_REGISTRY_LIFECYCLES
    ]
    available_pair_count = len(available_pairs_all)
    withheld_lifecycle_count = max(0, matched_count - archived_count - available_pair_count)
    available_pairs = available_pairs_all[:MAX_PROJECTED_RECORDS]
    response_truncated_count = max(0, available_pair_count - len(available_pairs))

    items = [
        _safe_registry_record(
            row,
            relationship_type="INCLUDED_IN_OBSERVED_EVIDENCE_SCOPE",
        )
        for _, row in available_pairs
    ]

    unmatched_count = max(0, len(scan_candidates) - matched_count)
    if not raw_candidates:
        resolution_state = "NO_REGISTRY_REFERENCES_IN_CANONICAL_OBSERVED_SCOPE"
    elif truncated or unmatched_count or archived_count or withheld_lifecycle_count or response_truncated_count:
        resolution_state = "PARTIAL_RESOLUTION"
    else:
        resolution_state = "RESOLVED"

    print(
        "[PTL PERF]",
        {
            "stage": "evidence.registry_lookup",
            "elapsed_ms": round((perf_counter() - registry_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "candidate_count": len(scan_candidates),
            "query_count": registry_query_count,
            "returned_rows": registry_returned_rows,
        },
        flush=True,
    )

    observed_period = {
        "period_start": _iso(observed_scope.get("period_start")),
        "period_end": _iso(observed_scope.get("period_end")),
        "basis": "CANONICAL_UCS_OBSERVED_EVIDENCE_SCOPE",
        "not_claim_declared_scope": True,
        "timezone_state": _clean_text(observed_scope.get("period_timezone_state"), limit=80),
    }

    coverage = {
        field: getattr(snapshot, f"findings_coverage_{field}", None)
        for field in _FINDINGS_COVERAGE_PROJECTION_FIELDS
    }
    coverage["denominators"] = {
        field: getattr(snapshot, f"findings_denominator_{field}", None)
        for field in _FINDINGS_DENOMINATOR_PROJECTION_FIELDS
    }
    coverage_payload = {
        "assessment_state": _clean_text(
            coverage.get("state") or coverage.get("status") or coverage.get("coverage_state"),
            limit=64,
        ) or "NOT_CLASSIFIED_BY_PTL",
        "authority": "CANONICAL_UCS_SNAPSHOT",
        "basis": _clean_text(coverage.get("basis"), limit=160),
        "coverage_ratio": _finite_number(coverage.get("coverage_ratio")),
        "required_evidence_coverage_ratio": _finite_number(coverage.get("required_evidence_coverage_ratio")),
        "eligible_object_coverage_ratio": _finite_number(coverage.get("eligible_object_coverage_ratio")),
        "eligible_evidence_class_coverage_ratio": _finite_number(coverage.get("eligible_evidence_class_coverage_ratio")),
        "required_evidence_class_count": _nonnegative_count(coverage.get("required_evidence_class_count")),
        "observed_required_evidence_class_count": _nonnegative_count(coverage.get("observed_required_evidence_class_count")),
        "denominators": _safe_denominators(coverage.get("denominators")),
        "ptl_reassessment_performed": False,
        "interpretation": "Canonical upstream values are reproduced where present. PTL does not convert record existence or ratios into a coverage state and does not infer claim sufficiency.",
    }
    if not any(
        value is not None
        for key, value in coverage_payload.items()
        if key not in {"authority", "ptl_reassessment_performed", "interpretation", "assessment_state"}
        and value not in (None, {})
    ):
        coverage_payload["assessment_state"] = "NOT_ASSESSED"

    freshness_value = _clean_text(getattr(snapshot, "findings_freshness_status", None), limit=80)
    result = {
        "claim": {
            "claim_id": int(claim_id),
            "claim_number": int(getattr(claim, "claim_number", 0) or 0) or None,
            "name": _clean_text(getattr(claim, "name", None)),
            "claim_type": _clean_text(getattr(claim, "claim_type", None), limit=64),
            "version": int(version_number),
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "authority": "CLAIM_OPERATIONS_UCS",
        },
        "canonical_snapshot": {
            "snapshot_id": _clean_text(getattr(snapshot, "composite_snapshot_id", None), limit=255),
            "generated_at": _iso(getattr(snapshot, "generated_at", None)),
            "snapshot_revision_id": _clean_text(getattr(snapshot, "snapshot_revision_id", None), limit=36),
            "source_relation": _clean_text(getattr(snapshot, "source_relation", None), limit=16),
            "provenance_status": _clean_text(getattr(snapshot, "provenance_status", None), limit=64),
            "is_current": bool(getattr(snapshot, "is_current", False)),
        },
        "disclosure": {
            "level": "LEVEL_1_PUBLIC_EVIDENCE_SUMMARY_PREVIEW",
            "status": "INTERNAL_PREVIEW_NOT_APPROVED_FOR_EXTERNAL_DISCLOSURE",
            "external_access_enabled": False,
            "raw_evidence_included": False,
            "level_2_authorized_inspection": "NOT_ENABLED_PENDING_PUBLICATION_AND_GRANT_GOVERNANCE",
            "level_3_restricted_source_inspection": "NOT_ENABLED_PENDING_RESOURCE_AND_PURPOSE_AUTHORIZATION",
        },
        "source_context": {
            "evidence_reference_candidates": len(raw_candidates),
            "references_scanned": len(scan_candidates),
            "canonical_registry_records_matched": matched_count,
            "records_projected": len(items),
            "archived_records_withheld": archived_count,
            "other_lifecycle_records_withheld": withheld_lifecycle_count,
            "unprojected_records_due_to_response_limit": response_truncated_count,
            "unmatched_reference_candidates": unmatched_count if not truncated else None,
            "unscanned_reference_candidates": max(0, len(raw_candidates) - len(scan_candidates)),
            "resolution_state": resolution_state,
            "identifier_disclosure": "CANONICAL_REGISTRY_IDS_AND_PROVIDER_NATIVE_IDS_WITHHELD",
            "raw_payload_disclosure": "NOT_INCLUDED",
        },
        "observed_evidence_scope": {
            "period": observed_period,
            "evidence_types": _string_list(observed_scope.get("evidence_types"), max_items=30),
            "evidence_count_reported_by_ucs": _nonnegative_count(observed_scope.get("evidence_count")),
            "source_count_reported_by_ucs": _nonnegative_count(observed_scope.get("source_count")),
            "resolution_status_reported_by_ucs": _clean_text(observed_scope.get("resolution_status"), limit=64),
            "generated_at": _iso(observed_scope.get("generated_at")),
            "semantics": "Observed registered evidence scope from the exact UCS claim-version snapshot; it is not a substitute for the full declared claim scope.",
        },
        "coverage": coverage_payload,
        "freshness": {
            "status": freshness_value or "NOT_ASSESSED_BY_CANONICAL_UPSTREAM",
            "authority": "CANONICAL_UCS_SNAPSHOT" if freshness_value else "NOT_ESTABLISHED",
            "last_registry_registered_at": max(
                (item["timestamps"]["registry_registered_at"] for item in items if item["timestamps"]["registry_registered_at"]),
                default=None,
            ),
            "no_client_side_freshness_calculation": True,
        },
        "evidence_relationships": {
            "items": items,
            "relationship_semantics": "Observed-scope membership only. No SUPPORTS, LIMITS, DERIVES_FROM, SUPERSEDES or CONFLICTS relationship is inferred unless an authoritative relation is separately supplied by its canonical owner.",
        },
        "version_history": {
            "evidence_record_versions_shown": True,
            "supersession_relationships": "NOT_ESTABLISHED_BY_CANONICAL_REGISTRY_MODEL",
            "historical_reconstruction": "The exact UCS claim snapshot and each returned Registry evidence version are identified. A complete source predecessor/successor chain is not asserted where the Registry source contract does not provide it.",
        },
        "limitations": [
            "This is a workspace-internal disclosure preview, not a PTL publication or external share.",
            "Registry references that do not resolve to a canonical evidence ID may be legacy or noncanonical references; they are not proof that evidence is absent.",
            "Coverage and freshness are reproduced only from explicit canonical upstream fields. PTL does not infer completeness, claim sufficiency or a verified zero from evidence counts.",
            "A Registry lifecycle state or integrity fingerprint does not establish source authenticity, claim substantiation or factual truth.",
            "Raw evidence, source-native identifiers, broker/account identifiers, synchronization identifiers and unrestricted metadata are withheld.",
        ],
        "source_authority": {
            "claim_identity_and_lifecycle": "CLAIM_OPERATIONS_UCS",
            "claim_version_snapshot": "UCS_CLAIM_SNAPSHOT",
            "canonical_evidence_identity_and_lifecycle": "EVIDENCE_REGISTRY",
            "provider_source_context": "NOT_RESOLVED_IN_THIS_PROJECTION",
            "coverage_assessment": "CANONICAL_UCS_SNAPSHOT_WHERE_PRESENT",
        },
        "ptl_publication_created": False,
        "external_access_enabled": False,
    }
    print(
        "[PTL PERF]",
        {
            "stage": "evidence.total",
            "elapsed_ms": round((perf_counter() - projection_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "candidate_count": len(raw_candidates),
            "scanned_candidate_count": len(scan_candidates),
            "projected_record_count": len(items),
        },
        flush=True,
    )
    return result


__all__ = [
    "PTLEvidenceNotFound",
    "PTLEvidenceSourceUnavailable",
    "get_public_claim_evidence_transparency",
]
