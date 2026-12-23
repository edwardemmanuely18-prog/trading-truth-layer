from __future__ import annotations

"""Read-only PTL directory for canonical public UCS claim records.

PTL does not create a second claim or TVS authority. This service consumes
workspace-scoped, LOCKED/PUBLIC UCS claim metadata and bounded projections from
the exact canonical snapshot version. It does not hydrate the full UCS bundle
for every directory row. The detailed public-verification endpoint remains the
owner of full verification-record assembly.
"""

from time import perf_counter
from typing import Any, Mapping

from app.services.public_trust_layer_v2.commercial_entitlements import ptl_features_required
from sqlalchemy import and_, case, cast, func, String, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable, UCSClaimSnapshotCurrent
from app.services.claim_operations_v2 import ClaimOperationsService
from app.services.claim_operations_v2.public_verification import PublicClaimVerificationService
from app.services.claim_operations_v2.models import ClaimType, PILLAR_DEFINITIONS
from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
    cei_summary_sql_columns,
    summary_from_values,
    project_claim_cei_detail,
    SUMMARY_VALUE_LABELS,
    cei_snapshot_identity_sql_matches,
)


class PTLClaimSourceUnavailable(RuntimeError):
    """Canonical UCS/TVS source could not provide a safe public projection."""


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _first_value(source: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = source.get(key)
        if value is not None:
            return value
    return None


def _safe_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        text = str(value).strip()
        return [text] if text else []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None and str(item).strip()]
    return []


def _snapshot_verification_projections(
    db: Session,
    *,
    workspace_id: int,
    claim_versions: tuple[tuple[int, int], ...],
) -> dict[tuple[int, int], Mapping[str, Any]]:
    """Compatibility projection retained for PTL artifact assembly.

    ArtifactService uses this established internal contract to obtain the
    exact workspace-scoped verification subdocument, composite snapshot ID,
    and snapshot generation time. Keep this narrow reader separate from the
    optimized Public Claims directory projection: restoring it preserves the
    artifact assembly import and behavior without reintroducing per-claim full
    snapshot hydration into the directory listing path.
    """
    if not claim_versions:
        return {}

    rows = (
        db.query(
            UCSClaimSnapshotAvailable.claim_id,
            UCSClaimSnapshotAvailable.version_number,
            UCSClaimSnapshotAvailable.composite_snapshot_id,
            UCSClaimSnapshotAvailable.generated_at,
            UCSClaimSnapshotAvailable.bundle_json["verification"].label("verification"),
            UCSClaimSnapshotAvailable.snapshot_revision_id,
            UCSClaimSnapshotAvailable.source_relation,
            UCSClaimSnapshotAvailable.provenance_status,
            UCSClaimSnapshotAvailable.is_current,
            UCSClaimSnapshotAvailable.source_claim_hash,
        )
        .filter(
            UCSClaimSnapshotAvailable.workspace_id == workspace_id,
            tuple_(
                UCSClaimSnapshotAvailable.claim_id,
                UCSClaimSnapshotAvailable.version_number,
            ).in_(claim_versions),
        )
        .all()
    )

    result: dict[tuple[int, int], Mapping[str, Any]] = {}
    for row in rows:
        claim_id = int(row[0])
        version_number = int(row[1])
        verification = _mapping(row[4])
        result[(claim_id, version_number)] = {
            "verification": dict(verification),
            "composite_snapshot_id": _clean_text(row[2]),
            "snapshot_generated_at": (
                row[3].isoformat()
                if hasattr(row[3], "isoformat")
                else _clean_text(row[3])
            ),
            "snapshot_revision_id": _clean_text(row[5]),
            "source_relation": _clean_text(row[6]),
            "provenance_status": _clean_text(row[7]),
            "is_current": bool(row[8]),
            "source_claim_hash": _clean_text(row[9]),
        }
    return result


