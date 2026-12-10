"""Read-only Dashboard V2 adapter for current UCS versions and persisted TVS state."""
from __future__ import annotations

import json
import logging
from threading import Lock
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from fastapi import HTTPException
from sqlalchemy import String, and_, case, cast, func, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, load_only

from app.api.authorization_v2_deps import require_v2_capability_and_optional_entitlement
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent, UCSClaimSnapshotRevision
from app.schemas.dashboard_v2 import (
    DashboardClaimPortfolioItem,
    DashboardClaimsVerificationSummary,
    DashboardClaimsVerificationOversightData,
    DashboardOverviewSource,
    DashboardTVSVerificationProjection,
)

from app.services.dashboard_v2.diagnostics import emit_event, timed_stage

logger = logging.getLogger(__name__)
_PAGE_LIMIT = 100
_SOURCE_REFERENCE = "UCS_V2.CURRENT_LOGICAL_CLAIMS+PERSISTED_TVS_SNAPSHOT_PROJECTIONS"
_CLAIMS_READ_ACCESS = require_v2_capability_and_optional_entitlement(
    "claims.read",
    "feature.claim_operations.access",
)
_TVS_FIELDS = (
    "available", "version", "verification_score", "verification_maximum",
    "assessed_verification_score", "assessed_verification_maximum", "score_basis",
    "verification_band", "verification_state", "evidence_score", "integrity_score",
    "governance_score", "transparency_score", "stability_score", "network_score",
    "review_score", "dispute_score", "evidence_maximum", "integrity_maximum",
    "governance_maximum", "transparency_maximum", "stability_maximum",
    "network_maximum", "review_maximum", "dispute_maximum", "component_states",
    "component_details", "certificate_id", "notes", "limitations",
    "registry_generated_at", "generated_at",
)


@dataclass(frozen=True, slots=True)
class ClaimsVerificationSourceResult:
    source: DashboardOverviewSource
    data: DashboardClaimsVerificationSummary | None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _result(*, status, limitation_code=None, limitation_message=None, data=None, retrieved_at=None):
    return ClaimsVerificationSourceResult(
        source=DashboardOverviewSource(
            domain="claim_operations_tvs",
            status=status,
            observed_at=None,
            source_updated_at=None,
            retrieved_at=retrieved_at,
            source_reference=_SOURCE_REFERENCE,
            limitation_code=limitation_code,
            limitation_message=limitation_message,
        ),
        data=data,
    )


def _latest_version_subquery(db: Session, workspace_id: int):
    """Select max version_number by the stable, workspace-local claim_number."""
    return (
        db.query(
            UCSClaim.claim_number.label("claim_number"),
            func.max(UCSClaim.version_number).label("current_version_number"),
        )
        .filter(UCSClaim.workspace_id == workspace_id)
        .group_by(UCSClaim.claim_number)
        .subquery()
    )


def _current_logical_claim_query(db: Session, workspace_id: int, latest_versions):
    return (
        db.query(UCSClaim)
        .join(
            latest_versions,
            and_(
                UCSClaim.claim_number == latest_versions.c.claim_number,
                UCSClaim.version_number == latest_versions.c.current_version_number,
            ),
        )
        .filter(UCSClaim.workspace_id == workspace_id)
    )


_PAGE_PLAN_CAPTURE_LOCK = Lock()
_PAGE_PLAN_CAPTURE_ATTEMPTED = False


def _capture_current_version_page_plan_once(db: Session, page_query: Any) -> None:
    """Capture one PostgreSQL EXPLAIN ANALYZE plan under the active verified RLS scope.

    This operator-only diagnostic is disabled unless the process-local
    TTL_DSH02I_CAPTURE_CLAIMS_PAGE_PLAN=1 flag is present. It uses a separate
    SQLAlchemy Session, whose existing after_begin hook inherits only the active
    verified user/workspace RLS pair. It never sets RLS GUCs itself.

    EXPLAIN ANALYZE executes this read-only SELECT once before the normal page
    query executes. The one-shot guard limits that additional read to one request
    per backend process.
    """
    global _PAGE_PLAN_CAPTURE_ATTEMPTED

    if os.environ.get("TTL_DSH02I_CAPTURE_CLAIMS_PAGE_PLAN") != "1":
        return

    with _PAGE_PLAN_CAPTURE_LOCK:
        if _PAGE_PLAN_CAPTURE_ATTEMPTED:
            return
        _PAGE_PLAN_CAPTURE_ATTEMPTED = True

    try:
        bind = db.get_bind()
        engine = getattr(bind, "engine", None) or bind
        dialect_name = getattr(getattr(engine, "dialect", None), "name", "")
        if dialect_name != "postgresql":
            emit_event(
                "claims.current_version_page_explain",
                "skipped",
                dialect=dialect_name or "unknown",
            )
            return

        compiled = page_query.statement.compile(
            dialect=engine.dialect,
            compile_kwargs={"render_postcompile": True},
        )
        explain_sql = (
            "EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON, FORMAT JSON) "
            + str(compiled)
        )
        parameters: Any = compiled.params
        positiontup = getattr(compiled, "positiontup", None)
        if positiontup:
            parameters = tuple(compiled.params[name] for name in positiontup)

        with timed_stage(
            "claims.current_version_page_explain",
            dialect=dialect_name,
            limit=_PAGE_LIMIT + 1,
        ):
            # The fresh Session inherits the active verified workspace scope via
            # the registered SQLAlchemy after_begin listener. It does not use a
            # second .env lookup or an independently selected database target.
            with Session(bind=engine) as explain_session:
                result = explain_session.connection().exec_driver_sql(
                    explain_sql,
                    parameters,
                )
                row = result.scalar_one()

        plan_payload = json.loads(row) if isinstance(row, str) else row
        print(
            "[DASHBOARD_V2_QUERY_PLAN] "
            + json.dumps(
                {
                    "source": "claims.current_version_page_query",
                    "dialect": dialect_name,
                    "plan": plan_payload,
                },
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ),
            flush=True,
        )
        emit_event(
            "claims.current_version_page_explain",
            "captured",
            dialect=dialect_name,
        )
    except Exception as exc:
        # This diagnostic uses its own Session. A plan-capture failure must not
        # poison the dashboard request's existing transaction or alter its result.
        emit_event(
            "claims.current_version_page_explain",
            "capture_failed",
            error_class=type(exc).__name__,
        )



