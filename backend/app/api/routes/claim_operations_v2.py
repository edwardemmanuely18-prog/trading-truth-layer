
from __future__ import annotations

from dataclasses import fields, is_dataclass, replace
from enum import Enum
from time import perf_counter
import re
from typing import Any, Mapping

from uuid import uuid4

import traceback
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from app.api.deps import (
    get_current_user,
    get_ucs_service,
    require_workspace_operator_or_owner,
)

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_workspace_access,
)

from app.services.claim_operations_v2.claim_governance import (
    ClaimGovernanceError,
    ClaimGovernanceService,
)

from app.core.db import get_db
from app.models.user import User
from app.models.claim_governance import UCSClaimGovernanceRecord
from app.services.claim_operations_v2.models import AuthorityApplicability, PILLAR_DEFINITIONS
from app.services.claim_operations_v2.requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    requirement_profile_summary_matches,
    resolve_authority_requirement,
)
from app.services.claim_operations_v2.authority_ontology import AUTHORITY_ONTOLOGY_VERSION, normalize_authority_instrument, normalize_authority_type
from app.services.claim_operations_v2 import (
    AuthorityModel,
    ClaimOperationsService,
    ClaimScope,
    ClaimType,
    ClaimLifecycle,
    ConsumerProfile,
    AuthorityType,
    AuthorityBasis,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
    AuthorityStatus,
    MaterialityLevel,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
    FreshnessRevalidationPolicy,
)

from app.services.investigation_center_v2 import InvestigationCenterService

from app.services.source_environment import normalize_source_environment_scope

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationError,
    ClaimMaterializationService,
)
from app.services.temporal_trust_v2 import TemporalTrustService
from app.services.claim_operations_v2.source_metric_intelligence import (
    REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
)
from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type

router = APIRouter(
    tags=["UCS V2"],
)

_MATERIALIZATION_EXECUTOR = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="ucs-materialization",
)
_MATERIALIZATION_PROGRESS: dict[str, dict[str, Any]] = {}
_MATERIALIZATION_PROGRESS_LOCK = threading.Lock()
_LIFECYCLE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ucs-lifecycle")
_LIFECYCLE_PROGRESS: dict[str, dict[str, Any]] = {}
_LIFECYCLE_PROGRESS_LOCK = threading.Lock()


def _metric_alternative_policy_ready_for_missing_requirements(
    evidence_state: Any,
    requirement_profile: Any = None,
) -> bool:
    """Return false when a relevant missing obligation has not been resolved.

    Missing evidence remains a lifecycle blocker, but it must not be treated as
    snapshot staleness. When a profile-required target is missing, preflight must
    rematerialize once if the source-metric alternative policy has not yet been
    evaluated on that target. Unknown or non-profile missing labels remain blocked
    by the normal lifecycle gate; they do not trigger an endless refresh loop.
    """
    if evidence_state is None:
        return False
    missing = tuple(getattr(evidence_state, "missing_required", ()) or ())
    if not missing:
        return True

    required_profile_targets: set[str] = set()
    for requirement in (getattr(requirement_profile, "requirements", ()) or ()):
        level = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", "")) or "").strip().upper()
        if level == "REQUIRED":
            target = canonical_evidence_type(getattr(requirement, "evidence_type", ""))
            if target:
                required_profile_targets.add(target)

    status = getattr(evidence_state, "requirement_status", {}) or {}
    if not isinstance(status, Mapping):
        status = {}
    normalized: dict[str, Mapping[str, Any]] = {}
    for key, row in status.items():
        if isinstance(row, Mapping):
            target = canonical_evidence_type(key)
            if target:
                normalized[target] = row

    for raw_requirement in missing:
        target = canonical_evidence_type(raw_requirement)
        # No target requirement means there is no configured permission for a
        # metric alternative. Keep the gate fail-closed, but don't refresh forever.
        if not target or target not in required_profile_targets:
            continue
        row = normalized.get(target)
        resolution = row.get("source_metric_alternative_resolution") if isinstance(row, Mapping) else None
        if not isinstance(resolution, Mapping):
            return False
        if resolution.get("policy_version") != REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION:
            return False
    return True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _set_materialization_progress(
    operation_id: str,
    payload: Mapping[str, Any],
) -> None:
    with _MATERIALIZATION_PROGRESS_LOCK:
        current = dict(_MATERIALIZATION_PROGRESS.get(operation_id) or {})
        current.update(dict(payload))
        current["operation_id"] = operation_id
        current["updated_at"] = _now_iso()
        _MATERIALIZATION_PROGRESS[operation_id] = current


def _get_materialization_progress(
    operation_id: str,
) -> dict[str, Any] | None:
    with _MATERIALIZATION_PROGRESS_LOCK:
        value = _MATERIALIZATION_PROGRESS.get(operation_id)
        return dict(value) if value is not None else None


def _set_lifecycle_progress(operation_id: str, payload: Mapping[str, Any]) -> None:
    with _LIFECYCLE_PROGRESS_LOCK:
        current = dict(_LIFECYCLE_PROGRESS.get(operation_id) or {})
        current.update(dict(payload))
        current["operation_id"] = operation_id
        current["updated_at"] = _now_iso()
        _LIFECYCLE_PROGRESS[operation_id] = current


def _get_lifecycle_progress(operation_id: str) -> dict[str, Any] | None:
    with _LIFECYCLE_PROGRESS_LOCK:
        value = _LIFECYCLE_PROGRESS.get(operation_id)
        return dict(value) if value is not None else None


class UCSClaimLifecycleProgressResponse(BaseModel):
    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: str
    action: str
    status: str = "QUEUED"
    operation_id: str
    progress_percent: int = 0
    stage: str = "Preparing lifecycle update"
    stage_index: int = 0
    stage_count: int = 5
    message: str | None = None
    error: str | None = None
    snapshot_id: str | None = None
    lifecycle: str | None = None
    visibility: str | None = None
    mutable: bool | None = None
    terminal: bool | None = None
    navigation: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)



def require_ucs_workspace_access(
    access: V2WorkspaceAuthorization = Depends(
        require_v2_workspace_access,
    ),
) -> V2WorkspaceAuthorization:
    """
    V2 canonical UCS workspace authorization boundary.

    Retains the existing dependency name so the large UCS route surface
    does not require a route-by-route rename, while delegating authorization
    to the V2 authorization domain.
    """
    return access



def _lifecycle_progress_response(progress: Mapping[str, Any]) -> "UCSClaimLifecycleProgressResponse":
    return UCSClaimLifecycleProgressResponse(
        workspace_id=int(progress["workspace_id"]),
        claim_id=int(progress["claim_id"]),
        version_number=int(progress["version_number"]),
        claim_type=str(progress.get("claim_type") or "UNKNOWN"),
        action=str(progress.get("action") or "lifecycle"),
        status=str(progress.get("status") or "QUEUED"),
        operation_id=str(progress.get("operation_id")),
        progress_percent=int(progress.get("progress_percent", 0) or 0),
        stage=str(progress.get("stage") or "Preparing lifecycle update"),
        stage_index=int(progress.get("stage_index", 0) or 0),
        stage_count=int(progress.get("stage_count", 5) or 5),
        message=progress.get("message"),
        error=progress.get("error"),
        snapshot_id=progress.get("snapshot_id"),
        lifecycle=progress.get("lifecycle"),
        visibility=progress.get("visibility"),
        mutable=progress.get("mutable"),
        terminal=progress.get("terminal"),
        navigation={
            "internal_claim_path": f"/workspace/{progress['workspace_id']}/ucs/{progress['claim_id']}",
        },
        metadata={
            "operation": f"LIFECYCLE_{str(progress.get('action') or '').upper()}",
            "progress_transport": "PROCESS_LOCAL",
        },
    )


def _find_running_materialization(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any] | None:
    with _MATERIALIZATION_PROGRESS_LOCK:
        for value in reversed(tuple(_MATERIALIZATION_PROGRESS.values())):
            if (
                int(value.get("workspace_id", -1)) == workspace_id
                and int(value.get("claim_id", -1)) == claim_id
                and int(value.get("version_number", -1)) == version_number
                and value.get("status") in {"QUEUED", "RUNNING"}
            ):
                return dict(value)
    return None


def _materialization_progress_response(
    progress: Mapping[str, Any],
) -> "UCSClaimMaterializationResponse":
    return UCSClaimMaterializationResponse(
        workspace_id=int(progress["workspace_id"]),
        claim_id=int(progress["claim_id"]),
        version_number=int(progress["version_number"]),
        claim_type=str(progress.get("claim_type") or "UNKNOWN"),
        status=str(progress.get("status") or "QUEUED"),
        operation_id=str(progress.get("operation_id")),
        progress_percent=int(progress.get("progress_percent", 0) or 0),
        stage=str(progress.get("stage") or "Preparing institutional materialization"),
        stage_index=int(progress.get("stage_index", 0) or 0),
        stage_count=int(progress.get("stage_count", 13) or 13),
        message=progress.get("message"),
        error=progress.get("error"),
        snapshot_id=progress.get("snapshot_id"),
        generated_at=progress.get("generated_at"),
        elapsed_seconds=progress.get("elapsed_seconds"),
        navigation={
            "internal_claim_path": f"/workspace/{progress['workspace_id']}/ucs/{progress['claim_id']}",
            "library_path": f"/workspace/{progress['workspace_id']}/claim-operations/library",
        },
        metadata={
            "operation": "MATERIALIZE_CLAIM",
            "progress_transport": "PROCESS_LOCAL",
            "phase": progress.get("phase"),
            "started_at": progress.get("started_at"),
            "updated_at": progress.get("updated_at"),
            **(dict(progress.get("metadata") or {}) if isinstance(progress.get("metadata"), Mapping) else {}),
        },
    )


def _run_materialization_operation(
    *,
    operation_id: str,
    claim: Any,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: ClaimType,
    scope: Any,
) -> None:
    db_generator = get_db()
    db: Session | None = None
    try:
        db = next(db_generator)
        claim_service = get_ucs_service(db=db)

        def on_progress(event: Mapping[str, Any]) -> None:
            _set_materialization_progress(
                operation_id,
                {
                    **dict(event),
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "claim_type": claim_type.value,
                },
            )

        materializer = ClaimMaterializationService(
            claim_service=claim_service,
            governance_service=ClaimGovernanceService(db),
            temporal_trust_service=TemporalTrustService(db),
            investigation_service=InvestigationCenterService(db),
        )
        materialized = materializer.materialize(
            claim=claim,
            workspace=None,
            claim_type=claim_type,
            scope=scope,
            progress_callback=on_progress,
            require_temporal_trust=False,
        )

        completion_status = str(
            materialized.metadata.get("completion_status")
            or "COMPLETED"
        )
        completion_message = str(
            materialized.metadata.get("completion_message")
            or "Canonical Plane B snapshot persisted. Refreshing the institutional state."
        )

        _set_materialization_progress(
            operation_id,
            {
                "status": completion_status,
                "progress_percent": 100,
                "phase": "completed",
                "stage": "Materialization complete",
                "stage_index": 13,
                "stage_count": 13,
                "message": completion_message,
                "snapshot_id": materialized.composite_snapshot_id,
                "generated_at": materialized.generated_at,
                "elapsed_seconds": materialized.elapsed_seconds,
            },
        )
    except Exception as exc:
        traceback.print_exc()
        current = _get_materialization_progress(operation_id) or {}
        _set_materialization_progress(
            operation_id,
            {
                "status": "FAILED",
                "progress_percent": int(current.get("progress_percent", 0) or 0),
                "phase": current.get("phase", "failed"),
                "stage": "Materialization failed",
                "message": str(exc),
                "error": str(exc),
            },
        )
    finally:
        try:
            if db is not None:
                db.close()
        finally:
            try:
                next(db_generator)
            except StopIteration:
                pass
            except Exception:
                pass