def _snapshot_public_claim_projections(
    db: Session,
    *,
    workspace_id: int,
    claim_versions: tuple[tuple[int, int], ...],
) -> dict[tuple[int, int], Mapping[str, Any]]:
    """Read the compact exact-version PTL projection in one workspace-scoped query.

    The directory projection is a separately persisted bounded read model. It
    carries only verification/evidence inputs and the observed-scope fields
    surfaced by PTL. Lifecycle timestamps are joined from the canonical UCS
    claim row. This directory path never selects or hydrates bundle_json.
    """
    if not claim_versions:
        return {}

    started = perf_counter()
    directory_projection_expression = (
        UCSClaimSnapshotAvailable.public_claim_directory_projection_json
    )
    cei_summary_columns = cei_summary_sql_columns(UCSClaimSnapshotCurrent)

    rows = (
        db.query(
            UCSClaim.id,
            UCSClaim.version_number,
            UCSClaim.canonical_json["specification"]["identity"]["workspace_id"].astext.label("canonical_workspace_id"),
            UCSClaim.canonical_json["specification"]["identity"]["claim_id"].astext.label("canonical_claim_id"),
            UCSClaim.canonical_json["specification"]["identity"]["version_number"].astext.label("canonical_version_number"),
            UCSClaim.canonical_json["lifecycle"]["lifecycle"].astext.label("canonical_lifecycle"),
            UCSClaim.canonical_json["lifecycle"]["visibility"].astext.label("canonical_visibility"),
            UCSClaim.canonical_json["verified_at"].astext.label("canonical_verified_at"),
            UCSClaim.canonical_json["published_at"].astext.label("canonical_published_at"),
            UCSClaim.canonical_json["locked_at"].astext.label("canonical_locked_at"),
            UCSClaim.canonical_json["specification"]["name"].astext.label("canonical_name"),
            UCSClaim.canonical_json["specification"]["claim_type"].astext.label("canonical_claim_type"),
            UCSClaim.canonical_json["specification"]["purpose"].astext.label("canonical_purpose"),
            UCSClaim.canonical_json["specification"]["institutional_question"].astext.label("canonical_institutional_question"),
            UCSClaimSnapshotAvailable.composite_snapshot_id,
            UCSClaimSnapshotAvailable.generated_at,
            directory_projection_expression.label("public_claim_directory_projection"),
            UCSClaimSnapshotAvailable.snapshot_revision_id,
            UCSClaimSnapshotAvailable.source_relation,
            UCSClaimSnapshotAvailable.provenance_status,
            UCSClaimSnapshotAvailable.is_current,
            UCSClaimSnapshotAvailable.source_claim_hash,
            UCSClaimSnapshotCurrent.snapshot_revision_id,
            UCSClaimSnapshotCurrent.composite_snapshot_id,
            UCSClaimSnapshotCurrent.source_claim_hash,
            UCSClaimSnapshotCurrent.generated_at,
            UCSClaimSnapshotCurrent.provenance_status,
            *cei_summary_columns,
            UCSClaim.claim_hash.label("canonical_claim_hash"),
        )
        .outerjoin(
            UCSClaimSnapshotAvailable,
            and_(
                UCSClaimSnapshotAvailable.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshotAvailable.claim_id == UCSClaim.id,
                UCSClaimSnapshotAvailable.version_number == UCSClaim.version_number,
            ),
        )
        .outerjoin(
            UCSClaimSnapshotCurrent,
            and_(
                UCSClaimSnapshotCurrent.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshotCurrent.claim_id == UCSClaim.id,
                UCSClaimSnapshotCurrent.version_number == UCSClaim.version_number,
            ),
        )
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.lifecycle == "LOCKED",
            UCSClaim.visibility == "PUBLIC",
            tuple_(UCSClaim.id, UCSClaim.version_number).in_(claim_versions),
        )
        .all()
    )

    result: dict[tuple[int, int], Mapping[str, Any]] = {}
    for row in rows:
        key = (int(row[0]), int(row[1]))
        try:
            canonical_identity = tuple(int(row[index] or 0) for index in (2, 3, 4))
        except (TypeError, ValueError) as exc:
            raise PTLClaimSourceUnavailable(
                "The canonical UCS claim identity projection is incomplete."
            ) from exc
        if canonical_identity != (workspace_id, key[0], key[1]):
            raise PTLClaimSourceUnavailable(
                "The canonical UCS claim identity does not match the workspace claim version."
            )

        directory_projection = _mapping(row[16])
        if row[14] is not None:
            try:
                projection_identity = (
                    int(directory_projection.get("workspace_id") or 0),
                    int(directory_projection.get("claim_id") or 0),
                    int(directory_projection.get("version_number") or 0),
                )
                projection_version = int(
                    directory_projection.get("projection_version") or 0
                )
            except (TypeError, ValueError) as exc:
                raise PTLClaimSourceUnavailable(
                    "The canonical PTL directory projection identity is invalid."
                ) from exc
            if not directory_projection or projection_identity != (
                workspace_id,
                key[0],
                key[1],
            ):
                raise PTLClaimSourceUnavailable(
                    "The canonical PTL directory projection does not match the exact workspace claim version."
                )
            if projection_version not in {1, 2}:
                raise PTLClaimSourceUnavailable(
                    "The canonical PTL directory projection version is unsupported."
                )
            if _clean_text(directory_projection.get("composite_snapshot_id")) != _clean_text(row[14]):
                raise PTLClaimSourceUnavailable(
                    "The canonical PTL directory projection snapshot identity does not match UCS."
                )
            for component_name in ("verification", "evidence", "observed_scope"):
                if not isinstance(directory_projection.get(component_name), Mapping):
                    raise PTLClaimSourceUnavailable(
                        f"The canonical PTL directory projection {component_name} component is invalid."
                    )
            projected_certificate_id = _clean_text(
                directory_projection.get("certificate_id")
            )
            nested_certificate_id = _clean_text(
                _mapping(directory_projection.get("verification")).get("certificate_id")
            )
            if projected_certificate_id != nested_certificate_id:
                raise PTLClaimSourceUnavailable(
                    "The PTL directory projection certificate identity does not match the canonical snapshot and is internally inconsistent."
                )

        # Production query returns the five current-snapshot identity fields and
        # scalar CEI JSON paths. Short rows are supported only by older focused
        # test fixtures; they fail closed to NO_CURRENT_HASH_MATCH.
        if len(row) >= 28 + len(SUMMARY_VALUE_LABELS):
            cei_values = {label: row[27 + index] for index, label in enumerate(SUMMARY_VALUE_LABELS)}
            cei_summary = summary_from_values(
                workspace_id=workspace_id,
                claim_id=key[0],
                version_number=key[1],
                snapshot_revision_id=row[22],
                composite_snapshot_id=row[23],
                source_claim_hash=row[24],
                canonical_claim_hash=row[27 + len(SUMMARY_VALUE_LABELS)],
                canonical_claim_type=row[11],
                generated_at=row[25],
                provenance_status=row[26],
                values=cei_values,
            )
        else:
            cei_summary = summary_from_values(
                workspace_id=workspace_id,
                claim_id=key[0],
                version_number=key[1],
            )

        result[key] = {
            "canonical_workspace_id": _clean_text(row[2]),
            "canonical_claim_id": _clean_text(row[3]),
            "canonical_version_number": _clean_text(row[4]),
            "canonical_lifecycle": _clean_text(row[5]),
            "canonical_visibility": _clean_text(row[6]),
            "verified_at": _clean_text(row[7]),
            "published_at": _clean_text(row[8]),
            "locked_at": _clean_text(row[9]),
            "canonical_name": _clean_text(row[10]),
            "canonical_claim_type": _clean_text(row[11]),
            "canonical_purpose": _clean_text(row[12]),
            "canonical_institutional_question": _clean_text(row[13]),
            "composite_snapshot_id": _clean_text(row[14]),
            "snapshot_generated_at": (row[15].isoformat() if hasattr(row[15], "isoformat") else _clean_text(row[15])),
            "snapshot_revision_id": _clean_text(row[17]),
            "source_relation": _clean_text(row[18]),
            "provenance_status": _clean_text(row[19]),
            "is_current": bool(row[20]),
            "source_claim_hash": _clean_text(row[21]),
            # Keep the UCS current-snapshot identity separately from the
            # available-revision row so downstream TVS availability can prove
            # that both records identify the same current immutable snapshot.
            "current_snapshot_revision_id": _clean_text(row[22]),
            "current_composite_snapshot_id": _clean_text(row[23]),
            "current_source_claim_hash": _clean_text(row[24]),
            "current_snapshot_generated_at": (
                row[25].isoformat()
                if hasattr(row[25], "isoformat")
                else _clean_text(row[25])
            ),
            "current_provenance_status": _clean_text(row[26]),
            "verification": dict(_mapping(directory_projection.get("verification"))),
            "certificate_id": _clean_text(directory_projection.get("certificate_id")),
            "evidence": dict(_mapping(directory_projection.get("evidence"))),
            "observed_scope": dict(_mapping(directory_projection.get("observed_scope"))),
            "claim_evidence_intelligence": cei_summary,
        }

    elapsed = perf_counter() - started
    if elapsed >= 0.1:
        print(
            "[PTL DEBUG][PUBLIC_CLAIMS][SNAPSHOT_PROJECTION]",
            {
                "workspace_id": workspace_id,
                "requested_versions": len(claim_versions),
                "returned_versions": len(result),
                "claim_lifecycle_join": True,
                "full_bundle_hydration": False,
                "elapsed_seconds": round(elapsed, 6),
            },
            flush=True,
        )
    return result


