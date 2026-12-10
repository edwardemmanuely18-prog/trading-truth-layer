"""Strict bridge from persisted UCS claims to bounded IEC acquisition requests.

This bridge deliberately does not own a second claim/evidence taxonomy. The
caller must supply a resolver that projects the persisted UCS requirement
profile into the existing, versioned Universal Evidence Contract requirements.
Unknown or lossy scope dimensions fail closed instead of being dropped.

The returned request is not yet eligible for planning: the route/service layer
must pass the *same persisted* ClaimScope to
InstitutionalEvidenceConnectivityService.plan_claim_acquisition(), which marks
its canonical scope as resolved and applies the source-environment boundary.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from uuid import uuid4

from ..contracts.common import AcquisitionPurpose, ContractValidationError, Pillar
from ..contracts.request import (
    EvidenceAcquisitionRequest,
    EvidenceRequirement as IECRequirement,
    EvidenceScope,
    RoutePolicy,
    TimeScope,
)


class UCSClaimRequestBridgeError(ContractValidationError):
    """The persisted UCS claim cannot be represented as a safe IEC request."""


RequirementResolver = Callable[..., Iterable[IECRequirement]]
SourceIdResolver = Callable[[int, str, tuple[str, ...]], Iterable[str]]


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def _strings(value: Any, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = (value,)
    else:
        try:
            items = tuple(value)
        except TypeError as exc:
            raise UCSClaimRequestBridgeError(f"{field_name} must be a collection of identifiers") from exc
    output: list[str] = []
    for item in items:
        token = str(item).strip()
        if not token:
            raise UCSClaimRequestBridgeError(f"{field_name} contains an empty identifier")
        if token not in output:
            output.append(token)
    return tuple(output)


def _read_scope_value(scope: Any, name: str) -> Any:
    return scope.get(name) if isinstance(scope, dict) else getattr(scope, name, None)


def _parse_aware_datetime(value: Any, field_name: str) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise UCSClaimRequestBridgeError(f"canonical claim {field_name} is not valid ISO-8601") from exc
    else:
        raise UCSClaimRequestBridgeError(f"canonical claim {field_name} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise UCSClaimRequestBridgeError(f"canonical claim {field_name} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _intersect_constraint(
    current: tuple[str, ...],
    boundary_values: tuple[str, ...],
    *,
    boundary_type: str,
) -> tuple[str, ...]:
    if not boundary_values:
        raise UCSClaimRequestBridgeError(f"{boundary_type} INCLUDE boundary has no values")
    if not current:
        return boundary_values
    intersection = tuple(value for value in current if value in set(boundary_values))
    if not intersection:
        raise UCSClaimRequestBridgeError(
            f"canonical claim scope has contradictory {boundary_type} constraints"
        )
    return intersection


def _canonical_scope_to_iec(
    scope: Any,
    *,
    workspace_id: int,
    institutional_profile_id: str,
    source_id_resolver: SourceIdResolver | None,
) -> tuple[EvidenceScope, tuple[str, ...]]:
    """Convert only scope dimensions with lossless, enforceable UEC mappings."""
    status = _enum_value(_read_scope_value(scope, "resolution_status"))
    if status != "DEFINED":
        raise UCSClaimRequestBridgeError(
            "claim acquisition requires a persisted UCS ClaimScope with resolution_status DEFINED; "
            f"received {status or 'UNSET'}"
        )

    # Several UCS dimensions have no equivalent in the current UEC EvidenceScope.
    # Do not collapse them into unrelated dimensions or hide them in description.
    unsupported_dimensions = {
        "member_ids": "MEMBER scope is not representable by the current UEC scope contract",
        "asset_classes": "ASSET scope is not representable by the current UEC scope contract",
        "symbols": (
            "UCS symbol scope is not representable by the current UEC EvidenceScope; "
            "symbols must not be relabelled as instrument IDs"
        ),
        "aggregation_level": "aggregation scope is not representable by the current UEC scope contract",
        "instrument_ids": (
            "instrument_ids is not a field in the current canonical UCS ClaimScope contract"
        ),
    }
    for name, explanation in unsupported_dimensions.items():
        value = _read_scope_value(scope, name)
        if value:
            raise UCSClaimRequestBridgeError(explanation)

    period_start = _parse_aware_datetime(_read_scope_value(scope, "period_start"), "period_start")
    period_end = _parse_aware_datetime(_read_scope_value(scope, "period_end"), "period_end")
    if (period_start is None) != (period_end is None):
        raise UCSClaimRequestBridgeError(
            "claim period scope must supply both period_start and period_end; open-ended acquisition is not implicit"
        )
    if period_start and period_end and period_start > period_end:
        raise UCSClaimRequestBridgeError("claim period_start is after period_end")

    dimensions: dict[str, tuple[str, ...]] = {
        "entity_ids": _strings(_read_scope_value(scope, "entity_ids"), "entity_ids"),
        "account_ids": _strings(_read_scope_value(scope, "account_ids"), "account_ids"),
        "strategy_ids": _strings(_read_scope_value(scope, "strategies"), "strategies"),
        # The current canonical UCS ClaimScope exposes symbols, not instrument_ids.
        # These identifier classes are not interchangeable; unsupported symbols
        # are rejected above rather than silently relabelled.
        "instrument_ids": (),
        "jurisdictions": _strings(_read_scope_value(scope, "jurisdictions"), "jurisdictions"),
        "currencies": _strings(_read_scope_value(scope, "currencies"), "currencies"),
    }

    source_constraints: list[tuple[str, ...]] = []
    direct_source_ids = _strings(_read_scope_value(scope, "source_ids"), "source_ids")
    if direct_source_ids:
        source_constraints.append(direct_source_ids)

    boundary_to_scope_field = {
        "ENTITY": "entity_ids",
        "ACCOUNT": "account_ids",
        "STRATEGY": "strategy_ids",
        "CURRENCY": "currencies",
        "JURISDICTION": "jurisdictions",
    }
    boundaries = _read_scope_value(scope, "boundaries") or ()
    seen_environment_boundary = False
    for boundary in boundaries:
        boundary_type = _enum_value(_read_scope_value(boundary, "boundary_type"))
        mode = _enum_value(_read_scope_value(boundary, "mode") or "INCLUDE")
        values = _strings(_read_scope_value(boundary, "values"), f"{boundary_type.lower()} boundary values")

        if boundary_type == "SOURCE_ENVIRONMENT":
            # The canonical source-environment adapter keeps INCLUDE/EXCLUDE
            # semantics and canonical labels in a dedicated request field.
            if seen_environment_boundary:
                raise UCSClaimRequestBridgeError("multiple SOURCE_ENVIRONMENT boundaries are not supported")
            if mode not in {"INCLUDE", "EXCLUDE"} or not values:
                raise UCSClaimRequestBridgeError("SOURCE_ENVIRONMENT boundary must have mode INCLUDE/EXCLUDE and non-empty values")
            seen_environment_boundary = True
            continue

        if mode != "INCLUDE":
            raise UCSClaimRequestBridgeError(
                f"{boundary_type or 'unknown'} EXCLUDE boundary cannot be enforced by the current UEC scope contract"
            )

        if boundary_type in boundary_to_scope_field:
            field_name = boundary_to_scope_field[boundary_type]
            dimensions[field_name] = _intersect_constraint(
                dimensions[field_name], values, boundary_type=boundary_type
            )
        elif boundary_type == "SOURCE":
            source_constraints.append(values)
        elif boundary_type == "PERIOD":
            raise UCSClaimRequestBridgeError(
                "PERIOD boundaries must be represented by canonical period_start/period_end, not an untyped values list"
            )
        elif boundary_type in {"MEMBER", "ASSET", "AGGREGATION"}:
            raise UCSClaimRequestBridgeError(
                f"{boundary_type} boundary cannot be enforced by the current UEC scope contract"
            )
        else:
            raise UCSClaimRequestBridgeError(f"unsupported canonical claim scope boundary type: {boundary_type or 'UNKNOWN'}")

    eligible_source_ids: tuple[str, ...] = ()
    if source_constraints:
        if source_id_resolver is None:
            raise UCSClaimRequestBridgeError(
                "claim source boundary requires a workspace/profile-scoped canonical source ID resolver"
            )
        resolved_constraints: list[set[str]] = []
        for constraint in source_constraints:
            resolved = _strings(
                source_id_resolver(workspace_id, institutional_profile_id, constraint),
                "resolved source_node_ids",
            )
            if len(resolved) != len(constraint):
                raise UCSClaimRequestBridgeError(
                    "canonical source boundary did not resolve every source identifier uniquely in this profile"
                )
            resolved_constraints.append(set(resolved))
        selected = set.intersection(*resolved_constraints) if resolved_constraints else set()
        if not selected:
            raise UCSClaimRequestBridgeError("canonical source boundaries resolve to an empty source set")
        eligible_source_ids = tuple(sorted(selected))

    description = _read_scope_value(scope, "scope_notes")
    return (
        EvidenceScope(
            entity_ids=dimensions["entity_ids"],
            account_ids=dimensions["account_ids"],
            strategy_ids=dimensions["strategy_ids"],
            instrument_ids=dimensions["instrument_ids"],
            jurisdictions=dimensions["jurisdictions"],
            currencies=dimensions["currencies"],
            description=str(description).strip() if description else None,
        ),
        eligible_source_ids,
    )


def build_iec_request_from_ucs_claim(
    *,
    canonical_claim: Any,
    institutional_profile_id: str,
    requirement_resolver: RequirementResolver,
    source_id_resolver: SourceIdResolver | None = None,
    route_policy: RoutePolicy | None = None,
    purpose: AcquisitionPurpose = AcquisitionPurpose.CLAIM_EVIDENCE,
    allow_partial_results: bool = False,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
    request_id: str | None = None,
) -> EvidenceAcquisitionRequest:
    """Build a bounded UEC request from an already-loaded canonical UCS claim.

    ``requirement_resolver`` must adapt the existing UCS requirements into UEC
    requirement contracts. IEC does not invent evidence-family mappings or
    required fields. The returned request remains unplanned until the caller
    passes the same persisted ClaimScope into ``plan_claim_acquisition``.
    """
    if canonical_claim is None or not callable(requirement_resolver):
        raise UCSClaimRequestBridgeError("canonical_claim and an authoritative requirement_resolver are required")

    specification = getattr(canonical_claim, "specification", None)
    identity = getattr(specification, "identity", None)
    scope = getattr(specification, "scope", None)
    profile = getattr(specification, "evidence_requirements", None)
    claim_type = _enum_value(getattr(specification, "claim_type", None))

    if identity is None or scope is None or profile is None:
        raise UCSClaimRequestBridgeError(
            "canonical UCS claim must contain identity, persisted ClaimScope, and evidence requirement profile"
        )
    claim_workspace_id = getattr(identity, "workspace_id", None)
    claim_id = getattr(identity, "claim_id", None)
    version_number = getattr(identity, "version_number", None)
    if not isinstance(claim_workspace_id, int) or claim_workspace_id <= 0:
        raise UCSClaimRequestBridgeError("canonical UCS claim has no valid workspace identity")
    if claim_id is None or int(claim_id) <= 0 or not isinstance(version_number, int) or version_number < 1:
        raise UCSClaimRequestBridgeError("canonical UCS claim has no valid persisted claim/version identity")
    if claim_type == "TRUST_INTELLIGENCE":
        raise UCSClaimRequestBridgeError(
            "IEC must not acquire raw evidence directly for TRUST_INTELLIGENCE; use canonical lower-pillar state"
        )
    if not institutional_profile_id or not str(institutional_profile_id).strip():
        raise UCSClaimRequestBridgeError("institutional_profile_id is required")

    requirements = tuple(requirement_resolver(canonical_claim=canonical_claim, requirement_profile=profile) or ())
    if not requirements:
        raise UCSClaimRequestBridgeError("canonical UCS requirement resolver returned no acquisition requirements")
    if not all(isinstance(item, IECRequirement) for item in requirements):
        raise UCSClaimRequestBridgeError(
            "requirement_resolver must return existing IEC Universal Evidence Contract requirement objects"
        )
    requirement_ids = [item.requirement_id for item in requirements]
    if len(requirement_ids) != len(set(requirement_ids)):
        raise UCSClaimRequestBridgeError("resolved UEC requirement IDs must be unique")
    if any(not item.source_acquisition_required for item in requirements):
        raise UCSClaimRequestBridgeError(
            "requirement_resolver returned a non-acquisition requirement; resolve registry/subsystem-derived requirements elsewhere"
        )
    if any(Pillar.TRUST_INTELLIGENCE in item.pillar_refs for item in requirements):
        raise UCSClaimRequestBridgeError("IEC does not acquire raw evidence for TRUST_INTELLIGENCE requirements")

    converted_scope, eligible_source_ids = _canonical_scope_to_iec(
        scope,
        workspace_id=claim_workspace_id,
        institutional_profile_id=str(institutional_profile_id).strip(),
        source_id_resolver=source_id_resolver,
    )
    claim_period_start = _parse_aware_datetime(_read_scope_value(scope, "period_start"), "period_start")
    claim_period_end = _parse_aware_datetime(_read_scope_value(scope, "period_end"), "period_end")
    if claim_period_start and claim_period_end:
        constrained: list[IECRequirement] = []
        for requirement in requirements:
            time_scope = requirement.time_scope
            if time_scope.as_of is not None:
                as_of = time_scope.as_of.astimezone(timezone.utc)
                if not (claim_period_start <= as_of <= claim_period_end):
                    raise UCSClaimRequestBridgeError(
                        f"requirement {requirement.requirement_id} as_of lies outside the canonical claim period"
                    )
                constrained.append(requirement)
                continue
            start = time_scope.start.astimezone(timezone.utc) if time_scope.start else claim_period_start
            end = time_scope.end.astimezone(timezone.utc) if time_scope.end else claim_period_end
            start = max(start, claim_period_start)
            end = min(end, claim_period_end)
            if start > end:
                raise UCSClaimRequestBridgeError(
                    f"requirement {requirement.requirement_id} time window does not intersect the canonical claim period"
                )
            constrained.append(replace(requirement, time_scope=TimeScope(start=start, end=end)))
        requirements = tuple(constrained)
    now = datetime.now(timezone.utc)
    claim_ref = f"ucs:{claim_workspace_id}:{int(claim_id)}:v{version_number}"
    methodology_version = str(getattr(profile, "methodology_version", "") or "").strip()
    if not methodology_version:
        raise UCSClaimRequestBridgeError("canonical UCS evidence requirement profile has no methodology version")

    # canonical_claim_scope_resolved intentionally remains False here. The service
    # must call plan_claim_acquisition() with the same server-loaded ClaimScope.
    # Callers may provide a deterministic request ID when implementing a scoped
    # idempotency contract. Validate it rather than silently replacing bad input.
    if request_id is not None:
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id.strip()) > 128:
            raise UCSClaimRequestBridgeError("request_id must be a non-empty string of at most 128 characters")
        resolved_request_id = request_id.strip()
    else:
        resolved_request_id = f"iec-request:{uuid4().hex}"

    return EvidenceAcquisitionRequest(
        workspace_id=claim_workspace_id,
        institutional_profile_id=str(institutional_profile_id).strip(),
        purpose=purpose,
        requirements=requirements,
        request_id=resolved_request_id,
        idempotency_key=(str(idempotency_key).strip() if idempotency_key else f"iec:{uuid4().hex}"),
        correlation_id=(str(correlation_id).strip() if correlation_id else f"corr:{uuid4().hex}"),
        scope=converted_scope,
        claim_ref=claim_ref,
        requirement_profile_ref=f"ucs:{claim_type}",
        requirement_profile_version=methodology_version,
        eligible_source_ids=eligible_source_ids,
        route_policy=route_policy or RoutePolicy(allow_declared_capabilities=False),
        allow_partial_results=bool(allow_partial_results),
        created_at=now,
        metadata={
            "request_origin": "PERSISTED_UCS_CLAIM",
            "ucs_claim_type": claim_type,
            "ucs_claim_version": version_number,
            "ucs_requirement_methodology_version": methodology_version,
        },
        canonical_claim_scope_resolved=False,
    )


__all__ = [
    "RequirementResolver",
    "SourceIdResolver",
    "UCSClaimRequestBridgeError",
    "build_iec_request_from_ucs_claim",
]