def _run_lifecycle_operation(
    *,
    operation_id: str,
    action: str,
    claim: Any,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: ClaimType,
    scope: Any,
    actor_id: str,
    reason: str | None,
) -> None:
    db_generator = get_db()
    db: Session | None = None
    try:
        db = next(db_generator)
        claim_service = get_ucs_service(db=db)

        def emit(**payload: Any) -> None:
            _set_lifecycle_progress(operation_id, {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": claim_type.value,
                "action": action,
                **payload,
            })

        emit(
            status="RUNNING",
            progress_percent=10,
            stage="Preparing lifecycle update",
            stage_index=1,
            stage_count=5,
            message=f"Preparing {action.title()}.",
        )

        temporal = TemporalTrustService(db).get_claim_temporal_state(
            workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
        )
        temporal_revalidation_required = bool(
            getattr(temporal, "revalidation_required", False)
        )
        if temporal_revalidation_required:
            emit(
                status="RUNNING",
                progress_percent=11,
                stage="Lifecycle preflight · refreshing required evidence state",
                stage_index=1,
                stage_count=5,
                message=(
                    "Temporal Trust reports revalidation required. Refreshing the canonical "
                    "Registry-to-TVS snapshot before deciding whether the lifecycle action remains blocked."
                ),
            )

        # Lifecycle verification must never evaluate a stale Plane-B snapshot.
        # The lifecycle gate is intentionally fail-closed, so the correct repair
        # boundary is Claim Operations: before invoking the guarded transition,
        # inspect the exact persisted claim/version and make sure a canonical
        # snapshot exists and, when the claim contract requires authority, that
        # its authority materialization is current.
        #
        # This is deliberately conditional. Existing fully-ready snapshots are
        # reused; the expensive Registry -> CNS -> TPS/DAS -> Reasoning -> TVS
        # materialization pipeline is executed here only when the lifecycle gate
        # would otherwise be asked to evaluate missing/stale Plane-B state.
        preflight = claim_service.load_claim_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=claim_type,
            load_snapshot=True,
        )
        if not preflight.found or preflight.claim is None:
            raise RuntimeError(
                "Lifecycle preflight could not reload the exact canonical claim/version."
            )

        preflight_claim = preflight.claim
        preflight_authority = getattr(
            getattr(preflight_claim, "specification", None),
            "authority_model",
            None,
        )
        from app.services.claim_operations_v2.claim_context import ClaimContextBuilder
        preflight_context = ClaimContextBuilder.from_existing_claim(preflight_claim)
        authority_decision = resolve_authority_requirement(
            preflight_context.requested_authority,
            preflight_context.evidence_requirements,
            preflight_context.sufficiency_rules,
        )
        canonical_authority_required = authority_decision.required is True

        snapshot_bundle = preflight.snapshot_bundle
        # Carry forward the exact, preflight-approved Plane-B calculation outputs
        # as the source for lifecycle-aware TVS recomputation after the state change.
        lifecycle_source_bundle = snapshot_bundle
        # Currentness belongs to the assembled canonical state and its persisted
        # source-snapshot metadata, not to CanonicalSnapshotBundle itself (which
        # has no top-level stale/revalidation fields). Reassemble from the exact
        # current bundle so the shared currentness semantics are applied even to
        # snapshots created before this lifecycle fix.
        preflight_state = (
            claim_service.assemble_from_snapshot_bundle(preflight_claim, bundle=snapshot_bundle)
            if snapshot_bundle is not None else None
        )

        metadata_stale = False
        metadata_revalidation_required = False
        if snapshot_bundle is not None:
            for meta_name in ("evidence_meta", "performance_meta", "verification_meta"):
                source_meta = getattr(snapshot_bundle, meta_name, None)
                if source_meta is None:
                    continue
                availability = str(getattr(getattr(source_meta, "availability", None), "value", getattr(source_meta, "availability", "")) or "").strip().upper()
                metadata_stale = metadata_stale or bool(getattr(source_meta, "stale", False)) or availability in {"STALE", "INVALID"}
                metadata_revalidation_required = metadata_revalidation_required or bool(getattr(source_meta, "revalidation_required", False))
        cache_status = str(getattr(getattr(preflight, "cache_status", None), "value", getattr(preflight, "cache_status", "")) or "").strip().upper()
        snapshot_marked_stale = (
            bool(getattr(preflight_state, "stale", False))
            or metadata_stale
            or cache_status in {"STALE", "INVALID"}
        )
        snapshot_revalidation_required = (
            bool(getattr(preflight_state, "revalidation_required", False))
            or metadata_revalidation_required
        )
        metric_alternative_policy_ready = _metric_alternative_policy_ready_for_missing_requirements(
            getattr(preflight_state, "evidence", None),
            preflight_context.evidence_requirements,
        )
        # Refresh if Temporal Trust or the canonical snapshot is stale, or if a
        # missing required obligation has not yet been evaluated by the current
        # claim-wide metric-alternative producer. Missing evidence itself remains
        # a lifecycle blocker; it is not conflated with snapshot currentness.
        # stale. Metric alternatives never clear true source freshness or a
        # persisted snapshot invalidation marker.
        claim = preflight_claim
        authority_materialization = (
            snapshot_bundle.governance_metadata.get("authority_materialization")
            if snapshot_bundle is not None
            and isinstance(
                getattr(snapshot_bundle, "governance_metadata", None),
                Mapping,
            )
            else None
        )
        if not isinstance(authority_materialization, Mapping):
            authority_materialization = {}

        authority_status = str(
            authority_materialization.get("status") or ""
        ).strip().upper()
        authority_ready = authority_status in {
            "NOT_REQUIRED",
            "MATERIALIZED",
            "ESTABLISHED",
            "COMPLETED",
            "SATISFIED",
            "CANONICAL_SUPPLIED",
        }
        snapshot_requirement_policy_version = str(
            authority_materialization.get("requirement_policy_version") or ""
        )
        snapshot_authority_ontology_version = str(
            authority_materialization.get("authority_ontology_version") or ""
        )
        stored_requirement_profile_summary = authority_materialization.get("requirement_profile_summary")
        preflight_evidence = getattr(preflight_state, "evidence", None)
        preflight_requirement_activations = getattr(preflight_evidence, "requirement_status", {}) or {}
        requirement_summary_ready = requirement_profile_summary_matches(
            stored_requirement_profile_summary,
            preflight_context.evidence_requirements,
            activations=(
                preflight_requirement_activations
                if isinstance(preflight_requirement_activations, Mapping)
                else {}
            ),
        )

        needs_full_materialization = (
            temporal_revalidation_required
            or snapshot_bundle is None
            or snapshot_marked_stale
            or snapshot_revalidation_required
            or snapshot_requirement_policy_version != REQUIREMENT_POLICY_VERSION
            or snapshot_authority_ontology_version != AUTHORITY_ONTOLOGY_VERSION
            or not requirement_summary_ready
            or not metric_alternative_policy_ready
            or (canonical_authority_required and not authority_ready)
        )

        print(
            "[UCS DEBUG][LIFECYCLE][PREFLIGHT]",
            {
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": claim_type.value,
                "snapshot_present": snapshot_bundle is not None,
                "snapshot_marked_stale": snapshot_marked_stale,
                "metadata_revalidation_required": metadata_revalidation_required,
                "snapshot_revalidation_required": snapshot_revalidation_required,
                "temporal_revalidation_required": temporal_revalidation_required,
                "canonical_authority_required": canonical_authority_required,
                "authority_status": authority_status or "UNESTABLISHED",
                "authority_applicability": authority_decision.applicability,
                "authority_requirement_state": authority_decision.state,
                "authority_requirement_source": authority_decision.source,
                "authority_ready": authority_ready,
                "snapshot_requirement_policy_version": snapshot_requirement_policy_version,
                "current_requirement_policy_version": REQUIREMENT_POLICY_VERSION,
                "snapshot_authority_ontology_version": snapshot_authority_ontology_version,
                "current_authority_ontology_version": AUTHORITY_ONTOLOGY_VERSION,
                "requirement_summary_ready": requirement_summary_ready,
                "stored_requirement_summary_policy_version": (
                    stored_requirement_profile_summary.get("policy_version")
                    if isinstance(stored_requirement_profile_summary, Mapping)
                    else "MISSING"
                ),
                "requirement_summary_comparison": (
                    "EXACT_MATCH" if requirement_summary_ready else "CONTENT_MISMATCH_OR_MISSING"
                ),
                "metric_alternative_policy_ready": metric_alternative_policy_ready,
                "current_metric_alternative_policy_version": REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
                "needs_full_materialization": needs_full_materialization,
            },
            flush=True,
        )

        if needs_full_materialization:
            emit(
                status="RUNNING",
                progress_percent=12,
                stage=(
                    "Lifecycle preflight · canonical materialization"
                    if snapshot_bundle is not None
                    else "Lifecycle preflight · initial canonical materialization"
                ),
                stage_index=1,
                stage_count=5,
                message=(
                    "Refreshing the canonical Plane B snapshot before lifecycle authorization."
                ),
            )

            def preflight_progress_callback(event: Mapping[str, Any]) -> None:
                raw = int(event.get("progress_percent", 0) or 0)
                emit(
                    status="RUNNING",
                    progress_percent=min(28, 12 + int(raw * 0.16)),
                    stage=f"{action.title()} preflight · {event.get('stage') or 'Materializing institutional state'}",
                    stage_index=1,
                    stage_count=5,
                    message=event.get("message"),
                    snapshot_id=event.get("snapshot_id"),
                )

            materializer = ClaimMaterializationService(
                claim_service=claim_service,
                governance_service=ClaimGovernanceService(db),
                temporal_trust_service=TemporalTrustService(db),
                investigation_service=InvestigationCenterService(db),
            )
            materialized = materializer.materialize(
                claim=preflight_claim,
                workspace=None,
                claim_type=claim_type,
                scope=scope,
                progress_callback=preflight_progress_callback,
                require_temporal_trust=True,
            )

            # save_snapshot() is the canonical persistence/cache boundary. Reload
            # the exact version again so the subsequent lifecycle gate sees the
            # freshly persisted Plane-B authority materialization rather than the
            # preflight object's transient state.
            preflight_after_materialization = claim_service.load_claim_state(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                claim_type=claim_type,
                load_snapshot=True,
            )
            if not preflight_after_materialization.found or preflight_after_materialization.claim is None:
                raise RuntimeError(
                    "Lifecycle preflight materialization completed, but the canonical claim/version could not be reloaded."
                )

            # Use the exact reloaded claim/version that corresponds to the
            # snapshot just materialized, not the preflight caller's stale object.
            claim = preflight_after_materialization.claim
            materialized_bundle = preflight_after_materialization.snapshot_bundle
            lifecycle_source_bundle = materialized_bundle
            # Refresh Temporal Trust after the canonical Registry/CNS/TPS/DAS/
            # Reasoning/TVS materialization. The state captured before the refresh
            # may describe the snapshot we just replaced; re-use only the current
            # status when the lifecycle-sensitive snapshot is refreshed below.
            temporal = TemporalTrustService(db).get_claim_temporal_state(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            if bool(getattr(temporal, "revalidation_required", False)):
                raise RuntimeError(
                    "Lifecycle preflight refreshed the canonical evidence snapshot, "
                    "but Temporal Trust still reports unresolved revalidation. Review "
                    "the remaining revalidation conditions before retrying the lifecycle action."
                )
            materialized_authority = (
                materialized_bundle.governance_metadata.get("authority_materialization")
                if materialized_bundle is not None
                and isinstance(
                    getattr(materialized_bundle, "governance_metadata", None),
                    Mapping,
                )
                else None
            )
            materialized_authority = (
                materialized_authority
                if isinstance(materialized_authority, Mapping)
                else {}
            )
            materialized_authority_status = str(
                materialized_authority.get("status") or ""
            ).strip().upper()
            materialized_state = (
                claim_service.assemble_from_snapshot_bundle(claim, bundle=materialized_bundle)
                if materialized_bundle is not None else None
            )
            materialized_evidence = getattr(materialized_state, "evidence", None)
            materialized_activations = getattr(materialized_evidence, "requirement_status", {}) or {}
            materialized_requirement_summary = materialized_authority.get("requirement_profile_summary")
            materialized_requirement_context = ClaimContextBuilder.from_existing_claim(claim)
            materialized_requirement_summary_ready = requirement_profile_summary_matches(
                materialized_requirement_summary,
                materialized_requirement_context.evidence_requirements,
                activations=materialized_activations if isinstance(materialized_activations, Mapping) else {},
            )
            print(
                "[UCS DEBUG][LIFECYCLE][REQUIREMENT_SUMMARY_REVALIDATION]",
                {
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "policy_version": (
                        materialized_requirement_summary.get("policy_version")
                        if isinstance(materialized_requirement_summary, Mapping) else "MISSING"
                    ),
                    "summary_matches_current_profile": materialized_requirement_summary_ready,
                },
                flush=True,
            )
            if not materialized_requirement_summary_ready:
                raise RuntimeError(
                    "Lifecycle preflight refreshed the canonical snapshot, but the persisted requirement-profile "
                    "evaluation still does not match the exact reloaded claim profile and evidence activations. "
                    "Inspect REQUIREMENT_SUMMARY_REVALIDATION diagnostics before retrying the lifecycle action."
                )

            print(
                "[UCS DEBUG][LIFECYCLE][PREFLIGHT_COMPLETE]",
                {
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "claim_type": claim_type.value,
                    "snapshot_id": getattr(
                        materialized_bundle, "snapshot_id", None
                    )
                    or getattr(materialized, "composite_snapshot_id", None),
                    "authority_status": materialized_authority_status or "UNESTABLISHED",
                    "authority_basis_count": len(
                        materialized_authority.get("authority_bases") or ()
                    ),
                },
                flush=True,
            )
        else:
            emit(
                status="RUNNING",
                progress_percent=20,
                stage="Lifecycle preflight · canonical snapshot ready",
                stage_index=1,
                stage_count=5,
                message="The existing canonical Plane-B snapshot satisfies lifecycle preflight requirements.",
                snapshot_id=getattr(snapshot_bundle, "snapshot_id", None),
            )

        transition_fn = getattr(claim_service, action)
        transition_result = transition_fn(claim, actor_id=actor_id, reason=reason)
        transitioned = transition_result.claim
        emit(status="RUNNING", progress_percent=30, stage=f"{action.title()} transition created", stage_index=2, stage_count=5, message="Persisting the canonical lifecycle state.")

        audit_event = getattr(transition_result, "audit_event", None)
        audit_source_event_id = None
        if audit_event is not None:
            audit_source_event_id = (
                f"{getattr(audit_event, 'event_type', 'claim_lifecycle')}:"
                f"{workspace_id}:{claim_id}:"
                f"{getattr(transitioned.specification.identity, 'version_number', 'unknown')}:"
                f"{getattr(audit_event, 'claim_hash', None) or transitioned.lineage.claim_hash or 'UNHASHED'}"
            )

        persisted = claim_service.persist_claim(
            claim=transitioned,
            audit_event=audit_event,
            audit_source_event_id=audit_source_event_id,
            invalidate_snapshot_cache=False,
        )
        emit(
            status="RUNNING", progress_percent=50, stage="Lifecycle state persisted", stage_index=3, stage_count=5,
            message="The canonical lifecycle state is persisted; refreshing lifecycle-sensitive TVS state from the existing canonical inputs.",
            lifecycle=persisted.lifecycle.lifecycle.value, visibility=persisted.lifecycle.visibility.value,
            mutable=persisted.lifecycle.mutable, terminal=persisted.lifecycle.terminal,
        )

        def progress_callback(event: Mapping[str, Any]) -> None:
            raw = int(event.get("progress_percent", 0) or 0)
            emit(
                status="RUNNING",
                progress_percent=min(82, 50 + int(raw * 0.32)),
                stage=f"{action.title()} · {event.get('stage') or 'Materializing institutional state'}",
                stage_index=3,
                stage_count=5,
                message=event.get("message"),
                snapshot_id=event.get("snapshot_id"),
            )

        # The lifecycle transition has changed the canonical claim context.
        # TVS consumes that context (including lifecycle, governance history and
        # current claim-scoped evidence), so re-run TVS and downstream projection
        # from the existing canonical inputs. Reuse the persisted TPS/DAS outputs
        # and their calculation-run ID when available; do not reacquire provider
        # data or recalculate those engines for a governance-only transition.
        # ClaimMaterializationService reads the dedicated governance producer
        # after the transition has been persisted, so it sees the latest lifecycle
        # audit event without a duplicate history query here.
        reuse_inputs = ClaimMaterializationService.lifecycle_reuse_inputs(
            lifecycle_source_bundle
        )
        emit(
            status="RUNNING",
            progress_percent=55,
            stage=f"{action.title()} · recomputing lifecycle-aware TVS",
            stage_index=3,
            stage_count=5,
            message=(
                "Re-evaluating TVS against the transitioned claim and latest governance history; "
                "reusing the persisted TPS/DAS calculations and canonical Registry evidence where available."
            ),
            snapshot_id=getattr(lifecycle_source_bundle, "composite_snapshot_id", None),
        )

        materializer = ClaimMaterializationService(
            claim_service=claim_service,
            governance_service=ClaimGovernanceService(db),
            temporal_trust_service=TemporalTrustService(db),
            investigation_service=InvestigationCenterService(db),
        )
        materialized = materializer.materialize(
            claim=persisted,
            workspace=None,
            claim_type=claim_type,
            scope=scope,
            snapshot_id=getattr(lifecycle_source_bundle, "composite_snapshot_id", None),
            progress_callback=progress_callback,
            require_temporal_trust=True,
            **reuse_inputs,
        )
        if materialized.tvs_certificate is None:
            raise RuntimeError(
                "Lifecycle rematerialization completed without producing a fresh TVS certificate; "
                "the previous score was not silently reused."
            )

        snapshot_id = materialized.composite_snapshot_id
        tps_reused = bool(materialized.metadata.get("tps_reused_from_prior_calculation"))
        das_reused = bool(materialized.metadata.get("das_reused_from_prior_calculation"))
        previous_verification = getattr(lifecycle_source_bundle, "verification", None)
        current_verification = materialized.tvs_certificate
        print(
            "[UCS DEBUG][LIFECYCLE][TVS_RECOMPUTED]",
            {
                "claim_id": claim_id,
                "version_number": version_number,
                "action": action,
                "previous_certificate_id": ClaimMaterializationService._read_value(
                    previous_verification, "certificate_id", default=None
                ),
                "current_certificate_id": ClaimMaterializationService._read_value(
                    current_verification, "certificate_id", "verification_certificate_id", default=None
                ),
                "previous_score": ClaimMaterializationService._read_value(
                    previous_verification, "verification_score", "score", default=None
                ),
                "current_score": ClaimMaterializationService._read_value(
                    current_verification, "verification_score", "score", default=None
                ),
                "current_band": ClaimMaterializationService._read_value(
                    current_verification, "verification_band", "band", default=None
                ),
                "current_generated_at": ClaimMaterializationService._read_value(
                    current_verification, "generated_at", "issued_at", default=None
                ),
                "tps_reused": tps_reused,
                "das_reused": das_reused,
                "calculation_run_id": materialized.calculation_run_id,
            },
            flush=True,
        )
        tps_status = (
            "reused"
            if tps_reused
            else "recomputed"
            if materialized.metadata.get("tps_required")
            else "not required for this claim type"
        )
        das_status = (
            "reused"
            if das_reused
            else "recomputed"
            if materialized.metadata.get("das_available")
            else "not available from the prior snapshot"
        )
        lifecycle_message = (
            "Lifecycle state persisted and TVS was recomputed for the transitioned claim. "
            f"TPS: {tps_status}; DAS: {das_status}. No provider acquisition was re-run."
        )
        emit(
            status="RUNNING",
            progress_percent=90,
            stage=f"{action.title()} · lifecycle-aware TVS persisted",
            stage_index=4,
            stage_count=5,
            message=lifecycle_message,
            snapshot_id=snapshot_id,
        )

        final_claim = claim_service.load_claim_state(
            workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, load_snapshot=False
        ).claim or persisted
        emit(
            status="COMPLETED", progress_percent=100, stage=f"{action.title()} complete", stage_index=5, stage_count=5,
            message=lifecycle_message,
            snapshot_id=snapshot_id, lifecycle=final_claim.lifecycle.lifecycle.value,
            visibility=final_claim.lifecycle.visibility.value, mutable=final_claim.lifecycle.mutable, terminal=final_claim.lifecycle.terminal,
        )
    except Exception as exc:
        traceback.print_exc()
        current = _get_lifecycle_progress(operation_id) or {}
        _set_lifecycle_progress(operation_id, {**current, "status": "FAILED", "progress_percent": int(current.get("progress_percent", 0) or 0), "stage": f"{action.title()} failed", "message": str(exc), "error": str(exc), "stage_count": 5})
    finally:
        if db is not None:
            try: db.close()
            except Exception: pass
        try: next(db_generator)
        except Exception: pass


@router.get(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/lifecycle/status/{operation_id}",
    response_model=UCSClaimLifecycleProgressResponse,
)
def get_ucs_claim_lifecycle_status(
    workspace_id: int, claim_id: int, operation_id: str, version_number: int | None = Query(default=None, ge=1),
    _: Any = Depends(require_ucs_workspace_access),
) -> UCSClaimLifecycleProgressResponse:
    progress = _get_lifecycle_progress(operation_id)
    if progress is None or int(progress.get("workspace_id", -1)) != workspace_id or int(progress.get("claim_id", -1)) != claim_id:
        raise HTTPException(status_code=404, detail="Lifecycle operation not found")
    if version_number is not None and int(progress.get("version_number", -1)) != version_number:
        raise HTTPException(status_code=404, detail="Lifecycle operation not found")
    return _lifecycle_progress_response(progress)


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/lifecycle/start/{action}",
    response_model=UCSClaimLifecycleProgressResponse,
)
def start_ucs_claim_lifecycle_async(
    workspace_id: int,
    claim_id: int,
    action: str,
    version_number: int | None = Query(default=None, ge=1),
    reason: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    db: Session = Depends(get_db),
) -> UCSClaimLifecycleProgressResponse:
    action = str(action).strip().lower()
    if action not in {"verify", "publish", "lock"}:
        raise HTTPException(status_code=422, detail="Unsupported lifecycle action.")

    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        load_snapshot=False,
    )
    if not result.found or result.claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    claim = result.claim
    canonical_version = claim.specification.identity.version_number
    # Do not perform the Temporal Trust preflight synchronously on the click
    # request. The lifecycle worker already performs this same governed check
    # before executing the transition. Keeping the preflight only in the worker
    # makes the POST an immediate queue acknowledgement while preserving the
    # fail-closed lifecycle decision.
    operation_id = f"lifecycle-{action}-{uuid4().hex}"
    queued = {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": canonical_version,
        "claim_type": claim.specification.claim_type.value,
        "action": action,
        "status": "QUEUED",
        "progress_percent": 0,
        "stage": "Queued",
        "stage_index": 0,
        "stage_count": 5,
        "message": f"{action.title()} has been queued.",
    }
    _set_lifecycle_progress(operation_id, queued)
    _LIFECYCLE_EXECUTOR.submit(
        _run_lifecycle_operation,
        operation_id=operation_id,
        action=action,
        claim=claim,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=canonical_version,
        claim_type=claim.specification.claim_type,
        scope=claim.specification.scope,
        actor_id=str(current_user.id),
        reason=reason,
    )
    return _lifecycle_progress_response({**queued, "operation_id": operation_id})