def _locate_public_verification_records(
    db: Session,
    *,
    certificate_ids: tuple[str, ...],
) -> tuple[dict[str, tuple[int, int, int] | None], frozenset[str]]:
    """Batch-resolve the canonical public-verification locator for certificate IDs.

    This mirrors the canonical verifier's global certificate locator ordering
    (highest version first) in one query, rather than issuing a locator query and
    a full ``PublicClaimVerificationService.resolve`` call for each claim.
    Duplicate top-version locators are marked ambiguous and fail closed.
    """
    unique_ids = tuple(sorted({value.strip() for value in certificate_ids if value and value.strip()}))
    if not unique_ids:
        return {}, frozenset()

    started = perf_counter()
    certificate_expression = (
        UCSClaimSnapshotAvailable.public_claim_directory_projection_json["certificate_id"].as_string()
    )
    rows = (
        db.query(
            certificate_expression.label("certificate_id"),
            UCSClaimSnapshotAvailable.workspace_id,
            UCSClaimSnapshotAvailable.claim_id,
            UCSClaimSnapshotAvailable.version_number,
        )
        .filter(certificate_expression.in_(unique_ids))
        .order_by(UCSClaimSnapshotAvailable.version_number.desc())
        .all()
    )

    located: dict[str, tuple[int, int, int] | None] = {}
    top_versions: dict[str, int] = {}
    ambiguous: set[str] = set()
    for row in rows:
        certificate_id = _clean_text(row[0])
        if not certificate_id:
            continue
        identity = (int(row[1]), int(row[2]), int(row[3]))
        if certificate_id not in located:
            located[certificate_id] = identity
            top_versions[certificate_id] = identity[2]
            continue
        if identity[2] == top_versions[certificate_id] and located[certificate_id] != identity:
            ambiguous.add(certificate_id)
            located[certificate_id] = None

    elapsed = perf_counter() - started
    if elapsed >= 0.1:
        print(
            "[PTL DEBUG][PUBLIC_CLAIMS][LOCATOR_BATCH]",
            {
                "requested_certificates": len(unique_ids),
                "locator_rows": len(rows),
                "ambiguous_certificates": len(ambiguous),
                "elapsed_seconds": round(elapsed, 6),
            },
            flush=True,
        )
    return located, frozenset(ambiguous)


def _evidence_basis_projection(snapshot_projection: Mapping[str, Any]) -> dict[str, Any]:
    """Project the canonical EvidenceStateSummary without loading Registry rows.

    Reuse the existing UCS evidence snapshot adapter so legacy evidence-profile
    aliases, canonical evidence-type normalization, and coverage fallbacks keep
    exactly the same semantics as the detailed verifier.
    """
    evidence = _mapping(snapshot_projection.get("evidence"))

    # The compact directory projection stores the six summary values directly.
    # Preserve explicit zero, but do not turn absent/null values into zero: a
    # missing source value is NOT_SUPPLIED, not proof that the Registry count is
    # zero. Older nested evidence envelopes continue through the canonical UCS
    # adapter below.
    compact_fields = (
        "evidence_count",
        "evidence_type_count",
        "source_count",
        "coverage_ratio",
        "required_evidence_coverage_ratio",
        "evidence_quality",
    )
    has_nested_profile = any(
        key in evidence for key in ("evidence_profile", "evidenceProfile", "profile")
    )
    has_compact_fields = any(key in evidence for key in compact_fields)
    if not evidence:
        return {
            "evidence_count": None,
            "evidence_type_count": None,
            "source_count": None,
            "coverage_ratio": None,
            "required_coverage_ratio": None,
            "quality": None,
        }
    if has_compact_fields and not has_nested_profile:
        def optional_count(value: Any) -> int | None:
            if value is None:
                return None
            if isinstance(value, bool):
                raise PTLClaimSourceUnavailable(
                    "The canonical evidence summary contains an invalid count."
                )
            try:
                count = int(value)
            except (TypeError, ValueError) as exc:
                raise PTLClaimSourceUnavailable(
                    "The canonical evidence summary contains an invalid count."
                ) from exc
            if count < 0:
                raise PTLClaimSourceUnavailable(
                    "The canonical evidence summary contains a negative count."
                )
            return count

        return {
            "evidence_count": optional_count(evidence.get("evidence_count")),
            "evidence_type_count": optional_count(evidence.get("evidence_type_count")),
            "source_count": optional_count(evidence.get("source_count")),
            "coverage_ratio": evidence.get("coverage_ratio"),
            "required_coverage_ratio": evidence.get("required_evidence_coverage_ratio"),
            "quality": _clean_text(evidence.get("evidence_quality")),
        }

    summary = ClaimOperationsService._adapt_registry_snapshot(evidence)
    try:
        evidence_count = int(summary.evidence_count or 0)
        evidence_type_count = int(summary.evidence_type_count or 0)
        source_count = int(summary.source_count or 0)
    except (TypeError, ValueError) as exc:
        raise PTLClaimSourceUnavailable(
            "The canonical evidence summary contains an invalid count."
        ) from exc

    return {
        "evidence_count": evidence_count,
        "evidence_type_count": evidence_type_count,
        "source_count": source_count,
        "coverage_ratio": summary.coverage_ratio,
        "required_coverage_ratio": summary.required_evidence_coverage_ratio,
        "quality": _clean_text(summary.evidence_quality),
    }


