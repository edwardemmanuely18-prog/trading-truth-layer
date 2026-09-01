

from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from app.api.deps import (
    get_current_user,
    get_ucs_service,
    require_workspace_member,
)

from app.core.db import get_db
from app.models.user import User
from app.services.claim_operations_v2 import (
    AuthorityModel,
    ClaimOperationsService,
    ClaimScope,
    ClaimType,
    ConsumerProfile,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
)

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationError,
    ClaimMaterializationService,
)


router = APIRouter(
    tags=["UCS V2"],
)


class UCSClaimInventoryResponse(BaseModel):
    """Stable workspace-level canonical UCS V2 claim inventory."""

    workspace_id: int
    total: int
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
    temporal_notes: str | None = None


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

    evidence_classes: str | None = None
    source_classes: str | None = None
    authority_requirements: str | None = None
    independence_requirements: str | None = None
    coverage_requirements: str | None = None
    verification_depth: str | None = None
    evidence_quality_notes: str | None = None

    temporal_scope: UCSEvidenceTemporalScopeRequest

    evidence_scope: str | None = None
    verification_method: str | None = None
    sufficiency_rules: str | None = None
    materiality_context: str | None = None
    freshness_revalidation: str | None = None

    methodology_notes: str | None = None


class UCSCreateDraftClaimResponse(BaseModel):
    """
    Stable response returned after a canonical UCS V2 draft is created.
    """

    claim: dict[str, Any]
    navigation: dict[str, Any]
    metadata: dict[str, Any]

class UCSClaimMaterializationResponse(BaseModel):
    """
    Stable frontend-facing response for one V2 claim materialization run.

    The endpoint returns orchestration state and bounded identifiers.
    Actual evidence, TPS and TVS state remains available through the
    canonical UCS read endpoint after snapshot persistence.
    """

    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: str

    snapshot_id: str
    generated_at: str
    elapsed_seconds: float

    eligibility: dict[str, Any]
    tps: dict[str, Any]
    tvs: dict[str, Any]

    navigation: dict[str, Any]
    metadata: dict[str, Any]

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


def require_ucs_workspace_access(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return require_workspace_member(
        workspace_id,
        current_user,
        db,
    )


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
        "workspace_id": identity.workspace_id,
        "name": specification.name,
        "claim_type": actual_claim_type.value,
        "layer": specification.layer.value,
        "pillar_number": specification.pillar_number,
        "purpose": specification.purpose,
        "institutional_question": (
            specification.institutional_question
        ),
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
            "TRUST_INTELLIGENCE",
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
    _: Any = Depends(
        require_ucs_workspace_access
    ),
    ucs: ClaimOperationsService = Depends(
        get_ucs_service
    ),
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

    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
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

    try:
        materializer = ClaimMaterializationService(
            claim_service=ucs,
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

    except ClaimMaterializationError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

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

    except OperationalError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "UCS materialization database connection was unavailable. "
                "The canonical claim was not fabricated or partially returned. "
                "Retry the operation after the database connection is healthy."
            ),
        ) from exc

    identity = claim.specification.identity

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

    scope = ClaimScope(
        period_start=period_start,
        period_end=period_end,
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

    try:
        result = ucs.create_draft_claim(
            workspace_id=workspace_id,
            claim_type=payload.claim_type,
            name=payload.name,
            actor_id=str(current_user.id),
            purpose=payload.purpose,
            business_context=payload.business_context,
            decision_context=payload.decision_supported,
            scope=scope,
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


def _apply_ucs_lifecycle_transition(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int | None,
    ucs: ClaimOperationsService,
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
    try:
        transition_fn = getattr(ucs, action)
        transition_result = transition_fn(
            claim,
            actor_id=actor_id,
            reason=reason,
        )
        transitioned = transition_result.claim
        persisted = ucs.persist_claim(claim=transitioned)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OperationalError as exc:
        raise HTTPException(status_code=503, detail="Claim lifecycle persistence is temporarily unavailable.") from exc

    identity = persisted.specification.identity
    lifecycle = persisted.lifecycle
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
        metadata={"ucs_version": ucs.VERSION, "operation": action.upper(), "persisted": True},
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
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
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
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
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
):
    return _apply_ucs_lifecycle_transition(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        ucs=ucs,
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
    _: Any = Depends(
        require_ucs_workspace_access
    ),
    ucs: ClaimOperationsService = Depends(
        get_ucs_service
    ),
):
    """
    Request-facing UCS V2 claim read endpoint.

    The route is intentionally thin:
        authorization → canonical service → bounded serialization.
    """
    result = ucs.load_claim_state(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
    )

    if not result.found:
        raise HTTPException(
            status_code=404,
            detail="Claim not found",
        )

    if result.claim is None:
        raise HTTPException(
            status_code=404,
            detail="Canonical claim is unavailable.",
        )

    snapshot_available = (
        result.snapshot_bundle is not None
    )

    # A durable snapshot row is not, by itself, sufficient to label Plane B
    # as a usable materialized state. Reconstruct the canonical state once and
    # expose its actual UCS status to the caller. This keeps the route as a
    # serialization boundary and prevents a stale/empty snapshot from being
    # represented as healthy materialization merely because a row exists.
    if snapshot_available:
        state_domain = ucs.assemble_from_snapshot_bundle(
            result.claim,
            bundle=result.snapshot_bundle,
        )
        state = _json_safe(state_domain)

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

    return UCSClaimRouteResponse(
        claim=_build_claim_payload(
            result.claim,
            requested_claim_type=claim_type,
        ),
        definition=_build_definition_payload(
            result.claim
        ),
        state=state,
        composition=_build_composition_payload(
            result.claim
        ),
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


__all__ = [
    "UCSCreateDraftClaimRequest",
    "UCSCreateDraftClaimResponse",
    "UCSEvidenceTemporalScopeRequest",
    "UCSClaimInventoryResponse",
    "UCSClaimRouteResponse",
    "UCSClaimMaterializationResponse",
    "UCSClaimLifecycleResponse",
    "create_ucs_draft_claim",
    "verify_ucs_claim",
    "publish_ucs_claim",
    "lock_ucs_claim",
    "materialize_ucs_claim",
    "list_ucs_claims",
    "get_ucs_claim",
    "get_ucs_service",
    "require_ucs_workspace_access",
    "router",
]