REVIEW_ASSESSMENT_ALIASES: dict[str, str] = {
    "SUPPORTS": "SUPPORTS_CLAIM",
    "SUPPORTS_CLAIM": "SUPPORTS_CLAIM",
    "PARTIALLY_SUPPORTS": "PARTIALLY_SUPPORTS_CLAIM",
    "PARTIALLY_SUPPORTS_CLAIM": "PARTIALLY_SUPPORTS_CLAIM",
    "INCONCLUSIVE": "INCONCLUSIVE",
    "PARTIALLY_CONTRADICTS": "PARTIALLY_CONTRADICTS_CLAIM",
    "PARTIALLY_CONTRADICTS_CLAIM": "PARTIALLY_CONTRADICTS_CLAIM",
    "CONTRADICTS": "CONTRADICTS_CLAIM",
    "CONTRADICTS_CLAIM": "CONTRADICTS_CLAIM",
}

REVIEW_ASSESSMENTS: frozenset[str] = frozenset(
    REVIEW_ASSESSMENT_ALIASES.values()
)


def _canonical_review_assessment(value: Any) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper()
    token = token.replace("-", "_")
    token = re.sub(r"\s+", "_", token)
    return REVIEW_ASSESSMENT_ALIASES.get(token)


class UCSClaimInventoryResponse(BaseModel):
    """Stable workspace-level canonical UCS V2 claim inventory."""

    workspace_id: int
    total: int
    claims: list[dict[str, Any]]
    metadata: dict[str, Any]


class UCSClaimLibraryResponse(BaseModel):
    """Bounded, server-paginated Claim Library read model."""

    workspace_id: int
    total: int
    filtered_total: int
    page_size: int
    sort: str
    has_next: bool
    next_cursor: str | None = None
    claims: list[dict[str, Any]]
    metadata: dict[str, Any]


class UCSClaimRouteResponse(BaseModel):
    """
    Stable frontend-facing UCS V2 read contract.

    The route exposes one bounded claim-state document. It does not expose
    provider/database objects or invite consumers to calculate subsystem state.
    """

    claim: dict[str, Any]
    definition: dict[str, Any]
    state: dict[str, Any]
    composition: dict[str, Any]
    metadata: dict[str, Any]


class UCSFreshnessPolicyRequest(BaseModel):
    """Structured Plane-A freshness/revalidation authoring contract."""

    model_config = ConfigDict(extra="forbid")

    freshness_mode: str | None = None
    freshness_basis: str | None = None
    expected_freshness_seconds: int | None = Field(default=None, ge=1)
    evidence_age_limit_seconds: int | None = Field(default=None, ge=1)
    change_sensitivity: bool | None = None
    stale_policy: str | None = None
    event_triggers: list[str] = Field(default_factory=list)
    review_conditions: list[str] = Field(default_factory=list)
    revalidation_scope: list[str] = Field(default_factory=list)
    adaptive_monitoring: bool | None = None


class UCSEvidenceTemporalScopeRequest(BaseModel):
    """
    Canonical temporal definition for the evidence universe.

    This is deliberately separate from lifecycle timestamps.
    """

    mode: str = Field(
        ...,
        description=(
            "Evidence temporal mode: PERIOD, AS_OF, LOOKBACK, "
            "or ONGOING."
        ),
    )
    period_start: str | None = None
    period_end: str | None = None
    as_of_date: str | None = None
    lookback_value: int | None = Field(
        default=None,
        ge=1,
    )
    lookback_unit: str | None = None
    freshness_requirement: str | None = None
    freshness_policy: UCSFreshnessPolicyRequest | None = None
    temporal_notes: str | None = None


class UCSClaimScopeBoundaryRequest(BaseModel):
    boundary_type: str
    values: list[str] = Field(default_factory=list)
    mode: str = "INCLUDE"
    source: str | None = None
    required: bool = True
    notes: str | None = None


def _split_authoring_list(value: str | None) -> tuple[str, ...]:
    """Parse short, comma-delimited authoring fields such as consumers."""
    if not value:
        return ()
    return tuple(
        item.strip()
        for item in re.split(r"[,;\n]+", value)
        if item.strip()
    )


def _split_reliance_limitations(value: str | None) -> tuple[str, ...]:
    """Parse limitations only at explicit item boundaries; commas are prose."""
    if not value:
        return ()
    items = []
    for item in re.split(r"[;\r\n]+", value):
        cleaned = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s*", "", item).strip()
        if cleaned:
            items.append(cleaned)
    return tuple(items)


def _canonical_institutional_question(claim_type: Any) -> str:
    """Return the system-defined Plane A question for a claim type."""
    raw = getattr(claim_type, "value", claim_type)
    try:
        token = raw if isinstance(raw, ClaimType) else ClaimType(str(raw).strip().upper())
    except (TypeError, ValueError):
        return ""
    definition = PILLAR_DEFINITIONS.get(token)
    return str(getattr(definition, "institutional_question", "") or "").strip()


def _enum_value(enum_cls, value: str | None):
    if not value:
        return None
    token = str(value).strip().upper()
    try:
        return enum_cls(token)
    except ValueError:
        return None