def _normalize_verification_projection(
    verification_projection: Mapping[str, Any],
) -> dict[str, Any]:
    """Adapt the projected TVS document through UCS's canonical read adapter.

    The stored TVS subdocument has existed in both canonical
    VerificationStateSummary form and raw TVS certificate form. Reuse the
    same UCS adapter used by full snapshot assembly so nested result/metadata
    fields, maxima, timestamps, notes and limitations retain their canonical
    semantics without hydrating the complete bundle.
    """
    raw = dict(verification_projection)

    # Preserve compatibility with the compact PTL projection aliases while
    # feeding the established canonical UCS adapter. Do not calculate or
    # substitute any TVS value.
    aliases = {
        "state": "verification_state",
        "band": "verification_band",
        "score": "verification_score",
        "maximum": "verification_maximum",
    }
    for source, target in aliases.items():
        if raw.get(target) is None and raw.get(source) is not None:
            raw[target] = raw[source]

    summary = ClaimOperationsService._adapt_tvs_certificate(raw)
    return {
        "certificate_id": _clean_text(summary.certificate_id),
        "state": _clean_text(summary.verification_state),
        "band": _clean_text(summary.verification_band),
        "score": summary.verification_score,
        "maximum": summary.verification_maximum,
        "version": _clean_text(summary.version),
        "generated_at": summary.generated_at,
        "limitations": _safe_values(summary.limitations),
        "notes": _safe_values(summary.notes),
    }


def _optional_pillar_number(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 12 else None


def _portfolio_summary(db: Session, *, workspace_id: int) -> dict[str, Any]:
    """Aggregate eligible LOCKED/PUBLIC claim versions and current CEI availability by pillar."""
    cei_root = UCSClaimSnapshotCurrent.bundle_json["claim_intelligence"]["claim_evidence_intelligence"]
    cei_schema_expression = cei_root["schema_version"].as_string()
    cei_claim_id_expression = cei_root["claim"]["claim_id"].as_string()
    cei_version_expression = cei_root["claim"]["version_number"].as_string()
    cei_claim_type_expression = cei_root["claim"]["claim_type"].as_string()
    cei_snapshot_expression = cei_root["composite_snapshot_id"].as_string()
    valid_cei_expression = case((
        and_(
            cei_schema_expression == "1.8.0",
            cei_claim_id_expression == cast(UCSClaim.id, String),
            cei_version_expression == cast(UCSClaim.version_number, String),
            cei_claim_type_expression == UCSClaim.claim_type,
            cei_snapshot_identity_sql_matches(
                cei_snapshot_id_expression=cei_snapshot_expression,
                revision_composite_snapshot_id_expression=UCSClaimSnapshotCurrent.composite_snapshot_id,
                claim_id_expression=UCSClaim.id,
                version_number_expression=UCSClaim.version_number,
            ),
            UCSClaimSnapshotCurrent.snapshot_revision_id.isnot(None),
            UCSClaimSnapshotCurrent.provenance_status == "CURRENT_HASH_MATCH",
            func.lower(UCSClaimSnapshotCurrent.source_claim_hash) == func.lower(UCSClaim.claim_hash),
            func.length(UCSClaimSnapshotCurrent.source_claim_hash) == 64,
            UCSClaimSnapshotCurrent.source_claim_hash.op("~")(r"^[0-9a-fA-F]{64}$"),
        ),
        1,
    ), else_=None)
    rows = (
        db.query(
            UCSClaim.pillar_number,
            func.count(UCSClaim.id),
            func.count(UCSClaimSnapshotCurrent.snapshot_revision_id),
            func.count(valid_cei_expression),
        )
        .outerjoin(
            UCSClaimSnapshotCurrent,
            and_(
                UCSClaimSnapshotCurrent.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshotCurrent.claim_id == UCSClaim.id,
                UCSClaimSnapshotCurrent.version_number == UCSClaim.version_number,
            ),
        )
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.lifecycle == "LOCKED",
            UCSClaim.visibility == "PUBLIC",
            UCSClaim.pillar_number >= 1,
            UCSClaim.pillar_number <= 12,
        )
        .group_by(UCSClaim.pillar_number)
        .all()
    )
    grouped = {int(row[0]): (int(row[1] or 0), int(row[2] or 0), int(row[3] or 0)) for row in rows}
    definitions = {int(item.number): item for item in PILLAR_DEFINITIONS.values()}
    pillars = []
    for number in range(1, 13):
        definition = definitions.get(number)
        versions, current_snapshots, current_cei = grouped.get(number, (0, 0, 0))
        pillars.append({
            "pillar_number": number,
            "title": str(getattr(definition, "title", f"Pillar {number}")),
            "role": "CROSS_PILLAR_SYNTHESIS" if number == 12 else "DOMAIN_PILLAR",
            "eligible_claim_version_count": versions,
            "current_hash_matched_snapshot_count": current_snapshots,
            "current_cei_projection_count": current_cei,
        })
    return {
        "scope": "WORKSPACE_LOCKED_PUBLIC_CLAIM_VERSIONS",
        "eligible_claim_version_count": sum(item[0] for item in grouped.values()),
        "current_hash_matched_snapshot_count": sum(item[1] for item in grouped.values()),
        "current_cei_projection_count": sum(item[2] for item in grouped.values()),
        "represented_pillar_count": sum(1 for item in pillars if item["eligible_claim_version_count"] > 0),
        "pillars": pillars,
        "authority": "CLAIM_OPERATIONS_UCS_AND_CURRENT_HASH_MATCHED_UCS_SNAPSHOT",
        "notice": "Counts are workspace-wide eligible claim versions, not institution-specific totals. CEI projections count only current hash-matched snapshot materializations; no verification or sufficiency score is inferred.",
    }