def _load_dashboard_compact_tvs_projections(
    db: Session,
    *,
    workspace_id: int,
    claim_versions: tuple[tuple[int, int], ...],
) -> Mapping[tuple[int, int], Mapping[str, Any]]:
    """Load Dashboard TVS from the latest hash-current immutable revision projection.

    This Dashboard-owned reader deliberately queries only UCSClaimSnapshotCurrent.
    Legacy snapshot rows without historical source-hash provenance are not promoted
    into current TVS state. Absence here means no current hash-matched projection;
    it does not establish that no historical or legacy snapshot exists.
    The caller has already passed the canonical Claims read-capability check and
    executes inside the authenticated workspace RLS context.
    """
    from app.services.dashboard_v2.diagnostics import emit_database_identity, emit_event, timed_stage

    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    normalized: list[tuple[int, int]] = []
    for pair in claim_versions:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("claim_versions entries must be (claim_id, version_number) pairs.")
        claim_id, version_number = int(pair[0]), int(pair[1])
        if claim_id < 1 or version_number < 1:
            raise ValueError("claim_versions identities must be positive.")
        normalized.append((claim_id, version_number))

    keys = tuple(dict.fromkeys(normalized))
    if not keys:
        return {}
    if len(keys) > _PAGE_LIMIT:
        raise ValueError(f"claim_versions must contain at most {_PAGE_LIMIT} identities.")

    bind = getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    emit_database_identity(db, stage="claims.snapshot_database_identity")
    if dialect_name == "postgresql":
        # JSONB subpath: only the compact TVS member is returned to the app.
        verification_expression = (
            UCSClaimSnapshotCurrent.trust_projection_json["verification"].label("verification")
        )
    else:
        # Non-PostgreSQL compatibility path for unit tests and local adapters.
        verification_expression = UCSClaimSnapshotCurrent.trust_projection_json.label("trust_projection")

    # Isolate this optional dashboard read in a connection-level savepoint.
    # The active Session connection already carries the authenticated RLS context;
    # rolling back this savepoint preserves the surrounding request transaction.
    savepoint = db.connection().begin_nested()
    try:
        with timed_stage(
            "claims.dashboard_compact_snapshot_query",
            requested_count=len(keys),
            dialect=dialect_name,
        ):
            rows = (
                db.query(
                    UCSClaimSnapshotCurrent.claim_id,
                    UCSClaimSnapshotCurrent.version_number,
                    UCSClaimSnapshotCurrent.composite_snapshot_id,
                    UCSClaimSnapshotCurrent.generated_at,
                    verification_expression,
                )
                .filter(
                    UCSClaimSnapshotCurrent.workspace_id == workspace_id,
                    tuple_(
                        UCSClaimSnapshotCurrent.claim_id,
                        UCSClaimSnapshotCurrent.version_number,
                    ).in_(keys),
                )
                .all()
            )
        savepoint.commit()
    except Exception as exc:
        if savepoint.is_active:
            savepoint.rollback()

        original_error = getattr(exc, "orig", None)
        diagnostic = getattr(original_error, "diag", None)
        sqlstate = (
            getattr(original_error, "sqlstate", None)
            or getattr(original_error, "pgcode", None)
            or "unknown"
        )
        primary_message = getattr(diagnostic, "message_primary", None)
        emit_event(
            "claims.dashboard_compact_snapshot_query",
            "query_failed",
            error_class=type(exc).__name__,
            sqlstate=sqlstate,
            database_message=(str(primary_message)[:500] if primary_message else "unavailable"),
        )
        raise

    requested = set(keys)
    result: dict[tuple[int, int], Mapping[str, Any]] = {}
    for row in rows:
        key = (int(row[0]), int(row[1]))
        if key not in requested:
            raise ValueError("The Dashboard snapshot query returned an identity outside the requested workspace/version set.")
        if key in result:
            raise ValueError("The Dashboard snapshot query returned a duplicate claim/version identity.")

        if dialect_name == "postgresql":
            verification = row[4]
        else:
            trust_projection = row[4]
            verification = (
                trust_projection.get("verification")
                if isinstance(trust_projection, Mapping)
                else None
            )

        result[key] = {
            "verification": verification,
            "composite_snapshot_id": row[2],
            "generated_at": row[3],
        }

    emit_event(
        "claims.dashboard_compact_snapshot_query",
        "result",
        requested_count=len(keys),
        returned_count=len(result),
        missing_count=max(0, len(keys) - len(result)),
        dialect=dialect_name,
    )
    return result