class UCSCreateDraftClaimRequest(BaseModel):
    """
    Request contract for canonical UCS V2 draft creation.

    The route accepts the semantic definition authored by Claim Builder.
    """

    model_config = ConfigDict(extra="forbid")

    claim_type: ClaimType
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
    )

    institutional_question: str | None = None
    purpose: str | None = None
    business_context: str | None = None
    decision_supported: str | None = None
    consumers: str | None = None
    reliance_limits: str | None = None
    intended_consumers: list[str] = Field(default_factory=list)
    disclosure_class: str | None = None
    reliance_class: str | None = None
    portability: str | None = None
    reliance_limitations: list[str] = Field(default_factory=list)

    evidence_classes: str | None = None
    source_classes: str | None = None
    authority_requirements: str | None = None
    authority_applicability: str | None = None
    independence_requirements: str | None = None
    required_authority_classes: list[str] = Field(default_factory=list)
    preferred_authority_classes: list[str] = Field(default_factory=list)
    required_authority_types: list[str] = Field(default_factory=list)
    preferred_authority_types: list[str] = Field(default_factory=list)
    authority_bases: list[dict[str, Any]] = Field(default_factory=list)
    coverage_requirements: str | None = None
    verification_depth: str | None = None
    evidence_quality_notes: str | None = None

    temporal_scope: UCSEvidenceTemporalScopeRequest

    evidence_scope: str | None = None
    verification_method: str | None = None
    sufficiency_rules: str | None = None
    materiality_context: str | None = None
    materiality_basis: list[str] = Field(default_factory=list)
    decision_impact_dimensions: list[str] = Field(default_factory=list)
    material_findings: list[str] = Field(default_factory=list)
    materiality_level: str = "MODERATE"
    materiality_threshold_policy: str = "CLAIM_SPECIFIC"
    freshness_revalidation: str | None = None

    # Structured canonical scope inputs. Free-form evidence_scope remains
    # supported as scope notes for backward compatibility.
    entity_ids: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    member_ids: list[str] = Field(default_factory=list)
    asset_classes: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    strategies: list[str] = Field(default_factory=list)
    currencies: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    aggregation_level: str | None = None
    boundaries: list[UCSClaimScopeBoundaryRequest] = Field(default_factory=list)

    methodology_notes: str | None = None


class UCSUpdateDraftClaimRequest(BaseModel):
    """Editable user-authored fields for an existing DRAFT claim."""

    model_config = ConfigDict(extra="forbid")

    # When present, this list replaces the builder-managed source-environment
    # and institutional source-connection boundaries only. Other canonical
    # boundaries remain owned by the existing claim. An empty list clears both
    # builder-managed restrictions.
    boundaries: list[UCSClaimScopeBoundaryRequest] | None = None
    # Omitted preserves the existing account scope; [] explicitly means all eligible
    # provider accounts and keeps current Claim Builder ALL-mode semantics.
    account_ids: list[str] | None = None
    name: str = Field(..., min_length=1, max_length=255)
    institutional_question: str = Field(..., min_length=1)
    business_context: str | None = None
    decision_supported: str | None = None
    intended_consumers: list[str] = Field(default_factory=list)
    disclosure_class: str | None = None
    reliance_class: str | None = None
    portability: str | None = None
    reliance_limitations: list[str] = Field(default_factory=list)
    temporal_scope: UCSEvidenceTemporalScopeRequest
    evidence_scope: str | None = None


class UCSCreateDraftClaimResponse(BaseModel):
    """
    Stable response returned after a canonical UCS V2 draft is created.
    """

    claim: dict[str, Any]
    navigation: dict[str, Any]
    metadata: dict[str, Any]

class UCSClaimMaterializationResponse(BaseModel):
    """Stable synchronous/progress-aware materialization response."""

    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: str

    status: str = "COMPLETED"
    operation_id: str | None = None
    progress_percent: int = 100
    stage: str = "Materialization complete"
    stage_index: int = 13
    stage_count: int = 13
    message: str | None = None
    error: str | None = None

    snapshot_id: str | None = None
    generated_at: str | None = None
    elapsed_seconds: float | None = None

    eligibility: dict[str, Any] | None = None
    tps: dict[str, Any] | None = None
    das: dict[str, Any] | None = None
    cns: dict[str, Any] | None = None
    reasoning: dict[str, Any] | None = None
    tvs: dict[str, Any] | None = None

    navigation: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UCSClaimLifecycleResponse(BaseModel):
    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: str
    lifecycle: str
    visibility: str
    mutable: bool
    terminal: bool
    claim_hash: str | None = None
    verified_at: str | None = None
    published_at: str | None = None
    locked_at: str | None = None
    navigation: dict[str, Any]
    metadata: dict[str, Any]


class UCSClaimGovernanceRequest(BaseModel):
    status: str | None = None
    title: str | None = Field(default=None, max_length=255)
    summary: str = Field(..., min_length=1, max_length=10000)
    reason: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=10000)

    # Structured institutional identity. For reviews, name and professional
    # title are required by the canonical governance producer.
    person_name: str | None = Field(default=None, max_length=255)
    person_title: str | None = Field(default=None, max_length=255)
    organization: str | None = Field(default=None, max_length=255)
    reviewer_type: str | None = Field(default=None, max_length=128)
    independence_status: str | None = Field(default=None, max_length=64)

    # Review-only structured scoring inputs. Free text remains explanatory.
    assessment: str | None = Field(default=None, max_length=64)
    confidence: float | None = Field(default=None, ge=0.0, le=100.0)

    payload: dict[str, Any] = Field(default_factory=dict)


class UCSClaimGovernanceStatusRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=64)
    reason: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=10000)


def _json_safe(value: Any) -> Any:
    """
    Deterministic route serialization for canonical dataclasses/enums.

    No business calculation occurs here.
    """
    if value is None:
        return None

    if isinstance(
        value,
        Enum,
    ):
        return value.value

    if is_dataclass(value):
        return {
            field.name: _json_safe(
                getattr(value, field.name)
            )
            for field in fields(value)
        }

    if isinstance(value, dict):
        return {
            str(key): _json_safe(item)
            for key, item in value.items()
        }

    if isinstance(
        value,
        (list, tuple, set),
    ):
        return [
            _json_safe(item)
            for item in value
        ]

    if isinstance(
        value,
        (str, int, float, bool),
    ):
        return value

    if hasattr(
        value,
        "isoformat",
    ):
        try:
            return value.isoformat()
        except Exception:
            pass

    return str(value)


def _build_claim_payload(
    claim: Any,
    *,
    requested_claim_type: ClaimType | None,
) -> dict[str, Any]:
    specification = claim.specification
    identity = specification.identity

    actual_claim_type = specification.claim_type

    if (
        requested_claim_type is not None
        and actual_claim_type is not requested_claim_type
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "Requested claim_type does not match the canonical "
                "persisted UCS V2 claim."
            ),
        )

    lifecycle = claim.lifecycle

    return {
        "id": identity.claim_id,
        "claim_number": identity.claim_number,
        "workspace_id": identity.workspace_id,
        "name": specification.name,
        "claim_type": actual_claim_type.value,
        "layer": specification.layer.value,
        "pillar_number": specification.pillar_number,
        "purpose": specification.purpose,
        "institutional_question": (
            specification.institutional_question
        ),
        "business_context": specification.business_context,
        "decision_context": specification.decision_context,
        "version_number": identity.version_number,
        "root_claim_id": identity.root_claim_id,
        "parent_claim_id": identity.parent_claim_id,
        "version_relationship": (
            identity.version_relationship.value
        ),
        "lifecycle": lifecycle.lifecycle.value,
        "visibility": lifecycle.visibility.value,
        "mutable": lifecycle.mutable,
        "terminal": lifecycle.terminal,
        "claim_hash": getattr(
            getattr(claim, "lineage", None),
            "claim_hash",
            None,
        ),
        "performance_required": actual_claim_type.value in {
            "TRADING",
            "RISK",
            "FINANCIAL",
        },
        "primary_outputs": list(
            getattr(
                getattr(specification, "output_profile", None),
                "primary_outputs",
                (),
            )
            or ()
        ),
    }


def _build_composition_payload(
    claim: Any,
) -> dict[str, Any]:
    """
    Serialize the canonical UCS output composition.

    The persisted V2 claim may contain output_profile and
    chapter_composition either as dataclass/domain objects or as
    JSON dictionaries after a database round-trip. The API boundary
    must support both representations without reconstructing
    business state.
    """

    specification = claim.specification

    output_profile = getattr(
        specification,
        "output_profile",
        None,
    )

    if output_profile is None:
        return {
            "chapter_count": 0,
            "chapters": [],
            "primary_outputs": [],
            "primary_consumers": [],
            "source_domains": [],
        }

    def read_field(
        value: Any,
        name: str,
        default: Any = None,
    ) -> Any:
        if isinstance(value, dict):
            return value.get(name, default)

        return getattr(
            value,
            name,
            default,
        )

    composition = read_field(
        output_profile,
        "chapter_composition",
        None,
    )

    chapters: list[str] = []

    if composition is not None:
        chapter_keys = read_field(
            composition,
            "chapter_keys",
            None,
        )

        if chapter_keys is not None:
            chapters = [
                str(key)
                for key in chapter_keys
            ]
        else:
            chapter_values = read_field(
                composition,
                "chapters",
                (),
            )

            chapters = [
                (
                    getattr(
                        chapter,
                        "value",
                        None,
                    )
                    if not isinstance(
                        chapter,
                        dict,
                    )
                    else chapter.get(
                        "value",
                        chapter.get(
                            "name",
                            str(chapter),
                        ),
                    )
                )
                for chapter in chapter_values
            ]

            chapters = [
                str(chapter)
                for chapter in chapters
            ]

    return {
        "chapter_count": len(chapters),
        "chapters": chapters,
        "title": read_field(
            output_profile,
            "title",
        ),
        "purpose": read_field(
            output_profile,
            "purpose",
        ),
        "institutional_question": read_field(
            output_profile,
            "institutional_question",
        ),
        "primary_outputs": list(
            read_field(
                output_profile,
                "primary_outputs",
                (),
            )
            or ()
        ),
        "primary_consumers": list(
            read_field(
                output_profile,
                "primary_consumers",
                (),
            )
            or ()
        ),
        "source_domains": list(
            read_field(
                output_profile,
                "source_domains",
                (),
            )
            or ()
        ),
    }


def _build_definition_payload(
    claim: Any,
) -> dict[str, Any]:
    """
    Serialize Plane A: the persisted canonical UCS definition.

    This plane is intentionally independent from Evidence Registry/TPS/TVS
    materialization.  The canonical_state field is excluded so downstream
    snapshot state cannot overwrite or masquerade as the authored definition.
    """
    specification = claim.specification
    identity = specification.identity

    raw = _json_safe(specification)

    if isinstance(raw, dict):
        raw.pop("canonical_state", None)
        raw["identity"] = _json_safe(identity)
        raw["lifecycle"] = _json_safe(claim.lifecycle)
        raw["lineage"] = _json_safe(claim.lineage)
        consumers = getattr(specification, "consumers", None)
        consumer_values = getattr(consumers, "intended_consumers", ()) if consumers is not None else ()
        if not consumer_values:
            output_profile = getattr(specification, "output_profile", None)
            canonical_consumers = getattr(output_profile, "primary_consumers", ()) if output_profile is not None else ()
            if canonical_consumers:
                raw["consumers"] = {
                    "intended_consumers": list(canonical_consumers),
                    "disclosure_class": getattr(consumers, "disclosure_class", "INTERNAL") if consumers else "INTERNAL",
                    "reliance_class": getattr(consumers, "reliance_class", "NONE") if consumers else "NONE",
                    "portability": getattr(consumers, "portability", "RESTRICTED") if consumers else "RESTRICTED",
                    "reliance_limitations": list(getattr(consumers, "reliance_limitations", ()) if consumers else ()),
                }
        raw["created_at"] = getattr(claim, "created_at", None)
        raw["updated_at"] = getattr(claim, "updated_at", None)
        raw["verified_at"] = getattr(claim, "verified_at", None)
        raw["published_at"] = getattr(claim, "published_at", None)
        raw["locked_at"] = getattr(claim, "locked_at", None)
        raw["created_by"] = getattr(claim, "created_by", None)
        raw["verified_by"] = getattr(claim, "verified_by", None)
        raw["published_by"] = getattr(claim, "published_by", None)
        raw["locked_by"] = getattr(claim, "locked_by", None)

    return raw