def _project_public_claim(
    *,
    library_claim: Mapping[str, Any],
    snapshot_projection: Mapping[str, Any] | None,
    workspace_id: int,
    verification_locators: Mapping[str, tuple[int, int, int] | None],
    ambiguous_locator_ids: frozenset[str],
) -> dict[str, Any]:
    claim_id = int(library_claim.get("id") or 0)
    version_number = int(library_claim.get("version_number") or 0)
    if claim_id < 1 or version_number < 1:
        raise PTLClaimSourceUnavailable("The canonical claim identity is incomplete.")

    lifecycle_status = str(library_claim.get("lifecycle") or "").strip().upper()
    visibility_status = str(library_claim.get("visibility") or "").strip().upper()
    if lifecycle_status != "LOCKED" or visibility_status != "PUBLIC":
        raise PTLClaimSourceUnavailable(
            "The upstream Claim Operations library returned a claim outside the LOCKED/PUBLIC filter."
        )

    projection = _mapping(snapshot_projection)
    if projection:
        try:
            canonical_identity = (
                int(projection.get("canonical_workspace_id") or 0),
                int(projection.get("canonical_claim_id") or 0),
                int(projection.get("canonical_version_number") or 0),
            )
        except (TypeError, ValueError) as exc:
            raise PTLClaimSourceUnavailable(
                "The canonical UCS claim identity projection is incomplete."
            ) from exc
        if canonical_identity != (workspace_id, claim_id, version_number):
            raise PTLClaimSourceUnavailable(
                "The canonical UCS claim identity does not match the workspace claim version."
            )
        if (
            projection.get("canonical_lifecycle") != "LOCKED"
            or str(projection.get("canonical_visibility") or "").strip().upper() != "PUBLIC"
        ):
            raise PTLClaimSourceUnavailable(
                "The canonical UCS claim version is not LOCKED and PUBLIC."
            )

    raw_verification = _mapping(projection.get("verification"))
    verification_projection = _normalize_verification_projection(raw_verification)
    certificate_id = _clean_text(projection.get("certificate_id"))
    projected_certificate_id = _clean_text(verification_projection.get("certificate_id"))
    if certificate_id and projected_certificate_id != certificate_id:
        raise PTLClaimSourceUnavailable(
            "The compact TVS projection certificate identity does not match the canonical snapshot."
        )
    canonical_record_available = False

    if certificate_id:
        if certificate_id in ambiguous_locator_ids:
            raise PTLClaimSourceUnavailable(
                "The canonical verification certificate locator is ambiguous across claim versions."
            )
        located = verification_locators.get(certificate_id)
        if located is not None:
            expected = (workspace_id, claim_id, version_number)
            if tuple(int(value) for value in located) != expected:
                raise PTLClaimSourceUnavailable(
                    "The canonical verification locator resolves outside the exact workspace claim version."
                )
            canonical_record_available = True

    public_path = (
        PublicClaimVerificationService.build_verification_path(certificate_id)
        if canonical_record_available and certificate_id
        else None
    )

    observed_scope = _mapping(projection.get("observed_scope")) if canonical_record_available else {}
    evidence_basis = _evidence_basis_projection(projection) if canonical_record_available else {}

    return {
        "public_record_id": certificate_id,
        "public_record_status": (
            "CANONICAL_PUBLIC_VERIFICATION_AVAILABLE"
            if canonical_record_available
            else "CANONICAL_VERIFICATION_RECORD_UNAVAILABLE"
        ),
        "verification_path": public_path,
        "claim": {
            "claim_id": claim_id,
            "claim_number": library_claim.get("claim_number"),
            "name": _clean_text(projection.get("canonical_name") or library_claim.get("name")),
            "claim_type": _clean_text(projection.get("canonical_claim_type") or library_claim.get("claim_type")),
            "pillar_number": _optional_pillar_number(library_claim.get("pillar_number")),
            "version": version_number,
            "purpose": _clean_text(projection.get("canonical_purpose") or library_claim.get("purpose")),
            "institutional_question": _clean_text(
                projection.get("canonical_institutional_question")
                or library_claim.get("institutional_question")
            ),
            "claim_hash": _clean_text(library_claim.get("claim_hash")),
        },
        "claim_evidence_intelligence": dict(_mapping(projection.get("claim_evidence_intelligence"))) or {
            "availability": "NO_CURRENT_HASH_MATCH",
            "authority": "CLAIM_OPERATIONS_CEI",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "decision_state": None,
            "sections": {},
            "notice": "No current source-hash-matched CEI projection is available for this exact claim version. Historical CEI availability is not inferred.",
        },
        "claim_lifecycle": {
            "status": lifecycle_status,
            "visibility": visibility_status,
            "verified_at": projection.get("verified_at"),
            "published_at": projection.get("published_at"),
            "locked_at": projection.get("locked_at"),
            "authority": "CLAIM_OPERATIONS",
        },
        # This is the exact canonical snapshot's observed scope. PTL does not
        # substitute it for the full declared claim scope.
        "observed_scope": {
            "period_start": observed_scope.get("period_start"),
            "period_end": observed_scope.get("period_end"),
            "asset_classes": _safe_values(observed_scope.get("asset_classes")),
            "symbols": _safe_values(observed_scope.get("symbols")),
            "strategies": _safe_values(observed_scope.get("strategies")),
            "currencies": _safe_values(observed_scope.get("currencies")),
            "jurisdictions": _safe_values(observed_scope.get("jurisdictions")),
            "evidence_types": _safe_values(observed_scope.get("evidence_types")),
            "scope_kind": "OBSERVED_EVIDENCE_SCOPE",
        },
        "evidence_basis": {
            **evidence_basis,
            "condition_status": "NOT_CLASSIFIED_BY_PTL",
            "authority": "EVIDENCE_REGISTRY_VIA_CANONICAL_UCS_SNAPSHOT",
        },
        "verification": {
            "available": canonical_record_available and bool(certificate_id),
            "certificate_id": certificate_id,
            "state": verification_projection.get("state"),
            "band": verification_projection.get("band"),
            "score": verification_projection.get("score"),
            "maximum": verification_projection.get("maximum"),
            "version": verification_projection.get("version"),
            "generated_at": verification_projection.get("generated_at"),
            "limitations": verification_projection.get("limitations") or [],
            "notes": verification_projection.get("notes") or [],
            "authority": "TVS",
        },
        "ptl_publication": {
            "status": "NOT_A_PTL_PUBLICATION",
            "external_access_enabled": False,
            "authority": "PTL_PUBLICATION_GOVERNANCE_NOT_IN_SCOPE",
        },
        "temporal_validity": {
            "status": "NOT_ASSESSED_BY_PTL",
            "authority": "TEMPORAL_TRUST_OR_RELEVANT_DOMAIN_OWNER",
        },
        "canonical_snapshot": {
            "snapshot_id": _clean_text(projection.get("composite_snapshot_id")),
            "generated_at": projection.get("snapshot_generated_at"),
            "snapshot_revision_id": _clean_text(projection.get("snapshot_revision_id")),
            "source_relation": _clean_text(projection.get("source_relation")),
            "provenance_status": _clean_text(projection.get("provenance_status")),
            "is_current": bool(projection.get("is_current", False)),
            "source_claim_hash": _clean_text(projection.get("source_claim_hash")),
        },
        "notices": (
            [
                "This page reports the canonical TTL verification record for the locked public claim version.",
                "Claim-derived DAS/TPS outputs are projected from the canonical materialized Plane B state and are not recalculated in the public interface.",
                "A historically authentic artifact may later have a different current institutional status; historical issuance state is not rewritten.",
            ]
            if canonical_record_available
            else [
                "The claim is locked and public in Claim Operations, but no addressable canonical public verification record was available for this exact version.",
                "PTL does not infer a verification result from claim lifecycle or evidence existence.",
            ]
        ),
    }