def _tvs_projection(value: Any) -> DashboardTVSVerificationProjection | None:
    if not isinstance(value, Mapping):
        return None
    # Keep canonical TVS fields verbatim. No local score, band, state,
    # denominator, freshness, or component calculation is performed.
    projected = {key: value[key] for key in _TVS_FIELDS if key in value}
    if not projected:
        return None
    return DashboardTVSVerificationProjection.model_validate(projected)


def read_claims_verification_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
    ucs: Any,
) -> ClaimsVerificationSourceResult:
    """Read current UCS claim versions and exact persisted TVS projections only."""
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    if getattr(workspace_access, "workspace_id", None) != workspace_id:
        return _result(
            status="not_authorized",
            limitation_code="CLAIM_OPERATIONS_WORKSPACE_SCOPE_MISMATCH",
            limitation_message=(
                "The authorized workspace context does not match the requested workspace. "
                "No Claim Operations or TVS records were queried."
            ),
        )

    # Reuse the exact Claims read capability and optional entitlement used by
    # canonical UCS V2 list/read operations. A denial suppresses only this source.
    try:
        with timed_stage("claims.authorization.capability_entitlement"):
            _CLAIMS_READ_ACCESS(workspace_access, db)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            return _result(
                status="not_authorized",
                limitation_code="CLAIMS_READ_ACCESS_DENIED",
                limitation_message=(
                    "The authenticated principal is not authorized for Claim Operations read access. "
                    "No claim or snapshot projection was queried."
                ),
            )
        if exc.status_code >= 500:
            return _result(
                status="unavailable",
                limitation_code="CLAIMS_READ_ACCESS_CONTROL_UNAVAILABLE",
                limitation_message=(
                    "The Claim Operations read authorization or entitlement control is unavailable. "
                    "No claim or snapshot projection was queried."
                ),
                retrieved_at=_now_utc(),
            )
        raise

    try:
        latest_versions = _latest_version_subquery(db, workspace_id)
        current_query = _current_logical_claim_query(db, workspace_id, latest_versions)

        with timed_stage("claims.current_logical_count_query"):
            total_logical_claims = int(
                current_query.with_entities(func.count(UCSClaim.id)).scalar() or 0
            )
        with timed_stage("claims.lifecycle_distribution_query"):
            missing_claim_hash_expression = case(
                (func.nullif(func.trim(UCSClaim.claim_hash), "").is_(None), 1),
                else_=0,
            )
            lifecycle_rows = (
                db.query(
                    UCSClaim.lifecycle,
                    func.count(UCSClaim.id),
                    func.sum(missing_claim_hash_expression),
                )
                .join(
                    latest_versions,
                    and_(
                        UCSClaim.claim_number == latest_versions.c.claim_number,
                        UCSClaim.version_number == latest_versions.c.current_version_number,
                    ),
                )
                .filter(UCSClaim.workspace_id == workspace_id)
                .group_by(UCSClaim.lifecycle)
                .all()
            )
        lifecycle_counts = {}
        current_claim_hash_missing_count = 0
        for state, count, missing_hash_count in lifecycle_rows:
            if state is None:
                raise ValueError("A current UCS V2 claim has no lifecycle state.")
            count_value = int(count)
            missing_hash_value = int(missing_hash_count or 0)
            if count_value < 0:
                raise ValueError("A canonical lifecycle count cannot be negative.")
            if missing_hash_value < 0 or missing_hash_value > count_value:
                raise ValueError("The current canonical claim-hash missing count is invalid.")
            lifecycle_counts[str(state)] = count_value
            current_claim_hash_missing_count += missing_hash_value
        if current_claim_hash_missing_count > total_logical_claims:
            raise ValueError("The current canonical claim-hash missing count exceeds current logical claims.")

        page_query = (
            current_query
            .options(
                load_only(
                    UCSClaim.id,
                    UCSClaim.claim_number,
                    UCSClaim.claim_type,
                    UCSClaim.name,
                    UCSClaim.version_number,
                    UCSClaim.root_claim_id,
                    UCSClaim.parent_claim_id,
                    UCSClaim.version_relationship,
                    UCSClaim.lifecycle,
                    UCSClaim.visibility,
                )
            )
            .order_by(UCSClaim.id.desc())
            .limit(_PAGE_LIMIT + 1)
        )
        _capture_current_version_page_plan_once(db, page_query)
        with timed_stage("claims.current_version_page_query", limit=_PAGE_LIMIT + 1):
            rows = page_query.all()
        has_more = len(rows) > _PAGE_LIMIT
        page_rows = rows[:_PAGE_LIMIT]
        claim_versions = tuple((int(row.id), int(row.version_number)) for row in page_rows)

        # Keep the route's UCS dependency parameter for call compatibility, but
        # use this Dashboard-owned compact reader instead of the shared loader.
        snapshots: Mapping[tuple[int, int], Mapping[str, Any]] = {}
        snapshot_projection_status = "not_required" if not claim_versions else "available"
        if claim_versions:
            try:
                snapshots = _load_dashboard_compact_tvs_projections(
                    db,
                    workspace_id=workspace_id,
                    claim_versions=claim_versions,
                )
            except SQLAlchemyError:
                # The optional TVS snapshot read is isolated by its savepoint.
                # Preserve the successful logical count, lifecycle distribution,
                # and current-version identity page. Do not relabel an unread
                # snapshot as genuinely missing.
                snapshot_projection_status = "unavailable"

        portfolio = []
        no_current_hash_matches = 0
        unreported_tvs = 0
        for row in page_rows:
            claim_id = int(row.id)
            claim_number = int(row.claim_number)
            version_number = int(row.version_number)
            if claim_id < 1 or claim_number < 1 or version_number < 1:
                raise ValueError("A persisted UCS V2 claim has an invalid canonical identity.")
            if row.claim_type is None or row.name is None or row.version_relationship is None:
                raise ValueError("A current UCS V2 claim is missing required identity metadata.")
            if row.lifecycle is None or row.visibility is None:
                raise ValueError("A current UCS V2 claim is missing lifecycle or visibility state.")

            snapshot = snapshots.get((claim_id, version_number))
            if snapshot_projection_status == "unavailable":
                snapshot_status = "unavailable"
                snapshot_reference = None
                snapshot_generated_at = None
                verification = None
            elif snapshot is None:
                no_current_hash_matches += 1
                snapshot_status = "no_current_hash_match"
                snapshot_reference = None
                snapshot_generated_at = None
                verification = None
            else:
                if not isinstance(snapshot, Mapping):
                    raise ValueError("A persisted UCS snapshot projection is not a mapping.")
                snapshot_reference = snapshot.get("composite_snapshot_id")
                if not isinstance(snapshot_reference, str) or not snapshot_reference.strip():
                    raise ValueError("A persisted UCS snapshot has no canonical composite snapshot ID.")
                snapshot_generated_at = snapshot.get("generated_at")
                verification = _tvs_projection(snapshot.get("verification"))
                snapshot_status = "available"
                if verification is None:
                    unreported_tvs += 1

            portfolio.append(
                DashboardClaimPortfolioItem(
                    claim_id=claim_id,
                    claim_number=claim_number,
                    claim_type=str(row.claim_type),
                    name=str(row.name),
                    version_number=version_number,
                    root_claim_id=row.root_claim_id,
                    parent_claim_id=row.parent_claim_id,
                    version_relationship=str(row.version_relationship),
                    lifecycle=str(row.lifecycle),
                    visibility=str(row.visibility),
                    snapshot_status=snapshot_status,
                    snapshot_reference=snapshot_reference,
                    snapshot_generated_at=snapshot_generated_at,
                    verification=verification,
                )
            )

        data = DashboardClaimsVerificationSummary(
            total_logical_claims=total_logical_claims,
            lifecycle_counts=lifecycle_counts,
            claims=portfolio,
            page_limit=_PAGE_LIMIT,
            has_more=has_more,
            snapshot_projection_status=snapshot_projection_status,
        )
        limitations = []
        if snapshot_projection_status == "unavailable":
            limitations.append(
                "The canonical snapshot/TVS projection read failed. Current logical claim counts, lifecycle distribution and the bounded version sample remain available; snapshot presence and TVS verification were not assessed."
            )
        if has_more:
            limitations.append(
                f"The current-version portfolio is bounded to {_PAGE_LIMIT} claims; "
                "the total and lifecycle distribution cover all current logical claims."
            )
        if no_current_hash_matches:
            limitations.append(
                f"{no_current_hash_matches} displayed current claim version(s) have no current hash-matched snapshot projection. This does not establish that no historical or legacy snapshot exists."
            )
        if current_claim_hash_missing_count:
            limitations.append(
                f"{current_claim_hash_missing_count} current logical claim version(s) have no usable canonical claim hash. This workspace-wide count is independent of immutable snapshot revision status."
            )
        if unreported_tvs:
            limitations.append(
                f"{unreported_tvs} displayed snapshot(s) do not contain a reportable canonical TVS summary."
            )
        partial = bool(
            has_more
            or no_current_hash_matches
            or current_claim_hash_missing_count
            or unreported_tvs
            or snapshot_projection_status == "unavailable"
        )
        limitation_code = (
            "CLAIMS_TVS_SNAPSHOT_PROJECTION_UNAVAILABLE"
            if snapshot_projection_status == "unavailable"
            else "CLAIMS_TVS_PROJECTION_PARTIAL" if partial else None
        )
        return _result(
            status="partial" if partial else "available",
            limitation_code=limitation_code,
            limitation_message=" ".join(limitations) if limitations else None,
            data=data,
            retrieved_at=_now_utc(),
        )
    except (SQLAlchemyError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        emit_event("claims.adapter", "source_failed", error_class=type(exc).__name__, limitation_code="CLAIMS_TVS_READ_FAILED")
        return _result(
            status="unavailable",
            limitation_code="CLAIMS_TVS_READ_FAILED",
            limitation_message=(
                "The canonical Claim Operations/TVS projection could not be read or validated. "
                "No claim or verification metrics are reported."
            ),
            retrieved_at=_now_utc(),
        )


@dataclass(frozen=True, slots=True)
class ClaimsVerificationOversightSourceResult:
    source: DashboardOverviewSource
    data: DashboardClaimsVerificationOversightData | None


def _tvs_json_text_expression(db: Session, field: str):
    """Read one scalar from the persisted TVS projection without selecting the JSON document."""
    if field not in {"available", "verification_state", "verification_band"}:
        raise ValueError("Unsupported TVS projection field.")
    bind = getattr(db, "bind", None)
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name == "postgresql":
        return func.jsonb_extract_path_text(
            UCSClaimSnapshotCurrent.trust_projection_json,
            "verification",
            field,
        )
    return func.json_extract(
        UCSClaimSnapshotCurrent.trust_projection_json,
        f"$.verification.{field}",
    )


def _current_snapshot_projection_metrics(db: Session, *, workspace_id: int, latest_versions: Any):
    """Aggregate current hash-matched projections across current logical claims.

    UCSClaimSnapshotCurrent is latest-revision and source-claim-hash guarded.
    The additional joins enforce the requested workspace and current logical version.
    """
    state_expression = _tvs_json_text_expression(db, "verification_state")
    band_expression = _tvs_json_text_expression(db, "verification_band")
    available_expression = func.lower(cast(_tvs_json_text_expression(db, "available"), String))
    available_case = case((available_expression.in_(("true", "1")), 1), else_=0)

    query = (
        db.query(
            state_expression.label("verification_state"),
            band_expression.label("verification_band"),
            func.count(UCSClaimSnapshotCurrent.snapshot_revision_id).label("projection_count"),
            func.sum(available_case).label("tvs_available_count"),
        )
        .select_from(UCSClaimSnapshotCurrent)
        .join(
            UCSClaim,
            and_(
                UCSClaim.id == UCSClaimSnapshotCurrent.claim_id,
                UCSClaim.workspace_id == UCSClaimSnapshotCurrent.workspace_id,
                UCSClaim.version_number == UCSClaimSnapshotCurrent.version_number,
            ),
        )
        .join(
            latest_versions,
            and_(
                UCSClaim.claim_number == latest_versions.c.claim_number,
                UCSClaim.version_number == latest_versions.c.current_version_number,
            ),
        )
        .filter(UCSClaim.workspace_id == workspace_id)
        .group_by(state_expression, band_expression)
    )
    rows = query.all()
    matched_count = 0
    tvs_available_count = 0
    state_counts: dict[str, int] = {}
    band_counts: dict[str, int] = {}
    for state, band, projection_count, available_count in rows:
        count_value = int(projection_count or 0)
        available_value = int(available_count or 0)
        if count_value < 0 or available_value < 0 or available_value > count_value:
            raise ValueError("The canonical snapshot/TVS aggregate returned invalid counts.")
        matched_count += count_value
        tvs_available_count += available_value
        if state is not None and str(state).strip():
            token = str(state).strip()
            state_counts[token] = state_counts.get(token, 0) + count_value
        if band is not None and str(band).strip():
            token = str(band).strip()
            band_counts[token] = band_counts.get(token, 0) + count_value
    return matched_count, tvs_available_count, state_counts, band_counts



def _snapshot_revision_status_metrics(db: Session, *, workspace_id: int, latest_versions: Any):
    """Classify each current logical claim without conflating absent history and stale hashes.

    Statuses are mutually exclusive and scoped to the exact latest logical claim
    version. Legacy reference counts are reported separately because a legacy row
    can coexist historically with an immutable revision for that same version.
    """
    latest_revision = (
        db.query(
            UCSClaimSnapshotRevision.workspace_id.label("workspace_id"),
            UCSClaimSnapshotRevision.claim_id.label("claim_id"),
            UCSClaimSnapshotRevision.version_number.label("version_number"),
            func.max(UCSClaimSnapshotRevision.revision_number).label("latest_revision_number"),
        )
        .filter(UCSClaimSnapshotRevision.workspace_id == workspace_id)
        .group_by(
            UCSClaimSnapshotRevision.workspace_id,
            UCSClaimSnapshotRevision.claim_id,
            UCSClaimSnapshotRevision.version_number,
        )
        .subquery("dashboard_latest_snapshot_revision")
    )

    has_claim_hash = func.nullif(func.trim(UCSClaim.claim_hash), "").is_not(None)
    status_expression = case(
        (UCSClaimSnapshotRevision.snapshot_revision_id.is_(None), "NO_IMMUTABLE_REVISION"),
        (~has_claim_hash, "CANONICAL_CLAIM_HASH_UNAVAILABLE"),
        (
            func.lower(UCSClaimSnapshotRevision.source_claim_hash) == func.lower(UCSClaim.claim_hash),
            "CURRENT_HASH_MATCH",
        ),
        else_="LATEST_REVISION_HASH_MISMATCH",
    )
    rows = (
        db.query(
            status_expression.label("revision_status"),
            has_claim_hash.label("has_current_claim_hash"),
            func.count(UCSClaim.id).label("claim_count"),
        )
        .select_from(UCSClaim)
        .join(
            latest_versions,
            and_(
                UCSClaim.claim_number == latest_versions.c.claim_number,
                UCSClaim.version_number == latest_versions.c.current_version_number,
            ),
        )
        .outerjoin(
            latest_revision,
            and_(
                latest_revision.c.workspace_id == UCSClaim.workspace_id,
                latest_revision.c.claim_id == UCSClaim.id,
                latest_revision.c.version_number == UCSClaim.version_number,
            ),
        )
        .outerjoin(
            UCSClaimSnapshotRevision,
            and_(
                UCSClaimSnapshotRevision.workspace_id == latest_revision.c.workspace_id,
                UCSClaimSnapshotRevision.claim_id == latest_revision.c.claim_id,
                UCSClaimSnapshotRevision.version_number == latest_revision.c.version_number,
                UCSClaimSnapshotRevision.revision_number == latest_revision.c.latest_revision_number,
            ),
        )
        .filter(UCSClaim.workspace_id == workspace_id)
        .group_by(status_expression, has_claim_hash)
        .all()
    )
    status_counts = {
        "NO_IMMUTABLE_REVISION": 0,
        "CANONICAL_CLAIM_HASH_UNAVAILABLE": 0,
        "CURRENT_HASH_MATCH": 0,
        "LATEST_REVISION_HASH_MISMATCH": 0,
    }
    current_claim_hash_missing_count = 0
    for status, has_current_claim_hash, count_value in rows:
        count = int(count_value or 0)
        if status not in status_counts or count < 0:
            raise ValueError("The canonical snapshot revision status aggregate is invalid.")
        status_key = str(status)
        status_counts[status_key] += count
        if not bool(has_current_claim_hash):
            current_claim_hash_missing_count += count

    legacy_reference_exists = (
        db.query(UCSClaimSnapshot.id)
        .filter(
            UCSClaimSnapshot.workspace_id == UCSClaim.workspace_id,
            UCSClaimSnapshot.claim_id == UCSClaim.id,
            UCSClaimSnapshot.version_number == UCSClaim.version_number,
        )
        .exists()
    )
    legacy_count = int(
        db.query(
            func.sum(case((legacy_reference_exists, 1), else_=0))
        )
        .select_from(UCSClaim)
        .join(
            latest_versions,
            and_(
                UCSClaim.claim_number == latest_versions.c.claim_number,
                UCSClaim.version_number == latest_versions.c.current_version_number,
            ),
        )
        .filter(UCSClaim.workspace_id == workspace_id)
        .scalar()
        or 0
    )
    return status_counts, legacy_count, current_claim_hash_missing_count

def read_claims_verification_oversight_summary(
    workspace_id: int,
    *,
    db: Session,
    workspace_access: Any,
) -> ClaimsVerificationOversightSourceResult:
    """Read workspace-wide claim/lifecycle/type and persisted TVS aggregates only.

    The institutional dashboard deliberately does not enumerate individual claims,
    run search/filter counts, paginate records or hydrate per-record projections.
    Record-level inventory and provenance remain owned by Claim Operations.
    """
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    if getattr(workspace_access, "workspace_id", None) != workspace_id:
        source = _result(
            status="not_authorized",
            limitation_code="CLAIMS_READ_WORKSPACE_SCOPE_MISMATCH",
            limitation_message="The authorized workspace context does not match the requested workspace. No claim or TVS records were queried.",
        ).source
        return ClaimsVerificationOversightSourceResult(source=source, data=None)

    try:
        with timed_stage("claims.authorization.capability_entitlement"):
            _CLAIMS_READ_ACCESS(workspace_access, db)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            source = _result(
                status="not_authorized",
                limitation_code="CLAIMS_READ_ACCESS_DENIED",
                limitation_message="The authenticated principal is not authorized for Claim Operations read access. No claim or TVS records were queried.",
            ).source
            return ClaimsVerificationOversightSourceResult(source=source, data=None)
        if exc.status_code >= 500:
            source = _result(
                status="unavailable",
                limitation_code="CLAIMS_READ_ACCESS_CONTROL_UNAVAILABLE",
                limitation_message="The Claim Operations read authorization or entitlement control is unavailable.",
                retrieved_at=_now_utc(),
            ).source
            return ClaimsVerificationOversightSourceResult(source=source, data=None)
        raise

    try:
        latest_versions = _latest_version_subquery(db, workspace_id)
        current_query = _current_logical_claim_query(db, workspace_id, latest_versions)

        with timed_stage("claims.oversight.current_logical_count"):
            total_logical_claims = int(
                current_query.with_entities(func.count(UCSClaim.id)).scalar() or 0
            )

        with timed_stage("claims.oversight.lifecycle_distribution"):
            lifecycle_rows = (
                db.query(UCSClaim.lifecycle, func.count(UCSClaim.id))
                .join(
                    latest_versions,
                    and_(
                        UCSClaim.claim_number == latest_versions.c.claim_number,
                        UCSClaim.version_number == latest_versions.c.current_version_number,
                    ),
                )
                .filter(UCSClaim.workspace_id == workspace_id)
                .group_by(UCSClaim.lifecycle)
                .all()
            )
        lifecycle_counts: dict[str, int] = {}
        for state, count_value in lifecycle_rows:
            if state is None or int(count_value) < 0:
                raise ValueError("The canonical lifecycle distribution is invalid.")
            lifecycle_counts[str(state)] = int(count_value)

        with timed_stage("claims.oversight.claim_type_distribution"):
            type_rows = (
                db.query(UCSClaim.claim_type, func.count(UCSClaim.id))
                .join(
                    latest_versions,
                    and_(
                        UCSClaim.claim_number == latest_versions.c.claim_number,
                        UCSClaim.version_number == latest_versions.c.current_version_number,
                    ),
                )
                .filter(UCSClaim.workspace_id == workspace_id)
                .group_by(UCSClaim.claim_type)
                .all()
            )
        claim_type_counts: dict[str, int] = {}
        for claim_type_key, count_value in type_rows:
            if claim_type_key is None or int(count_value) < 0:
                raise ValueError("The canonical claim-type distribution is invalid.")
            claim_type_counts[str(claim_type_key)] = int(count_value)

        # The overview distributions must reconcile exactly to the full current
        # logical-claim population. Never display a partial grouped result as a
        # complete institutional portfolio.
        if sum(lifecycle_counts.values()) != total_logical_claims:
            raise ValueError("The canonical lifecycle distribution does not reconcile to current logical claims.")
        if sum(claim_type_counts.values()) != total_logical_claims:
            raise ValueError("The canonical claim-type distribution does not reconcile to current logical claims.")

        current_hash_matched_count: int | None = None
        no_current_hash_matched_count: int | None = None
        snapshot_revision_status_counts: dict[str, int] | None = None
        no_immutable_revision_count: int | None = None
        latest_revision_hash_mismatch_count: int | None = None
        canonical_claim_hash_unavailable_count: int | None = None
        current_claim_hash_missing_count: int | None = 0
        legacy_snapshot_reference_count: int | None = None
        tvs_available_count: int | None = None
        verification_state_counts: dict[str, int] | None = None
        verification_band_counts: dict[str, int] | None = None
        snapshot_projection_status = "not_required" if total_logical_claims == 0 else "available"

        if total_logical_claims:
            savepoint = db.connection().begin_nested()
            try:
                with timed_stage("claims.oversight.current_snapshot_tvs_aggregates"):
                    (
                        current_hash_matched_count,
                        tvs_available_count,
                        verification_state_counts,
                        verification_band_counts,
                    ) = _current_snapshot_projection_metrics(
                        db,
                        workspace_id=workspace_id,
                        latest_versions=latest_versions,
                    )
                    (
                        snapshot_revision_status_counts,
                        legacy_snapshot_reference_count,
                        current_claim_hash_missing_count,
                    ) = _snapshot_revision_status_metrics(
                        db,
                        workspace_id=workspace_id,
                        latest_versions=latest_versions,
                    )
                if current_hash_matched_count > total_logical_claims:
                    raise ValueError("Current snapshot projection count exceeds current logical claims.")
                if current_claim_hash_missing_count < 0 or current_claim_hash_missing_count > total_logical_claims:
                    raise ValueError("Current claim hash missing count is outside the current logical claim population.")
                no_current_hash_matched_count = total_logical_claims - current_hash_matched_count
                if sum(snapshot_revision_status_counts.values()) != total_logical_claims:
                    raise ValueError("Snapshot revision statuses do not reconcile to current logical claims.")
                if snapshot_revision_status_counts["CURRENT_HASH_MATCH"] != current_hash_matched_count:
                    raise ValueError("Snapshot revision current-hash count does not reconcile to the canonical projection.")
                if legacy_snapshot_reference_count < 0 or legacy_snapshot_reference_count > total_logical_claims:
                    raise ValueError("Legacy snapshot reference count is outside the current logical claim population.")
                no_immutable_revision_count = snapshot_revision_status_counts["NO_IMMUTABLE_REVISION"]
                latest_revision_hash_mismatch_count = snapshot_revision_status_counts["LATEST_REVISION_HASH_MISMATCH"]
                canonical_claim_hash_unavailable_count = snapshot_revision_status_counts["CANONICAL_CLAIM_HASH_UNAVAILABLE"]
                snapshot_projection_status = "available"
                savepoint.commit()
            except Exception as exc:
                if savepoint.is_active:
                    savepoint.rollback()
                if not isinstance(exc, SQLAlchemyError):
                    raise
                snapshot_projection_status = "unavailable"
                current_hash_matched_count = None
                no_current_hash_matched_count = None
                tvs_available_count = None
                verification_state_counts = None
                verification_band_counts = None
                snapshot_revision_status_counts = None
                no_immutable_revision_count = None
                latest_revision_hash_mismatch_count = None
                canonical_claim_hash_unavailable_count = None
                current_claim_hash_missing_count = None
                legacy_snapshot_reference_count = None

        limitations = [
            "TVS states and bands are claim-specific compatibility measurements copied from persisted canonical TVS projections. They are not a universal trust score, and the Dashboard does not recompute them."
        ]
        if snapshot_projection_status == "unavailable":
            limitations.append("The canonical current snapshot/TVS aggregate could not be read successfully; unavailable values are not classified as missing.")
        elif snapshot_projection_status == "available" and snapshot_revision_status_counts:
            if current_claim_hash_missing_count:
                limitations.append(
                    f"{current_claim_hash_missing_count} current logical claim(s) have no canonical claim hash stored on the current logical version. This is separate from immutable-revision status; no hash is inferred or backfilled."
                )
            if no_immutable_revision_count:
                limitations.append(
                    f"{no_immutable_revision_count} current logical claim(s) have no immutable revision for the current logical version. A retained exact legacy snapshot may still exist."
                )
            if latest_revision_hash_mismatch_count:
                limitations.append(
                    f"{latest_revision_hash_mismatch_count} current logical claim(s) have a latest immutable revision whose source claim hash differs from the live canonical claim hash. No legacy fallback is used for those versions."
                )
            if canonical_claim_hash_unavailable_count:
                limitations.append(
                    f"{canonical_claim_hash_unavailable_count} current logical claim(s) have revision history but no usable canonical claim hash for a currentness comparison."
                )
            if legacy_snapshot_reference_count:
                limitations.append(
                    f"{legacy_snapshot_reference_count} current logical claim version(s) retain exact legacy snapshot references. Legacy provenance remains unverified and this count may overlap with revision history."
                )
        if snapshot_projection_status == "not_required":
            limitations.append("No current logical claims were present; snapshot and TVS projection assessment was not required.")

        partial = (
            snapshot_projection_status == "unavailable"
            or bool(no_current_hash_matched_count)
            or (
                tvs_available_count is not None
                and current_hash_matched_count is not None
                and tvs_available_count < current_hash_matched_count
            )
        )
        source = DashboardOverviewSource(
            domain="claim_operations_tvs",
            status="partial" if partial else "available",
            observed_at=None,
            source_updated_at=None,
            retrieved_at=_now_utc(),
            source_reference=_SOURCE_REFERENCE + "+CURRENT_LOGICAL_CLAIM_OVERSIGHT_SUMMARY",
            limitation_code=(
                "CLAIMS_TVS_SNAPSHOT_PROJECTION_UNAVAILABLE"
                if snapshot_projection_status == "unavailable"
                else "CLAIMS_TVS_CURRENT_SNAPSHOT_COVERAGE_PARTIAL" if partial else None
            ),
            limitation_message=" ".join(limitations),
        )
        data = DashboardClaimsVerificationOversightData(
            total_logical_claims=total_logical_claims,
            lifecycle_counts=lifecycle_counts,
            claim_type_counts=claim_type_counts,
            current_hash_matched_snapshot_count=current_hash_matched_count,
            no_current_hash_matched_snapshot_count=no_current_hash_matched_count,
            snapshot_revision_status_counts=snapshot_revision_status_counts,
            no_immutable_revision_count=no_immutable_revision_count,
            latest_revision_hash_mismatch_count=latest_revision_hash_mismatch_count,
            canonical_claim_hash_unavailable_count=canonical_claim_hash_unavailable_count,
            current_claim_hash_missing_count=current_claim_hash_missing_count,
            legacy_snapshot_reference_count=legacy_snapshot_reference_count,
            tvs_available_count=tvs_available_count,
            verification_state_counts=verification_state_counts,
            verification_band_counts=verification_band_counts,
            snapshot_projection_status=snapshot_projection_status,
        )
        return ClaimsVerificationOversightSourceResult(source=source, data=data)
    except (SQLAlchemyError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        emit_event(
            "claims.oversight.adapter",
            "source_failed",
            error_class=type(exc).__name__,
            limitation_code="CLAIMS_TVS_OVERSIGHT_READ_FAILED",
        )
        source = _result(
            status="unavailable",
            limitation_code="CLAIMS_TVS_OVERSIGHT_READ_FAILED",
            limitation_message="The canonical current-claim and persisted TVS oversight aggregates could not be read or validated. No analytical values are reported.",
            retrieved_at=_now_utc(),
        ).source
        return ClaimsVerificationOversightSourceResult(source=source, data=None)