def _build_defined_state_payload(
    claim: Any,
) -> dict[str, Any]:
    """
    Minimal Plane B placeholder when no materialized snapshot exists.

    This reports lifecycle/availability only; it never fabricates Evidence
    Registry, TPS, TVS, Trust Intelligence, or other subsystem results.
    """
    identity = claim.specification.identity
    lifecycle = claim.lifecycle

    return {
        "available": False,
        "materialized": False,
        "claim_id": identity.claim_id,
        "workspace_id": identity.workspace_id,
        "version_number": identity.version_number,
        "status": "DEFINED",
        "lifecycle": lifecycle.lifecycle.value,
        "visibility": lifecycle.visibility.value,
        "snapshot_id": None,
        "stale": False,
        "revalidation_required": False,
        "blockers": (
            "Materialized institutional state is not yet available."
        ,),
        "limitations": (
            "Evidence Registry, TPS and TVS state must not be inferred "
            "from the persisted claim definition."
        ,),
    }


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/materialize",
    response_model=UCSClaimMaterializationResponse,
    status_code=200,
)
def materialize_ucs_claim(
    workspace_id: int,
    claim_id: int,
    claim_type: ClaimType | None = Query(
        default=None,
        description=(
            "Optional canonical claim type. When omitted, the persisted "
            "UCS V2 claim supplies the authoritative type."
        ),
    ),
    version_number: int | None = Query(
        default=None,
        ge=1,
    ),
    include_state: bool = Query(
        default=True,
        description="When false, return Plane A only without loading the materialized snapshot.",
    ),
    async_materialization: bool = Query(
        default=False,
        description="When true, queue the canonical materialization and expose stage progress.",
    ),
    _: Any = Depends(
        require_ucs_workspace_access
    ),
    ucs: ClaimOperationsService = Depends(
        get_ucs_service
    ),
    db: Session = Depends(get_db),
):
    """
    Materialize one canonical UCS V2 claim version.

    Pipeline:

        persisted UCS claim
            -> Evidence Registry
            -> claim evidence eligibility
            -> TPS V2 where applicable
            -> TVS V2
            -> canonical snapshot bundle
            -> persisted snapshot

    This route performs orchestration only. It does not calculate
    performance or verification metrics itself.
    """

    # Materialization rebuilds Plane B; loading the existing snapshot first is
    # redundant and can be extremely expensive for large JSONB snapshots.
    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
        load_snapshot=False,
    )

    if not result.found:
        raise HTTPException(
            status_code=404,
            detail="Claim not found",
        )

    if result.claim is None:
        raise HTTPException(
            status_code=404,
            detail="Canonical V2 claim is unavailable.",
        )

    claim = result.claim

    materialization_started = perf_counter()
    print(
        "[UCS DEBUG][MATERIALIZE][START]",
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": claim.specification.identity.version_number,
            "claim_type": claim.specification.claim_type.value,
            "requested_claim_type": (
                claim_type.value if claim_type is not None else None
            ),
        },
        flush=True,
    )

    try:
        if async_materialization:
            canonical_version = claim.specification.identity.version_number
            existing = _find_running_materialization(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=canonical_version,
            )
            if existing is not None:
                return _materialization_progress_response(existing)

            operation_id = f"mat-{uuid4().hex}"
            queued = {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": canonical_version,
                "claim_type": claim.specification.claim_type.value,
                "status": "QUEUED",
                "progress_percent": 0,
                "phase": "queued",
                "stage": "Queued",
                "stage_index": 0,
                "stage_count": 13,
                "message": "Materialization has been queued.",
                "started_at": _now_iso(),
            }
            _set_materialization_progress(operation_id, queued)

            _MATERIALIZATION_EXECUTOR.submit(
                _run_materialization_operation,
                operation_id=operation_id,
                claim=claim,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=canonical_version,
                claim_type=(
                    claim.specification.claim_type
                    if claim_type is None
                    else claim_type
                ),
                scope=claim.specification.scope,
            )
            return _materialization_progress_response(
                {**queued, "operation_id": operation_id},
            )

        materializer = ClaimMaterializationService(
            claim_service=ucs,
            governance_service=ClaimGovernanceService(db),
            temporal_trust_service=TemporalTrustService(db),
            investigation_service=InvestigationCenterService(db),
        )

        print(
            "[UCS DEBUG][MATERIALIZE][SERVICE_START]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": claim.specification.identity.version_number,
            },
            flush=True,
        )

        materialized = materializer.materialize(
            claim=claim,
            workspace=None,
            claim_type=(
                claim.specification.claim_type
                if claim_type is None
                else claim_type
            ),
            scope=claim.specification.scope,
        )

        service_finished = perf_counter()
        print(
            "[UCS DEBUG][MATERIALIZE][SERVICE_FINISHED]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": claim.specification.identity.version_number,
                "service_seconds": round(
                    service_finished - materialization_started, 6
                ),
                "phase_seconds": dict(
                    materialized.metadata.get("phase_seconds", {})
                ),
            },
            flush=True,
        )

    except ClaimMaterializationError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        print(
            "[UCS DEBUG][MATERIALIZE][VALUE_ERROR]",
            flush=True,
        )
        traceback.print_exc()
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except RuntimeError as exc:
        print(
            "[UCS DEBUG][MATERIALIZE][RUNTIME_ERROR]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
            flush=True,
        )
        traceback.print_exc()
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except OperationalError as exc:
        print(
            "[UCS DEBUG][MATERIALIZE][OPERATIONAL_ERROR]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "orig_error_type": type(getattr(exc, "orig", None)).__name__
                if getattr(exc, "orig", None) is not None
                else None,
                "orig_error": str(getattr(exc, "orig", None))
                if getattr(exc, "orig", None) is not None
                else None,
            },
            flush=True,
        )
        traceback.print_exc()
        raise HTTPException(
            status_code=503,
            detail=(
                "UCS materialization database connection was unavailable. "
                "The canonical claim was not fabricated or partially returned. "
                "Retry the operation after the database connection is healthy."
            ),
        ) from exc

    materialization_finished = perf_counter()
    identity = claim.specification.identity
    print(
        "[UCS DEBUG][MATERIALIZE]",
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": identity.version_number,
            "route_seconds": round(materialization_finished - materialization_started, 6),
            "service_elapsed_seconds": round(materialized.elapsed_seconds, 6),
            "phase_seconds": dict(materialized.metadata.get("phase_seconds", {})),
        },
        flush=True,
    )

    eligibility_counts = dict(
        materialized.eligibility.counts
    )

    tps_payload = {
        "required": materialized.metadata.get(
            "tps_required",
            False,
        ),
        "available": materialized.tps_available,
    }

    if materialized.tps_result is not None:
        tps_payload["result_available"] = True

        claim_metrics = getattr(
            materialized.tps_result,
            "claim_metrics",
            None,
        )

        if claim_metrics is not None:
            tps_payload["claim_metrics"] = (
                _json_safe(claim_metrics)
            )

            # Expose the canonical TPS derived-output map directly on the
            # materialization response for diagnostics and downstream clients.
            # Values are already computed by TPS; this route performs no
            # analytical calculation.
            derived_outputs = getattr(
                claim_metrics,
                "derived_outputs",
                None,
            )
            if isinstance(derived_outputs, dict):
                serialized_outputs = _json_safe(derived_outputs)
                tps_payload["derived_outputs"] = serialized_outputs
                tps_payload["computed_output_count"] = sum(
                    value is not None
                    for value in derived_outputs.values()
                )

    tvs_payload = {
        "available": materialized.tvs_available,
    }

    if materialized.tvs_certificate is not None:
        tvs_payload["certificate"] = (
            _json_safe(
                materialized.tvs_certificate
            )
        )

        tvs_payload["certificate_id"] = getattr(
            materialized.tvs_certificate,
            "certificate_id",
            None,
        )

    das_payload = _json_safe(materialized.das_result) if materialized.das_result is not None else {}
    cns_context = materialized.normalized_calculation_context
    cns_payload = _json_safe(cns_context) if cns_context is not None else {}
    reasoning_payload = _json_safe(materialized.evidence_reasoning_context) if materialized.evidence_reasoning_context is not None else {}

    return UCSClaimMaterializationResponse(
        workspace_id=workspace_id,
        claim_id=identity.claim_id,
        version_number=identity.version_number,
        claim_type=(
            claim.specification.claim_type.value
        ),
        snapshot_id=materialized.composite_snapshot_id,
        generated_at=materialized.generated_at,
        elapsed_seconds=materialized.elapsed_seconds,
        eligibility=eligibility_counts,
        tps=tps_payload,
        das=das_payload,
        cns=cns_payload,
        reasoning=reasoning_payload,
        tvs=tvs_payload,
        navigation={
            "internal_claim_path": (
                f"/workspace/{workspace_id}/ucs/"
                f"{identity.claim_id}"
            ),
            "library_path": (
                f"/workspace/{workspace_id}/claim-operations/library"
            ),
        },
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.0",
            "operation": "MATERIALIZE_CLAIM",
            "snapshot_id": (
                materialized.composite_snapshot_id
            ),
            **dict(
                materialized.metadata
            ),
        },
    )


@router.get(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/materialize/status/{operation_id}",
    response_model=UCSClaimMaterializationResponse,
)
def get_ucs_claim_materialization_status(
    workspace_id: int,
    claim_id: int,
    operation_id: str,
    version_number: int | None = Query(default=None, ge=1),
    _: Any = Depends(require_ucs_workspace_access),
):
    progress = _get_materialization_progress(operation_id)
    if progress is None:
        raise HTTPException(status_code=404, detail="Materialization operation not found.")
    if (
        int(progress.get("workspace_id", -1)) != workspace_id
        or int(progress.get("claim_id", -1)) != claim_id
    ):
        raise HTTPException(status_code=404, detail="Materialization operation not found.")
    if (
        version_number is not None
        and int(progress.get("version_number", -1)) != version_number
    ):
        raise HTTPException(status_code=404, detail="Materialization operation not found.")
    return _materialization_progress_response(progress)


@router.get(
    "/workspaces/{workspace_id}/claims/ucs",
    response_model=UCSClaimInventoryResponse,
)
def list_ucs_claims(
    workspace_id: int,
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
):
    """
    Return the canonical UCS V2 claim inventory for one workspace.

    This is the discovery endpoint for V2 consumers such as Claim Library.
    It reads persisted UCSClaim records only and never falls back to the V1
    ClaimSchema registry or infers a claim type.
    """
    try:
        claims = ucs.list_claims(workspace_id=workspace_id)
    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "UCS V2 claim inventory is temporarily unavailable. "
                "Retry after the database connection is healthy."
            ),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return UCSClaimInventoryResponse(
        workspace_id=workspace_id,
        total=len(claims),
        claims=[
            _build_claim_payload(
                claim,
                requested_claim_type=None,
            )
            for claim in claims
        ],
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.0",
            "source": "UCS_V2_PERSISTENCE",
            "legacy_fallback": False,
        },
    )


@router.get(
    "/workspaces/{workspace_id}/claims/ucs/library",
    response_model=UCSClaimLibraryResponse,
)
def list_ucs_claim_library(
    workspace_id: int,
    q: str | None = Query(default=None, max_length=200),
    claim_type: str | None = Query(default=None, max_length=64),
    lifecycle: str | None = Query(default=None, max_length=32),
    visibility: str | None = Query(default=None, max_length=32),
    pillar_number: int | None = Query(default=None, ge=1, le=12),
    layer: str | None = Query(default=None, max_length=128),
    materialization: str | None = Query(default=None, max_length=32),
    sort: str = Query(default="NEWEST", pattern="^(NEWEST|OLDEST)$"),
    page_size: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=64),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
):
    """
    Bounded Claim Library projection.

    The Library is intentionally not allowed to enumerate the entire workspace
    or hydrate complete canonical snapshots for every visible row. This route
    loads only a bounded page of claim metadata and, for LOCKED claims, a
    scalar TVS certificate identifier. It never exposes TPS/DAS metric values
    and never invokes an analytical engine.
    """
    request_started = perf_counter()
    print(
        "[UCS DEBUG][LIBRARY][START]",
        {
            "workspace_id": workspace_id,
            "page_size": page_size,
            "sort": sort,
        },
        flush=True,
    )
    try:
        result = ucs.list_claim_library_page(
            workspace_id=workspace_id,
            search=q,
            claim_type=claim_type,
            lifecycle=lifecycle,
            visibility=visibility,
            pillar_number=pillar_number,
            layer=layer,
            materialization=materialization,
            sort=sort,
            page_size=page_size,
            cursor=cursor,
        )
    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "UCS V2 Claim Library is temporarily unavailable. "
                "Retry after the database connection is healthy."
            ),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    response = UCSClaimLibraryResponse(
        workspace_id=workspace_id,
        total=int(result["total"]),
        filtered_total=int(result["filtered_total"]),
        page_size=int(result["page_size"]),
        sort=str(result["sort"]),
        has_next=bool(result["has_next"]),
        next_cursor=result.get("next_cursor"),
        claims=[
            {
                **(
                    dict(row["claim"])
                    if isinstance(row.get("claim"), Mapping)
                    else _build_claim_payload(
                        row["claim"],
                        requested_claim_type=None,
                    )
                ),
                "snapshot_id": row.get("snapshot_id"),
                "state_available": row.get("state_available"),
                "state": None,
                "analytical_capabilities": row.get("analytical_capabilities", {}),
                "materialization_check": row.get("materialization_check"),
                "tvs_certificate_id": row.get("tvs_certificate_id"),
            }
            for row in result["items"]
        ],
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.3",
            "source": "UCS_V2_CLAIM_LIBRARY_CAPABILITY_REGISTRY",
            "projection": "CLAIM_LIBRARY",
            "bounded": True,
            "server_side_filters": True,
            "cursor_pagination": True,
            "browser_state_calculation": False,
            "analytical_values_included": False,
            "tps_or_das_engine_invoked": False,
            "lifecycle_counts": result.get("lifecycle_counts", {}),
        },
    )

    elapsed = perf_counter() - request_started
    if elapsed >= 0.25:
        print(
            "[UCS DEBUG][LIBRARY]",
            {
                "workspace_id": workspace_id,
                "page_size": page_size,
                "returned_rows": len(result.get("items", ())),
                "total_seconds": round(elapsed, 6),
            },
            flush=True,
        )

    return response


def _build_freshness_policy(
    *,
    claim_type: ClaimType,
    temporal: UCSEvidenceTemporalScopeRequest,
    legacy_requirement: str | None = None,
) -> FreshnessRevalidationPolicy | None:
    """Map structured Plane-A freshness authoring into the canonical policy."""
    authored = temporal.freshness_policy
    legacy_note = (legacy_requirement or temporal.freshness_requirement or "").strip()
    if authored is None and not legacy_note:
        return None

    from app.services.claim_operations_v2.claim_context import ClaimContextBuilder

    base = ClaimContextBuilder._default_freshness(claim_type)
    if authored is None:
        return replace(
            base,
            freshness_mode=base.freshness_mode or "NARRATIVE_REQUIREMENT",
            freshness_basis=base.freshness_basis or "USER_AUTHORED_TEMPORAL_SCOPE",
            notes=legacy_note or base.notes,
        )

    return FreshnessRevalidationPolicy(
        freshness_mode=authored.freshness_mode or base.freshness_mode,
        freshness_basis=authored.freshness_basis or "USER_AUTHORED_TEMPORAL_SCOPE",
        expected_freshness_seconds=authored.expected_freshness_seconds,
        evidence_age_limit_seconds=authored.evidence_age_limit_seconds,
        change_sensitive=(authored.change_sensitivity if authored.change_sensitivity is not None else base.change_sensitive),
        event_triggers=tuple(authored.event_triggers),
        review_conditions=tuple(authored.review_conditions),
        revalidation_scope=tuple(authored.revalidation_scope),
        adaptive_monitoring=(authored.adaptive_monitoring if authored.adaptive_monitoring is not None else base.adaptive_monitoring),
        stale_outcome=base.stale_outcome,
        policy_mode=authored.freshness_mode or base.policy_mode,
        policy_basis=authored.freshness_basis or "USER_AUTHORED_TEMPORAL_SCOPE",
        stale_policy=authored.stale_policy or base.stale_policy,
        notes=legacy_note or temporal.temporal_notes or base.notes,
    )