@ptl_features_required('feature.public_trust.page.public_claims_verification_records.access')
def get_public_claim_cei_detail(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any]:
    """Return one bounded, internal CEI detail projection for an exact claim version."""
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        get_public_claim_cei_detail as _read_current_claim_cei_detail,
    )

    return _read_current_claim_cei_detail(
        db,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )


def load_institutional_claim_tvs_availability_summaries(
    db: Session,
    *,
    workspace_id: int,
    claims: tuple[Mapping[str, Any], ...],
) -> dict[tuple[int, int], dict[str, Any]]:
    """Return TVS record availability for exact institution-mapped claim versions.

    The profile receives availability and a canonical verification link only;
    result state/band/score remain in PTL-02. Only LOCKED/PUBLIC Claim Operations
    versions are eligible for the PTL-02 verification directory. Draft/private
    versions are explicitly marked out of scope, never as failed verification.
    """
    result: dict[tuple[int, int], dict[str, Any]] = {}
    eligible: dict[tuple[int, int], Mapping[str, Any]] = {}
    for claim in claims:
        try:
            claim_id = int(claim.get("claim_id") or 0)
            version_number = int(claim.get("version_number") or 0)
        except (TypeError, ValueError):
            continue
        if claim_id < 1 or version_number < 1:
            continue
        key = (claim_id, version_number)
        lifecycle = str(claim.get("lifecycle") or "").strip().upper()
        visibility = str(claim.get("visibility") or "").strip().upper()
        base = {
            "authority": "TVS",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "verification_path": None,
            "snapshot": None,
        }
        if lifecycle != "LOCKED" or visibility != "PUBLIC":
            result[key] = {
                **base,
                "availability": "NOT_IN_LOCKED_PUBLIC_SCOPE",
                "notice": (
                    "This claim version is not LOCKED/PUBLIC and is outside the PTL-02 verification directory. "
                    "This is not a negative TVS result; inspect the exact version in Claim Operations."
                ),
            }
            continue
        eligible[key] = claim

    if not eligible:
        return result

    # Reuse the optimized compact PTL directory read model. This query is limited
    # to the exact institution-mapped identities and never hydrates bundle_json.
    try:
        snapshots = _snapshot_public_claim_projections(
            db,
            workspace_id=workspace_id,
            claim_versions=tuple(sorted(eligible)),
        )
    except (PTLClaimSourceUnavailable, SQLAlchemyError):
        for key in eligible:
            result[key] = {
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "authority": "TVS",
                "workspace_id": workspace_id,
                "claim_id": key[0],
                "version_number": key[1],
                "verification_path": None,
                "snapshot": None,
                "notice": "The bounded canonical TVS projection could not be reconciled for this exact institutional claim set. No verification result is inferred.",
            }
        return result

    prepared: dict[tuple[int, int], tuple[Mapping[str, Any], str]] = {}

    def is_sha256(value: str) -> bool:
        return len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)

    for key, claim in eligible.items():
        base = {
            "authority": "TVS",
            "workspace_id": workspace_id,
            "claim_id": key[0],
            "version_number": key[1],
            "verification_path": None,
            "snapshot": None,
        }
        projection = snapshots.get(key)
        if not isinstance(projection, Mapping):
            result[key] = {
                **base,
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "notice": "No canonical verification snapshot is available for this exact claim version. No TVS result is inferred.",
            }
            continue

        available_revision = _clean_text(projection.get("snapshot_revision_id"))
        current_revision = _clean_text(projection.get("current_snapshot_revision_id"))
        available_composite = _clean_text(projection.get("composite_snapshot_id"))
        current_composite = _clean_text(projection.get("current_composite_snapshot_id"))
        available_provenance = str(projection.get("provenance_status") or "").strip().upper()
        current_provenance = str(projection.get("current_provenance_status") or "").strip().upper()
        if (
            projection.get("is_current") is not True
            or available_provenance != "CURRENT_HASH_MATCH"
            or current_provenance != "CURRENT_HASH_MATCH"
            or not available_revision
            or available_revision != current_revision
            or not available_composite
            or available_composite != current_composite
        ):
            result[key] = {
                **base,
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "notice": "The exact available revision could not be reconciled to the current immutable UCS snapshot. TVS availability is withheld.",
            }
            continue

        canonical_hash = str(claim.get("claim_hash") or "").strip().lower()
        snapshot_hash = str(projection.get("source_claim_hash") or "").strip().lower()
        current_snapshot_hash = str(projection.get("current_source_claim_hash") or "").strip().lower()
        if (
            not is_sha256(canonical_hash)
            or not is_sha256(snapshot_hash)
            or not is_sha256(current_snapshot_hash)
            or canonical_hash != snapshot_hash
            or canonical_hash != current_snapshot_hash
        ):
            result[key] = {
                **base,
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "notice": "The exact available and current snapshot hashes do not both match the canonical claim version. TVS availability is withheld.",
            }
            continue

        try:
            verification_source = _mapping(projection.get("verification"))
            verification = _normalize_verification_projection(verification_source)
            certificate_id = _clean_text(verification.get("certificate_id"))
        except (AttributeError, KeyError, TypeError, ValueError):
            certificate_id = None
        if not certificate_id:
            result[key] = {
                **base,
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "notice": "No canonical TVS certificate locator is present in the exact current snapshot.",
            }
            continue
        prepared[key] = (projection, certificate_id)

    certificate_ids = tuple(sorted({certificate_id for _, certificate_id in prepared.values()}))
    try:
        locators, ambiguous_ids = _locate_public_verification_records(
            db,
            certificate_ids=certificate_ids,
        ) if certificate_ids else ({}, frozenset())
    except SQLAlchemyError:
        for key in prepared:
            result[key] = {
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "authority": "TVS",
                "workspace_id": workspace_id,
                "claim_id": key[0],
                "version_number": key[1],
                "verification_path": None,
                "snapshot": None,
                "notice": "The canonical TVS certificate locator could not be checked. Verification availability is withheld and no result is inferred.",
            }
        return result

    for key, (projection, certificate_id) in prepared.items():
        located = locators.get(certificate_id)
        if certificate_id in ambiguous_ids or located != (workspace_id, key[0], key[1]):
            result[key] = {
                "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
                "authority": "TVS",
                "workspace_id": workspace_id,
                "claim_id": key[0],
                "version_number": key[1],
                "verification_path": None,
                "snapshot": None,
                "notice": "The canonical TVS locator could not be resolved uniquely to this exact workspace, claim and version. TVS availability is withheld.",
            }
            continue

        result[key] = {
            "availability": "CANONICAL_VERIFICATION_AVAILABLE",
            "authority": "TVS",
            "workspace_id": workspace_id,
            "claim_id": key[0],
            "version_number": key[1],
            "verification_path": PublicClaimVerificationService.build_verification_path(certificate_id),
            "snapshot": {
                "snapshot_revision_id": projection.get("current_snapshot_revision_id"),
                "composite_snapshot_id": projection.get("current_composite_snapshot_id"),
                "generated_at": projection.get("current_snapshot_generated_at"),
                "provenance_status": projection.get("current_provenance_status"),
            },
            "notice": "A canonical TVS verification record is available for this exact current, hash-matched claim version. Detailed result fields remain in PTL-02.",
        }
    return result