@router.post(
    "/workspaces/{workspace_id}/claims/ucs",
    response_model=UCSCreateDraftClaimResponse,
    status_code=201,
)
def create_ucs_draft_claim(
    workspace_id: int,
    payload: UCSCreateDraftClaimRequest,
    current_user: User = Depends(get_current_user),
    _: Any = Depends(
        require_ucs_workspace_access,
    ),
    ucs: ClaimOperationsService = Depends(
        get_ucs_service,
    ),
):
    """
    Create one canonical UCS V2 draft claim.

    The route performs only:
        authorization
        request → canonical-domain mapping
        service command
        bounded response serialization
    """

    temporal = payload.temporal_scope

    if temporal.mode == "PERIOD":
        period_start = temporal.period_start
        period_end = temporal.period_end

    elif temporal.mode == "AS_OF":
        period_start = temporal.as_of_date
        period_end = temporal.as_of_date

    elif temporal.mode == "LOOKBACK":
        period_start = None
        period_end = temporal.as_of_date

    elif temporal.mode == "ONGOING":
        period_start = None
        period_end = None

    else:
        raise HTTPException(
            status_code=422,
            detail=(
                "Unsupported temporal_scope.mode. "
                "Expected PERIOD, AS_OF, LOOKBACK or ONGOING."
            ),
        )

    scope_notes = (
        payload.evidence_scope or ""
    )

    if temporal.temporal_notes:
        scope_notes = (
            f"{scope_notes}\n"
            f"TEMPORAL_NOTES: {temporal.temporal_notes}"
        ).strip()

    boundaries: list[ScopeBoundary] = []
    for boundary in payload.boundaries:
        boundary_type = _enum_value(ScopeBoundaryType, boundary.boundary_type)
        mode = _enum_value(ScopeInclusionMode, boundary.mode)
        if boundary_type is None:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported scope boundary type: {boundary.boundary_type}",
            )
        if mode is None:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported scope boundary mode: {boundary.mode}",
            )
        raw_values = tuple(str(v).strip() for v in boundary.values if str(v).strip())
        if boundary_type is ScopeBoundaryType.SOURCE_ENVIRONMENT:
            try:
                boundary_values = tuple(
                    normalize_source_environment_scope(value) for value in raw_values
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        else:
            boundary_values = raw_values
        boundaries.append(
            ScopeBoundary(
                boundary_type=boundary_type,
                values=boundary_values,
                mode=mode,
                source=boundary.source,
                required=boundary.required,
                notes=boundary.notes,
            )
        )

    scope = ClaimScope(
        period_start=period_start,
        period_end=period_end,
        entity_ids=tuple(payload.entity_ids),
        account_ids=tuple(payload.account_ids),
        member_ids=tuple(payload.member_ids),
        asset_classes=tuple(payload.asset_classes),
        symbols=tuple(payload.symbols),
        strategies=tuple(payload.strategies),
        currencies=tuple(payload.currencies),
        jurisdictions=tuple(payload.jurisdictions),
        aggregation_level=payload.aggregation_level,
        source_ids=tuple(payload.source_ids),
        boundaries=tuple(boundaries),
        scope_notes=scope_notes or None,
    )

    authoring_contract = payload.model_dump(
        mode="json",
    )

    # Preserve the richer temporal definition even where the canonical
    # ClaimScope only represents the normalized period boundary.
    authoring_contract["temporal_scope"] = (
        payload.temporal_scope.model_dump(
            mode="json",
        )
    )
    authoring_contract["boundaries"] = [
        {
            "boundary_type": str(getattr(boundary.boundary_type, "value", boundary.boundary_type)),
            "values": list(boundary.values),
            "mode": str(getattr(boundary.mode, "value", boundary.mode)),
            "source": boundary.source,
            "required": boundary.required,
            "notes": boundary.notes,
        }
        for boundary in scope.boundaries
    ]

    consumer_tokens = _split_authoring_list(payload.consumers)
    intended_consumers = tuple(payload.intended_consumers or consumer_tokens)
    reliance_tokens = tuple(
        payload.reliance_limitations
        or _split_reliance_limitations(payload.reliance_limits)
    )
    consumers = ConsumerProfile(
        intended_consumers=intended_consumers,
        disclosure_class=payload.disclosure_class or "INTERNAL",
        reliance_class=payload.reliance_class or "NONE",
        portability=payload.portability or "RESTRICTED",
        reliance_limitations=reliance_tokens,
    ) if (
        payload.consumers is not None
        or payload.reliance_limits is not None
        or payload.intended_consumers
        or payload.disclosure_class is not None
        or payload.reliance_class is not None
        or payload.portability is not None
        or payload.reliance_limitations
    ) else None

    authority_tokens = _split_authoring_list(payload.authority_requirements)
    authority_classes = tuple(payload.required_authority_classes or authority_tokens)
    authority_types = tuple(
        value
        for token in payload.required_authority_types or authority_tokens
        if (value := _enum_value(AuthorityType, token)) is not None
    )
    preferred_authority_types = tuple(
        value
        for token in payload.preferred_authority_types
        if (value := _enum_value(AuthorityType, token)) is not None
    )
    authority_bases: list[AuthorityBasis] = []
    for basis in payload.authority_bases:
        native_authority_type = basis.get("authority_type")
        canonical_authority_type = normalize_authority_type(native_authority_type)
        authority_type = _enum_value(AuthorityType, canonical_authority_type or native_authority_type)
        if authority_type is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Each authority basis requires a recognized authority_type. "
                    "Accepted native aliases are normalized through TTL's governed authority ontology."
                ),
            )
        native_instrument = (
            basis.get("authority_instrument")
            or basis.get("document_type")
            or basis.get("instrument_type")
        )
        authority_bases.append(
            AuthorityBasis(
                authority_type=authority_type,
                source_id=basis.get("source_id"),
                source_name=basis.get("source_name"),
                basis=basis.get("basis"),
                contract_id=basis.get("contract_id"),
                jurisdiction=basis.get("jurisdiction"),
                effective_from=basis.get("effective_from"),
                effective_to=basis.get("effective_to"),
                scope_description=basis.get("scope_description"),
                authority_weight=float(basis.get("authority_weight", 1.0)),
                independent=bool(basis.get("independent", False)),
                limitations=tuple(str(v) for v in (basis.get("limitations") or ())),
                native_authority_type=(str(native_authority_type) if native_authority_type is not None else None),
                authority_instrument=normalize_authority_instrument(native_instrument),
                native_authority_instrument=(str(native_instrument) if native_instrument is not None else None),
            )
        )
    independence_token = (payload.independence_requirements or "").strip().upper().replace(" ", "_")
    independence_required = bool(
        independence_token
        and independence_token not in {"NONE", "NONE_RECORDED", "NO", "NOT_REQUIRED", "FALSE"}
    )
    authority = None
    if (
        payload.authority_requirements is not None
        or payload.independence_requirements is not None
        or payload.required_authority_classes
        or payload.preferred_authority_classes
        or payload.required_authority_types
        or payload.preferred_authority_types
        or payload.authority_bases
        or payload.authority_applicability is not None
    ):
        authored_applicability_token = (payload.authority_applicability or "").strip().upper()
        if authored_applicability_token:
            authored_applicability = _enum_value(AuthorityApplicability, authored_applicability_token)
            if authored_applicability is None:
                raise HTTPException(
                    status_code=422,
                    detail="authority_applicability must be REQUIRED, CONDITIONAL, NOT_REQUIRED, or UNRESOLVED.",
                )
        else:
            authored_applicability = (
                AuthorityApplicability.REQUIRED
                if authority_classes or authority_types or independence_required
                else AuthorityApplicability.NOT_REQUIRED
            )
        authority = AuthorityModel(
            required_authority_classes=authority_classes,
            preferred_authority_classes=tuple(payload.preferred_authority_classes),
            required_authority_types=authority_types,
            preferred_authority_types=preferred_authority_types,
            authority_bases=tuple(authority_bases),
            independent_authority_required=independence_required,
            applicability=authored_applicability,
            status=(
                AuthorityStatus.REQUIRED
                if authored_applicability is AuthorityApplicability.REQUIRED
                else AuthorityStatus.NOT_REQUIRED
            ),
        )

    materiality_tokens = _split_authoring_list(payload.materiality_context)
    basis = tuple(payload.materiality_basis or materiality_tokens)
    impact_dimensions = tuple(payload.decision_impact_dimensions or materiality_tokens)
    materiality = None
    if (
        payload.materiality_context is not None
        or basis
        or impact_dimensions
        or payload.material_findings
    ):
        materiality_level = _enum_value(MaterialityLevel, payload.materiality_level) or MaterialityLevel.MODERATE
        materiality = MaterialityContext(
            materiality_basis=basis,
            decision_impact_dimensions=impact_dimensions,
            material_findings=tuple(payload.material_findings),
            default_level=materiality_level,
            threshold_policy=payload.materiality_threshold_policy or "CLAIM_SPECIFIC",
            notes=payload.materiality_context,
        )

    try:
        result = ucs.create_draft_claim(
            workspace_id=workspace_id,
            claim_type=payload.claim_type,
            name=payload.name,
            institutional_question=_canonical_institutional_question(payload.claim_type),
            actor_id=str(current_user.id),
            purpose=payload.purpose,
            business_context=payload.business_context,
            decision_context=payload.decision_supported,
            scope=scope,
            authority=authority,
            consumers=consumers,
            materiality_context=materiality,
            freshness_revalidation=_build_freshness_policy(
                claim_type=payload.claim_type,
                temporal=payload.temporal_scope,
                legacy_requirement=payload.freshness_revalidation,
            ),
            methodology_notes=payload.methodology_notes,
            authoring_contract=authoring_contract,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    if result is None or result.claim is None:
        raise HTTPException(
            status_code=500,
            detail=(
                "UCS draft claim creation produced no canonical claim."
            ),
        )

    claim = result.claim
    identity = claim.specification.identity

    return UCSCreateDraftClaimResponse(
        claim=_build_claim_payload(
            claim,
            requested_claim_type=payload.claim_type,
        ),
        navigation={
            "workspace_id": workspace_id,
            "claim_id": identity.claim_id,
            "claim_number": identity.claim_number,
            "version_number": identity.version_number,
            "internal_claim_path": (
                f"/workspace/{workspace_id}/ucs/"
                f"{identity.claim_id}"
                f"?claim_type={payload.claim_type.value}"
                f"&version_number={identity.version_number}"
            ),
            "library_path": (
                f"/workspace/{workspace_id}/claim-operations/library"
            ),
        },
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.0",
            "operation": "CREATE_DRAFT_CLAIM",
            "lifecycle": claim.lifecycle.lifecycle.value,
            "visibility": claim.lifecycle.visibility.value,
            "workspace_id": workspace_id,
        },
    )


@router.put(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs",
    response_model=UCSCreateDraftClaimResponse,
)
def update_ucs_draft_claim(
    workspace_id: int,
    claim_id: int,
    payload: UCSUpdateDraftClaimRequest,
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
):
    """Update an existing DRAFT without changing lifecycle/version identity."""
    started = perf_counter()

    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=None,
    )
    after_load = perf_counter()

    if not result.found or result.claim is None:
        print(
            "[UCS DEBUG][UPDATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "phase": "load_claim_state",
                "total_seconds": round(after_load - started, 6),
                "outcome": "NOT_FOUND",
            },
            flush=True,
        )
        raise HTTPException(status_code=404, detail="Claim not found")

    claim = result.claim
    if claim.lifecycle.lifecycle is not ClaimLifecycle.DRAFT:
        print(
            "[UCS DEBUG][UPDATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "phase": "load_claim_state",
                "total_seconds": round(after_load - started, 6),
                "outcome": f"READ_ONLY_{claim.lifecycle.lifecycle.value}",
            },
            flush=True,
        )
        raise HTTPException(
            status_code=409,
            detail=(
                "Only DRAFT claims can be edited. VERIFIED, PUBLISHED, and "
                "LOCKED claims are read-only."
            ),
        )

    temporal = payload.temporal_scope
    if temporal.mode == "PERIOD":
        period_start = temporal.period_start
        period_end = temporal.period_end
    elif temporal.mode == "AS_OF":
        period_start = temporal.as_of_date
        period_end = temporal.as_of_date
    elif temporal.mode == "LOOKBACK":
        period_start = None
        period_end = temporal.as_of_date
    elif temporal.mode == "ONGOING":
        period_start = None
        period_end = None
    else:
        raise HTTPException(status_code=422, detail="Unsupported temporal_scope.mode.")

    existing_scope = claim.specification.scope
    scope_boundaries = list(existing_scope.boundaries or ())
    if payload.boundaries is not None:
        supplied_managed_boundaries: list[ScopeBoundary] = []
        managed_boundary_types = {
            ScopeBoundaryType.SOURCE_ENVIRONMENT,
            ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
        }
        for boundary in payload.boundaries:
            boundary_type = _enum_value(ScopeBoundaryType, boundary.boundary_type)
            mode = _enum_value(ScopeInclusionMode, boundary.mode)
            if boundary_type is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unsupported scope boundary type: {boundary.boundary_type}",
                )
            if boundary_type not in managed_boundary_types:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Draft update permits changing only the builder-managed "
                        "SOURCE_ENVIRONMENT and INSTITUTIONAL_SOURCE_CONNECTION "
                        "boundaries; other canonical boundaries are preserved."
                    ),
                )
            if mode is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unsupported scope boundary mode: {boundary.mode}",
                )
            raw_values = tuple(str(v).strip() for v in boundary.values if str(v).strip())
            if not raw_values:
                raise HTTPException(
                    status_code=422,
                    detail=f"Boundary {boundary_type.value} requires at least one value.",
                )
            if boundary_type is ScopeBoundaryType.SOURCE_ENVIRONMENT:
                try:
                    boundary_values = tuple(
                        normalize_source_environment_scope(value) for value in raw_values
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                if len(set(boundary_values)) != len(boundary_values):
                    raise HTTPException(
                        status_code=422,
                        detail="SOURCE_ENVIRONMENT boundary contains duplicate canonical values.",
                    )
            else:
                boundary_values = tuple(dict.fromkeys(raw_values))
                if len(boundary_values) != len(raw_values):
                    raise HTTPException(
                        status_code=422,
                        detail="INSTITUTIONAL_SOURCE_CONNECTION boundary contains duplicate values.",
                    )
            supplied_managed_boundaries.append(
                ScopeBoundary(
                    boundary_type=boundary_type,
                    values=boundary_values,
                    mode=mode,
                    source=boundary.source or "UCS_CLAIM_SCOPE",
                    required=boundary.required,
                    notes=boundary.notes,
                )
            )
        for managed_type in managed_boundary_types:
            if sum(1 for item in supplied_managed_boundaries if item.boundary_type is managed_type) > 1:
                raise HTTPException(
                    status_code=422,
                    detail=f"Only one {managed_type.value} boundary may be supplied.",
                )
        scope_boundaries = [
            boundary for boundary in scope_boundaries
            if boundary.boundary_type not in managed_boundary_types
        ] + supplied_managed_boundaries

    scope = replace(
        existing_scope,
        period_start=period_start,
        period_end=period_end,
        account_ids=(
            tuple(str(value).strip() for value in payload.account_ids if str(value).strip())
            if payload.account_ids is not None
            else existing_scope.account_ids
        ),
        boundaries=tuple(scope_boundaries),
        scope_notes=payload.evidence_scope or None,
    )
    after_mapping = perf_counter()

    consumers = ConsumerProfile(
        intended_consumers=tuple(payload.intended_consumers),
        disclosure_class=payload.disclosure_class or claim.specification.consumers.disclosure_class,
        reliance_class=payload.reliance_class or claim.specification.consumers.reliance_class,
        portability=payload.portability or claim.specification.consumers.portability,
        reliance_limitations=tuple(payload.reliance_limitations),
    )

    authoring_contract = dict(
        ucs.get_claim_authoring_contract(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=claim.specification.identity.version_number,
        )
        or {}
    )
    edited = payload.model_dump(mode="json")
    authoring_contract.update(edited)
    authoring_contract["boundaries"] = [
        {
            "boundary_type": str(getattr(boundary.boundary_type, "value", boundary.boundary_type)),
            "values": list(boundary.values),
            "mode": str(getattr(boundary.mode, "value", boundary.mode)),
            "source": boundary.source,
            "required": boundary.required,
            "notes": boundary.notes,
        }
        for boundary in (scope.boundaries or ())
    ]
    authoring_contract["claim_type"] = claim.specification.claim_type.value
    authoring_contract["version_number"] = claim.specification.identity.version_number
    after_contract = perf_counter()

    try:
        updated = ucs.update_draft_claim(
            workspace_id=workspace_id,
            claim_id=claim_id,
            actor_id=str(current_user.id),
            name=payload.name,
            institutional_question=_canonical_institutional_question(claim.specification.claim_type),
            business_context=payload.business_context,
            decision_context=payload.decision_supported,
            scope=scope,
            consumers=consumers,
            freshness_revalidation=_build_freshness_policy(
                claim_type=claim.specification.claim_type,
                temporal=payload.temporal_scope,
                legacy_requirement=None,
            ),
            authoring_contract=authoring_contract,
        )
        after_service = perf_counter()
    except ValueError as exc:
        after_service = perf_counter()
        print(
            "[UCS DEBUG][UPDATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "phase": "service",
                "service_seconds": round(after_service - after_contract, 6),
                "total_seconds": round(after_service - started, 6),
                "outcome": "VALUE_ERROR",
            },
            flush=True,
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        after_service = perf_counter()
        print(
            "[UCS DEBUG][UPDATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "phase": "service",
                "service_seconds": round(after_service - after_contract, 6),
                "total_seconds": round(after_service - started, 6),
                "outcome": "RUNTIME_ERROR",
            },
            flush=True,
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OperationalError as exc:
        after_service = perf_counter()
        print(
            "[UCS DEBUG][UPDATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "phase": "service",
                "service_seconds": round(after_service - after_contract, 6),
                "total_seconds": round(after_service - started, 6),
                "outcome": "OPERATIONAL_ERROR",
            },
            flush=True,
        )
        raise HTTPException(status_code=503, detail="Claim update persistence is temporarily unavailable.") from exc

    identity = updated.specification.identity
    response = UCSCreateDraftClaimResponse(
        claim=_build_claim_payload(
            updated,
            requested_claim_type=updated.specification.claim_type,
        ),
        navigation={
            "workspace_id": workspace_id,
            "claim_id": identity.claim_id,
            "version_number": identity.version_number,
            "internal_claim_path": (
                f"/workspace/{workspace_id}/ucs/{identity.claim_id}"
                f"?claim_type={updated.specification.claim_type.value}"
                f"&version_number={identity.version_number}"
            ),
            "library_path": f"/workspace/{workspace_id}/claim-operations/library",
        },
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.0",
            "operation": "UPDATE_DRAFT_CLAIM",
            "lifecycle": updated.lifecycle.lifecycle.value,
            "visibility": updated.lifecycle.visibility.value,
            "workspace_id": workspace_id,
        },
    )
    finished = perf_counter()

    print(
        "[UCS DEBUG][UPDATE]",
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": identity.version_number,
            "lifecycle": updated.lifecycle.lifecycle.value,
            "load_seconds": round(after_load - started, 6),
            "mapping_seconds": round(after_mapping - after_load, 6),
            "contract_seconds": round(after_contract - after_mapping, 6),
            "service_seconds": round(after_service - after_contract, 6),
            "response_build_seconds": round(finished - after_service, 6),
            "total_seconds": round(finished - started, 6),
        },
        flush=True,
    )

    return response


def _apply_ucs_lifecycle_transition(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int | None,
    ucs: ClaimOperationsService,
    db: Session,
    action: str,
    actor_id: str | None = None,
    reason: str | None = None,
) -> UCSClaimLifecycleResponse:
    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if not result.found or result.claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    claim = result.claim

    temporal_snapshot = TemporalTrustService(db).get_claim_temporal_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=claim.specification.identity.version_number,
    )
    if temporal_snapshot.revalidation_required and action in {"verify", "publish", "lock"}:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Lifecycle transition blocked by Temporal Trust revalidation requirement.",
                "current_state": temporal_snapshot.current_state,
                "revalidation_required": True,
                "stale_since": temporal_snapshot.stale_since,
                "reasons": list(temporal_snapshot.reasons),
                "open_requests": [
                    {
                        "request_id": item.request_id,
                        "event_id": item.event_id,
                        "scope": item.scope,
                        "status": item.status,
                    }
                    for item in temporal_snapshot.open_requests
                ],
            },
        )

    transition_started = perf_counter()

    try:
        transition_fn = getattr(ucs, action)
        transition_result = transition_fn(
            claim,
            actor_id=actor_id,
            reason=reason,
        )
        transitioned = transition_result.claim

        # Persist Plane A first. ClaimOperationsService deliberately invalidates
        # the previous Plane B snapshot/cache because it is now stale for the
        # transitioned claim hash/lifecycle.
        audit_event = getattr(
            transition_result,
            "audit_event",
            None,
        )
        audit_source_event_id = None
        if audit_event is not None:
            audit_source_event_id = (
                f"{getattr(audit_event, 'event_type', 'claim_lifecycle')}:"
                f"{workspace_id}:{claim_id}:"
                f"{getattr(transitioned.specification.identity, 'version_number', 'unknown')}:"
                f"{getattr(audit_event, 'claim_hash', None) or transitioned.lineage.claim_hash or 'UNHASHED'}"
            )

        persisted = ucs.persist_claim(
            claim=transitioned,
            audit_event=audit_event,
            audit_source_event_id=audit_source_event_id,
        )
        after_persist = perf_counter()

        # A successful lifecycle operation is not complete until the exact new
        # lifecycle state has its own materialized Plane B snapshot. Reuse the
        # canonical materialization pipeline; do not calculate TPS/TVS here.
        materializer = ClaimMaterializationService(
            claim_service=ucs,
            governance_service=ClaimGovernanceService(db),
            temporal_trust_service=TemporalTrustService(db),
            investigation_service=InvestigationCenterService(db),
        )
        materialized = materializer.materialize(
            claim=persisted,
            workspace=None,
            claim_type=persisted.specification.claim_type,
            scope=persisted.specification.scope,
        )
        materialization_finished = perf_counter()

    except ClaimMaterializationError as exc:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{action.upper()} transition persisted, but the new canonical "
                f"Plane B snapshot could not be materialized: {exc}"
            ),
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "Claim lifecycle persistence/materialization is temporarily unavailable. "
                "Retry after the database connection is healthy."
            ),
        ) from exc

    identity = persisted.specification.identity
    lifecycle = persisted.lifecycle
    transition_finished = perf_counter()
    return UCSClaimLifecycleResponse(
        workspace_id=workspace_id,
        claim_id=identity.claim_id,
        version_number=identity.version_number,
        claim_type=persisted.specification.claim_type.value,
        lifecycle=lifecycle.lifecycle.value,
        visibility=lifecycle.visibility.value,
        mutable=lifecycle.mutable,
        terminal=lifecycle.terminal,
        claim_hash=getattr(persisted.lineage, "claim_hash", None),
        verified_at=persisted.verified_at,
        published_at=persisted.published_at,
        locked_at=persisted.locked_at,
        navigation={"internal_claim_path": f"/workspace/{workspace_id}/ucs/{identity.claim_id}"},
        metadata={
            "ucs_version": ucs.VERSION,
            "operation": action.upper(),
            "persisted": True,
            "materialized": True,
            "snapshot_id": materialized.composite_snapshot_id,
            "materialization_elapsed_seconds": materialized.elapsed_seconds,
            "phase_seconds": dict(materialized.metadata.get("phase_seconds", {})),
            "transition_route_elapsed_seconds": transition_finished - transition_started,
            "persist_elapsed_seconds": after_persist - transition_started,
            "materialization_route_elapsed_seconds": materialization_finished - after_persist,
        },
    )


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/verify",
    response_model=UCSClaimLifecycleResponse,
)
def verify_ucs_claim(
    workspace_id: int,
    claim_id: int,
    version_number: int | None = Query(default=None, ge=1),
    reason: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    db: Session = Depends(get_db),
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
        db=db,
        action="verify",
        actor_id=str(current_user.id),
        reason=reason,
    )


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/publish",
    response_model=UCSClaimLifecycleResponse,
)
def publish_ucs_claim(
    workspace_id: int,
    claim_id: int,
    version_number: int | None = Query(default=None, ge=1),
    reason: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    db: Session = Depends(get_db),
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
        db=db,
        action="publish",
        actor_id=str(current_user.id),
        reason=reason,
    )


@router.post(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/lock",
    response_model=UCSClaimLifecycleResponse,
)
def lock_ucs_claim(
    workspace_id: int,
    claim_id: int,
    version_number: int | None = Query(default=None, ge=1),
    reason: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    ucs: ClaimOperationsService = Depends(get_ucs_service),
    db: Session = Depends(get_db),
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
        db=db,
        action="lock",
        actor_id=str(current_user.id),
        reason=reason,
    )