@ptl_features_required('feature.public_trust.page.public_claims_verification_records.access')

def get_institutional_claim_tvs_detail(
    db: Session,
    *,
    workspace_id: int,
    library_claim: Mapping[str, Any],
) -> dict[str, Any]:
    """Return bounded TVS detail for one exact institution-linked claim version.

    Claim Operations owns claim identity/lifecycle and TVS owns verification.
    This adapter reuses PTL's current immutable snapshot and unique certificate
    locator checks; it never calculates or substitutes a TVS result.
    """
    if workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    try:
        claim_id = int(library_claim.get("id") or 0)
        version_number = int(library_claim.get("version_number") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("A positive canonical claim ID and version are required.") from exc
    if claim_id < 1 or version_number < 1:
        raise ValueError("A positive canonical claim ID and version are required.")

    base = {
        "authority": "TVS",
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "verification_path": None,
        "canonical_snapshot": None,
    }
    if (
        str(library_claim.get("lifecycle") or "").strip().upper() != "LOCKED"
        or str(library_claim.get("visibility") or "").strip().upper() != "PUBLIC"
    ):
        return {
            **base,
            "availability": "NOT_IN_LOCKED_PUBLIC_SCOPE",
            "verification": {"available": False},
            "notice": (
                "This exact claim version is outside the LOCKED/PUBLIC PTL verification scope. "
                "This is not a negative TVS result."
            ),
        }

    projections = _snapshot_public_claim_projections(
        db,
        workspace_id=workspace_id,
        claim_versions=((claim_id, version_number),),
    )
    projection = projections.get((claim_id, version_number))
    if not isinstance(projection, Mapping):
        return {
            **base,
            "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
            "verification": {"available": False},
            "notice": (
                "No current canonical verification snapshot could be reconciled "
                "for this exact claim version. No TVS result is inferred."
            ),
        }

    def is_sha256(value: Any) -> bool:
        normalized = str(value or "").strip().lower()
        return len(normalized) == 64 and all(ch in "0123456789abcdef" for ch in normalized)

    available_revision = _clean_text(projection.get("snapshot_revision_id"))
    current_revision = _clean_text(projection.get("current_snapshot_revision_id"))
    available_composite = _clean_text(projection.get("composite_snapshot_id"))
    current_composite = _clean_text(projection.get("current_composite_snapshot_id"))
    available_provenance = str(projection.get("provenance_status") or "").strip().upper()
    current_provenance = str(projection.get("current_provenance_status") or "").strip().upper()
    if (
        projection.get("is_current") is not True
        or available_provenance != "CURRENT_HASH_MATCH"
        or current_provenance != "CURRENT_HASH_MATCH"
        or not available_revision
        or available_revision != current_revision
        or not available_composite
        or available_composite != current_composite
    ):
        return {
            **base,
            "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
            "verification": {"available": False},
            "notice": (
                "The available revision could not be reconciled to the current immutable UCS snapshot. "
                "TVS detail is withheld."
            ),
        }

    canonical_hash = str(library_claim.get("claim_hash") or "").strip().lower()
    snapshot_hash = str(projection.get("source_claim_hash") or "").strip().lower()
    current_snapshot_hash = str(projection.get("current_source_claim_hash") or "").strip().lower()
    if (
        not is_sha256(canonical_hash)
        or not is_sha256(snapshot_hash)
        or not is_sha256(current_snapshot_hash)
        or canonical_hash != snapshot_hash
        or canonical_hash != current_snapshot_hash
    ):
        return {
            **base,
            "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
            "verification": {"available": False},
            "notice": (
                "The available and current snapshot hashes do not both match the canonical claim version. "
                "TVS detail is withheld."
            ),
        }

    verification_projection = _normalize_verification_projection(
        _mapping(projection.get("verification"))
    )
    certificate_id = _clean_text(projection.get("certificate_id"))
    nested_certificate_id = _clean_text(verification_projection.get("certificate_id"))
    if not certificate_id or nested_certificate_id != certificate_id:
        return {
            **base,
            "availability": "CANONICAL_VERIFICATION_UNAVAILABLE",
            "verification": {"available": False},
            "notice": (
                "The exact current snapshot does not contain a consistent canonical TVS certificate identity. "
                "TVS detail is withheld."
            ),
        }
    if certificate_id:
        locators, ambiguous_ids = _locate_public_verification_records(
            db,
            certificate_ids=(certificate_id,),
        )
    else:
        locators, ambiguous_ids = {}, frozenset()

    canonical_record = _project_public_claim(
        library_claim=library_claim,
        snapshot_projection=projection,
        workspace_id=workspace_id,
        verification_locators=locators,
        ambiguous_locator_ids=ambiguous_ids,
    )
    verification = dict(_mapping(canonical_record.get("verification")))
    available = verification.get("available") is True
    return {
        **base,
        "availability": (
            "CANONICAL_VERIFICATION_AVAILABLE"
            if available
            else "CANONICAL_VERIFICATION_UNAVAILABLE"
        ),
        "verification": verification,
        "verification_path": _clean_text(canonical_record.get("verification_path")),
        "canonical_snapshot": dict(_mapping(canonical_record.get("canonical_snapshot"))),
        "notice": (
            "Canonical TVS verification detail is available for this exact current, "
            "hash-matched claim version."
            if available
            else (
                "The exact current snapshot was read, but a uniquely addressable "
                "canonical TVS verification record is unavailable. No result is inferred."
            )
        ),
    }


def list_public_claim_records(
    db: Session,
    *,
    ucs: ClaimOperationsService,
    workspace_id: int,
    page_size: int = 20,
    cursor: str | None = None,
    sort: str = "NEWEST",
    search: str | None = None,
    claim_type: str | None = None,
    pillar_number: int | None = None,
    include_summary: bool = False,
) -> dict[str, Any]:
    """Return a bounded, read-only directory of Claim Operations LOCKED/PUBLIC records."""
    started = perf_counter()
    if workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    if page_size < 1 or page_size > 50:
        raise ValueError("page_size must be between 1 and 50.")
    normalized_sort = str(sort or "NEWEST").strip().upper()
    if normalized_sort not in {"NEWEST", "OLDEST"}:
        raise ValueError("sort must be NEWEST or OLDEST.")
    normalized_type = str(claim_type or "").strip().upper() or None
    supported_types = {item.value for item in ClaimType}
    if normalized_type and normalized_type not in supported_types:
        raise ValueError("Unsupported canonical claim type filter.")
    normalized_search = _clean_text(search)
    normalized_pillar = _optional_pillar_number(pillar_number)
    if pillar_number is not None and normalized_pillar is None:
        raise ValueError("pillar_number must be an integer between 1 and 12.")
    if normalized_search and len(normalized_search) > 200:
        raise ValueError("search must be 200 characters or fewer.")

    library_started = perf_counter()
    page = ucs.list_claim_library_page(
        workspace_id=workspace_id,
        page_size=page_size,
        cursor=cursor,
        sort=normalized_sort,
        search=normalized_search,
        claim_type=normalized_type,
        lifecycle="LOCKED",
        visibility="PUBLIC",
        pillar_number=normalized_pillar,
    )
    library_elapsed = perf_counter() - library_started

    library_items = list(page.get("items") or [])
    claim_versions: list[tuple[int, int]] = []
    claims_by_identity: dict[tuple[int, int], Mapping[str, Any]] = {}
    for item in library_items:
        claim = _mapping(_mapping(item).get("claim"))
        try:
            claim_id = int(claim.get("id") or 0)
            version_number = int(claim.get("version_number") or 0)
        except (TypeError, ValueError):
            continue
        if claim_id > 0 and version_number > 0:
            key = (claim_id, version_number)
            if key not in claims_by_identity:
                claim_versions.append(key)
                claims_by_identity[key] = claim

    snapshot_started = perf_counter()
    snapshot_projections = _snapshot_public_claim_projections(
        db,
        workspace_id=workspace_id,
        claim_versions=tuple(claim_versions),
    )
    snapshot_elapsed = perf_counter() - snapshot_started

    certificate_ids = tuple(
        _clean_text(projection.get("certificate_id"))
        for projection in snapshot_projections.values()
        if _clean_text(projection.get("certificate_id"))
    )
    locator_started = perf_counter()
    verification_locators, ambiguous_locator_ids = _locate_public_verification_records(
        db,
        certificate_ids=certificate_ids,
    )
    locator_elapsed = perf_counter() - locator_started

    project_started = perf_counter()
    records: list[dict[str, Any]] = []
    for key in claim_versions:
        claim = claims_by_identity[key]
        records.append(
            _project_public_claim(
                library_claim=claim,
                snapshot_projection=snapshot_projections.get(key),
                workspace_id=workspace_id,
                verification_locators=verification_locators,
                ambiguous_locator_ids=ambiguous_locator_ids,
            )
        )
    project_elapsed = perf_counter() - project_started

    total_elapsed = perf_counter() - started
    print(
        "[PTL DEBUG][PUBLIC_CLAIMS][LIST]",
        {
            "workspace_id": workspace_id,
            "page_size": page_size,
            "returned_count": len(records),
            "requested_versions": len(claim_versions),
            "snapshot_projection_count": len(snapshot_projections),
            "certificate_count": len(certificate_ids),
            "database_reads_after_library": int(bool(claim_versions)) + int(bool(certificate_ids)) + int(bool(include_summary)),
            "library_seconds": round(library_elapsed, 6),
            "snapshot_projection_seconds": round(snapshot_elapsed, 6),
            "locator_batch_seconds": round(locator_elapsed, 6),
            "projection_seconds": round(project_elapsed, 6),
            "total_seconds": round(total_elapsed, 6),
            "per_claim_full_hydration": False,
            "claim_cei_summary_from_current_hash_matched_revision": True,
        },
        flush=True,
    )

    return {
        "items": records,
        "workspace_id": workspace_id,
        "total": int(page.get("filtered_total", page.get("total", len(records))) or 0),
        "page_size": page_size,
        "sort": normalized_sort,
        "has_next": bool(page.get("has_next")),
        "next_cursor": page.get("next_cursor"),
        "filters": {
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "claim_type": normalized_type,
            "pillar_number": normalized_pillar,
            "search": normalized_search,
        },
        "portfolio_summary": _portfolio_summary(db, workspace_id=workspace_id) if include_summary else None,
        "source_authority": {
            "claim_definition_and_lifecycle": "CLAIM_OPERATIONS_UCS",
            "verification_outcome": "TVS",
            "evidence_and_observed_scope": "CANONICAL_UCS_SNAPSHOT_FROM_EVIDENCE_REGISTRY",
        },
        "ptl_publication_created": False,
        "external_access_enabled": False,
    }


__all__ = ["PTLClaimSourceUnavailable", "list_public_claim_records", "get_public_claim_cei_detail", "get_institutional_claim_tvs_detail", "load_institutional_claim_tvs_availability_summaries"]