@router.get(
    "/workspaces/{workspace_id}/claims/{claim_id}/ucs",
    response_model=UCSClaimRouteResponse,
)
def get_ucs_claim(
    workspace_id: int,
    claim_id: int,
    claim_type: ClaimType | None = Query(
        default=None,
        description=(
            "Optional canonical UCS V2 claim type. When omitted, the "
            "persisted UCS V2 claim is authoritative and supplies the type."
        ),
    ),
    version_number: int | None = Query(
        default=None,
        ge=1,
    ),
    include_state: bool = Query(
        default=True,
        description=(
            "When false, return Plane A only without loading the materialized snapshot."
        ),
    ),
    _: Any = Depends(
        require_ucs_workspace_access
    ),
    db: Session = Depends(get_db),
    ucs: ClaimOperationsService = Depends(
        get_ucs_service
    ),
):
    """
    Request-facing UCS V2 claim read endpoint.

    The route is intentionally thin:
        authorization → canonical service → bounded serialization.
    """
    started = perf_counter()

    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
        load_snapshot=include_state,
    )
    after_load = perf_counter()

    if not result.found:
        print(
            "[UCS DEBUG][GET]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "phase": "load_claim_state",
                "load_seconds": round(after_load - started, 6),
                "total_seconds": round(after_load - started, 6),
                "outcome": "NOT_FOUND",
            },
            flush=True,
        )
        raise HTTPException(
            status_code=404,
            detail="Claim not found",
        )

    if result.claim is None:
        raise HTTPException(
            status_code=404,
            detail="Canonical claim is unavailable.",
        )

    state_domain = (
        result.metadata.get("canonical_state")
        if result.metadata
        else None
    )
    if state_domain is None and result.snapshot_bundle is not None:
        # Legacy fallback only. New snapshots load compact state directly and
        # never hydrate the multi-megabyte archival bundle.
        state_domain = ucs.assemble_from_snapshot_bundle(
            result.claim,
            bundle=result.snapshot_bundle,
        )

    snapshot_available = state_domain is not None

    # A durable compact snapshot is the canonical Plane B read model. Its state
    # is already assembled by the UCS persistence boundary, so the route only
    # serializes it and never recalculates subsystem truth.
    if snapshot_available:
        state = _json_safe(state_domain)

        # Temporal Trust is live governed state rather than a historical
        # browser calculation. Project its exact current snapshot into Plane B
        # so the Internal View can distinguish CURRENT, STALE and REVALIDATION
        # REQUIRED without inventing temporal state.
        resolved_version = (
            version_number
            if version_number is not None
            else result.claim.specification.identity.version_number
        )
        temporal_snapshot = TemporalTrustService(db).get_claim_temporal_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )
        temporal_payload = _json_safe(temporal_snapshot)
        if not isinstance(temporal_payload, dict):
            temporal_payload = {"state": "UNKNOWN"}

        freshness = getattr(
            getattr(result.claim, "specification", None),
            "freshness_revalidation",
            None,
        )
        scope = getattr(getattr(result.claim, "specification", None), "scope", None)
        has_window = bool(getattr(scope, "period_start", None) or getattr(scope, "period_end", None))
        policy_mode = getattr(freshness, "policy_mode", None) or ("WINDOW_BOUND" if has_window else "EVENT_DRIVEN")
        temporal_applicable = bool(
            has_window
            or getattr(freshness, "event_triggers", ())
            or getattr(freshness, "review_conditions", ())
        )
        temporal_payload["applicable"] = temporal_applicable
        temporal_payload["policy_mode"] = policy_mode
        temporal_payload["freshness_mode"] = getattr(freshness, "freshness_mode", None)
        temporal_payload["freshness_basis"] = getattr(freshness, "freshness_basis", None)
        temporal_payload["stale_policy"] = getattr(freshness, "stale_policy", None)
        temporal_payload["policy_basis"] = getattr(freshness, "policy_basis", None)
        temporal_payload["policy_notes"] = getattr(freshness, "notes", None)
        temporal_payload["expected_freshness_seconds"] = getattr(freshness, "expected_freshness_seconds", None)
        temporal_payload["evidence_age_limit_seconds"] = getattr(freshness, "evidence_age_limit_seconds", None)
        temporal_payload["event_triggers"] = list(getattr(freshness, "event_triggers", ()) or ())
        temporal_payload["review_conditions"] = list(getattr(freshness, "review_conditions", ()) or ())
        temporal_payload["revalidation_scope"] = list(getattr(freshness, "revalidation_scope", ()) or ())
        temporal_payload["revalidation_status"] = (
            "REQUIRED" if temporal_payload.get("revalidation_required") is True
            else "APPLICABLE · NO REVALIDATION REQUIRED" if temporal_applicable
            else "NOT_APPLICABLE"
        )
        temporal_payload["trigger_state"] = (
            "OPEN_TRIGGER" if temporal_payload.get("revalidation_required") is True
            else "NO_OPEN_TRIGGER"
        )
        state["temporal_trust"] = temporal_payload

        canonical_status = getattr(
            state_domain.status,
            "value",
            str(state_domain.status),
        )
        state["materialized"] = canonical_status != "DEFINED"
        state["snapshot_available"] = True
    else:
        state = _build_defined_state_payload(
            result.claim
        )
        canonical_status = "DEFINED"

    definition_payload = _build_definition_payload(
        result.claim
    )
    authoring_contract = ucs.get_claim_authoring_contract(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if authoring_contract is not None:
        definition_payload["authoring_contract"] = _json_safe(
            authoring_contract
        )
    after_definition = perf_counter()

    composition_payload = _build_composition_payload(
        result.claim
    )
    after_composition = perf_counter()

    response = UCSClaimRouteResponse(
        claim=_build_claim_payload(
            result.claim,
            requested_claim_type=claim_type,
        ),
        definition=definition_payload,
        state=state,
        composition=composition_payload,
        metadata={
            "ucs_version": ucs.VERSION,
            "route_version": "1.0",
            "cache_status": (
                result.cache_status.value
                if hasattr(
                    result.cache_status,
                    "value",
                )
                else str(result.cache_status)
            ),
            "source": result.source,
            "plane_a_available": True,
            "plane_b_materialized": bool(
                snapshot_available
                and canonical_status != "DEFINED"
            ),
            "plane_b_status": canonical_status,
            "snapshot_available": snapshot_available,
            "path": (
                result.metadata.get(
                    "path"
                )
                if result.metadata
                else None
            ),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": (
                version_number
                if version_number is not None
                else result.claim.specification.identity.version_number
            ),
        },
    )
    finished = perf_counter()

    print(
        "[UCS DEBUG][GET]",
        {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": (
                version_number
                if version_number is not None
                else result.claim.specification.identity.version_number
            ),
            "snapshot_available": snapshot_available,
            "cache_status": (
                result.cache_status.value
                if hasattr(result.cache_status, "value")
                else str(result.cache_status)
            ),
            "load_seconds": round(after_load - started, 6),
            "state_and_json_seconds": round(after_definition - after_load, 6),
            "composition_seconds": round(after_composition - after_definition, 6),
            "response_build_seconds": round(finished - after_composition, 6),
            "total_seconds": round(finished - started, 6),
        },
        flush=True,
    )

    return response


def _load_v2_governed_claim(*, ucs: ClaimOperationsService, workspace_id: int, claim_id: int, version_number: int | None):
    result = ucs.load_claim_state(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, load_snapshot=False)
    if not result.found or result.claim is None:
        raise HTTPException(status_code=404, detail="Canonical V2 claim/version not found.")
    return result.claim


def _governance_claim_context(claim: Any) -> tuple[str, int, int]:
    identity = claim.specification.identity
    return claim.lifecycle.lifecycle.value, identity.claim_id, identity.version_number


def _create_governance_record(
    record_type: str,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int | None,
    payload: UCSClaimGovernanceRequest,
    current_user: User,
    db: Session,
    ucs: ClaimOperationsService,
):
    claim = _load_v2_governed_claim(
        ucs=ucs,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    lifecycle, canonical_claim_id, canonical_version = (
        _governance_claim_context(claim)
    )

    service = ClaimGovernanceService(db)
    structured_payload = dict(payload.payload or {})

    actor_identity = {
        key: value
        for key, value in {
            "name": payload.person_name,
            "title": payload.person_title,
            "organization": payload.organization,
        }.items()
        if value is not None and str(value).strip()
    }

    if actor_identity:
        structured_payload["actor_identity"] = actor_identity

    status = payload.status

    if record_type == "REVIEW":
        assessment = _canonical_review_assessment(
            payload.assessment
        )

        if assessment not in REVIEW_ASSESSMENTS:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Review assessment must be one of: "
                    "SUPPORTS_CLAIM, PARTIALLY_SUPPORTS_CLAIM, "
                    "INCONCLUSIVE, PARTIALLY_CONTRADICTS_CLAIM, "
                    "CONTRADICTS_CLAIM."
                ),
            )

        if payload.confidence is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Review confidence is required and must be "
                    "between 0 and 100."
                ),
            )

        if not payload.person_name or not payload.person_name.strip():
            raise HTTPException(
                status_code=422,
                detail="Reviewer name is required.",
            )

        if not payload.person_title or not payload.person_title.strip():
            raise HTTPException(
                status_code=422,
                detail="Reviewer professional title is required.",
            )

        structured_payload["review"] = {
            "assessment": assessment,
            "confidence": float(payload.confidence),
            "reviewer": {
                "name": payload.person_name.strip(),
                "title": payload.person_title.strip(),
                "organization": (
                    payload.organization.strip()
                    if payload.organization
                    and payload.organization.strip()
                    else None
                ),
                "type": (
                    payload.reviewer_type.strip().upper()
                    if payload.reviewer_type
                    and payload.reviewer_type.strip()
                    else None
                ),
                "independence_status": (
                    payload.independence_status.strip().upper()
                    if payload.independence_status
                    and payload.independence_status.strip()
                    else None
                ),
            },
        }

        status = {
            "SUPPORTS_CLAIM": "POSITIVE",
            "PARTIALLY_SUPPORTS_CLAIM": "POSITIVE",
            "INCONCLUSIVE": "NEUTRAL",
            "PARTIALLY_CONTRADICTS_CLAIM": "NEGATIVE",
            "CONTRADICTS_CLAIM": "NEGATIVE",
        }[assessment]

    else:
        if status is None:
            status = {
                "DISPUTE": "OPEN",
                "CHALLENGE": "OPEN",
                "APPROVAL": "PENDING",
            }[record_type]

    common = dict(
        workspace_id=workspace_id,
        claim_id=canonical_claim_id,
        version_number=canonical_version,
        lifecycle=lifecycle,
        actor_id=str(current_user.id),
        status=status,
        title=payload.title,
        summary=payload.summary,
        reason=payload.reason,
        outcome=payload.outcome,
        payload=structured_payload,
    )

    try:
        creators = {
            "REVIEW": service.create_review,
            "DISPUTE": service.create_dispute,
            "CHALLENGE": service.create_challenge,
            "APPROVAL": service.create_approval,
        }
        record = creators[record_type](**common)
        db.commit()
        return record
    except ClaimGovernanceError as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.get("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/history")
def get_ucs_claim_governance_history(workspace_id: int, claim_id: int, version_number: int | None = Query(default=None, ge=1), _: Any = Depends(require_ucs_workspace_access), db: Session = Depends(get_db), ucs: ClaimOperationsService = Depends(get_ucs_service)):
    claim = _load_v2_governed_claim(ucs=ucs, workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
    _, canonical_claim_id, canonical_version = _governance_claim_context(claim)
    return ClaimGovernanceService(db).list_history(workspace_id=workspace_id, claim_id=canonical_claim_id, version_number=canonical_version)


@router.post("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/reviews")
def create_ucs_claim_review(workspace_id: int, claim_id: int, payload: UCSClaimGovernanceRequest, version_number: int | None = Query(default=None, ge=1), current_user: User = Depends(get_current_user), _: Any = Depends(require_ucs_workspace_access), db: Session = Depends(get_db), ucs: ClaimOperationsService = Depends(get_ucs_service)):
    return _create_governance_record("REVIEW", workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, payload=payload, current_user=current_user, db=db, ucs=ucs)


@router.post("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/disputes")
def create_ucs_claim_dispute(workspace_id: int, claim_id: int, payload: UCSClaimGovernanceRequest, version_number: int | None = Query(default=None, ge=1), current_user: User = Depends(get_current_user), _: Any = Depends(require_ucs_workspace_access), db: Session = Depends(get_db), ucs: ClaimOperationsService = Depends(get_ucs_service)):
    return _create_governance_record("DISPUTE", workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, payload=payload, current_user=current_user, db=db, ucs=ucs)


@router.post("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/challenges")
def create_ucs_claim_challenge(workspace_id: int, claim_id: int, payload: UCSClaimGovernanceRequest, version_number: int | None = Query(default=None, ge=1), current_user: User = Depends(get_current_user), _: Any = Depends(require_ucs_workspace_access), db: Session = Depends(get_db), ucs: ClaimOperationsService = Depends(get_ucs_service)):
    return _create_governance_record("CHALLENGE", workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, payload=payload, current_user=current_user, db=db, ucs=ucs)


@router.post("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/approvals")
def create_ucs_claim_approval(workspace_id: int, claim_id: int, payload: UCSClaimGovernanceRequest, version_number: int | None = Query(default=None, ge=1), current_user: User = Depends(get_current_user), _: Any = Depends(require_ucs_workspace_access), db: Session = Depends(get_db), ucs: ClaimOperationsService = Depends(get_ucs_service)):
    return _create_governance_record("APPROVAL", workspace_id=workspace_id, claim_id=claim_id, version_number=version_number, payload=payload, current_user=current_user, db=db, ucs=ucs)


@router.patch("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/{record_id}")
def update_ucs_claim_governance_record(
    workspace_id: int,
    claim_id: int,
    record_id: int,
    payload: UCSClaimGovernanceStatusRequest,
    current_user: User = Depends(get_current_user),
    _: Any = Depends(require_ucs_workspace_access),
    db: Session = Depends(get_db),
):
    require_workspace_operator_or_owner(
        workspace_id,
        current_user,
        db,
    )

    service = ClaimGovernanceService(db)

    row = (
        db.query(UCSClaimGovernanceRecord)
        .filter(
            UCSClaimGovernanceRecord.id == record_id,
            UCSClaimGovernanceRecord.workspace_id == workspace_id,
            UCSClaimGovernanceRecord.claim_id == claim_id,
        )
        .first()
    )

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Governance record not found.",
        )

    try:
        result = service.update_status(
            record_id=record_id,
            workspace_id=workspace_id,
            actor_id=str(current_user.id),
            status=payload.status,
            outcome=payload.outcome,
            reason=payload.reason,
        )
        db.commit()
        return result

    except ClaimGovernanceError as exc:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


__all__ = [
    "UCSCreateDraftClaimRequest",
    "UCSCreateDraftClaimResponse",
    "UCSUpdateDraftClaimRequest",
    "UCSEvidenceTemporalScopeRequest",
    "UCSClaimInventoryResponse",
    "UCSClaimLibraryResponse",
    "UCSClaimRouteResponse",
    "UCSClaimMaterializationResponse",
    "UCSClaimLifecycleProgressResponse",
    "UCSClaimLifecycleResponse",
    "create_ucs_draft_claim",
    "update_ucs_draft_claim",
    "verify_ucs_claim",
    "publish_ucs_claim",
    "lock_ucs_claim",
    "materialize_ucs_claim",
    "list_ucs_claims",
    "get_ucs_claim",
    "get_ucs_service",
    "require_ucs_workspace_access",
    "UCSClaimGovernanceRequest",
    "UCSClaimGovernanceStatusRequest",
    "get_ucs_claim_governance_history",
    "create_ucs_claim_review",
    "create_ucs_claim_dispute",
    "create_ucs_claim_challenge",
    "create_ucs_claim_approval",
    "update_ucs_claim_governance_record",
    "router",
]
