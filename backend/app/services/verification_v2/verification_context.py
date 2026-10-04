from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.evidence_contract_v2.registry import build_evidence_inventory, claim_analytical_contract

from .verification_models import (
    EvidenceProfile,
    VerificationDataState,
    VerificationScope,
)


class VerificationContextError(ValueError):
    """Raised when the canonical TVS V2 context is structurally invalid."""


SEMANTIC_KEYS = {
    # Layer I
    "identity",
    "infrastructure",

    # Layer II
    "trading",
    "risk",
    "governance",

    # Financial is intentionally its own evidence family.
    "financial",

    # Supporting / analytical evidence
    "reviews",
    "disputes",
    "audit_events",
    "integrity_scans",
    "integrity_alerts",
}


class VerificationContext:
    """
    Canonical V2 input boundary to TVS.

    The context is claim-scoped. Evidence is already canonicalized upstream
    by Evidence Registry and constrained upstream by UCS.

    TVS consumes this context; it does not acquire provider evidence.
    """

    __slots__ = (
        "scope",
        "claim",
        "workspace",
        "evidence",
        "eligible_evidence_records",
        "evidence_profile",
        "evidence_assessment_context",
        "reconciliation_context",
        "coverage_context",
        "freshness_context",
        "authority_context",
        "independence_context",
        "dependency_context",
        "representation_context",
        "sufficiency_context",
        "tps_performance",
        "das_result",
        "normalized_calculation_context",
        "evidence_reasoning_context",
        "governance_context",
        "integrity_context",
        "review_context",
        "dispute_context",
        "metadata",
    )

    def __init__(
        self,
        *,
        scope: VerificationScope,
        claim: Any = None,
        workspace: Any = None,
        evidence: Mapping[str, Sequence[Any]] | None = None,
        evidence_profile: EvidenceProfile | None = None,
        eligible_evidence_records: Sequence[Any] | None = None,
        reconciliation_context: Mapping[str, Any] | None = None,
        coverage_context: Mapping[str, Any] | None = None,
        freshness_context: Mapping[str, Any] | None = None,
        authority_context: Mapping[str, Any] | None = None,
        independence_context: Mapping[str, Any] | None = None,
        dependency_context: Mapping[str, Any] | None = None,
        representation_context: Mapping[str, Any] | None = None,
        sufficiency_context: Mapping[str, Any] | None = None,
        tps_performance: Any = None,
        das_result: Any = None,
        normalized_calculation_context: Any = None,
        evidence_reasoning_context: Any = None,
        governance_context: Mapping[str, Any] | None = None,
        integrity_context: Mapping[str, Any] | None = None,
        review_context: Mapping[str, Any] | None = None,
        dispute_context: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.scope = scope
        self.claim = claim
        self.workspace = workspace

        self.evidence = {
            key: tuple(value or ())
            for key, value in (evidence or {}).items()
        }

        self.eligible_evidence_records = tuple(
            eligible_evidence_records or ()
        )

        if not self.eligible_evidence_records:
            flattened: list[Any] = []
            for collection in self.evidence.values():
                flattened.extend(collection)
            self.eligible_evidence_records = tuple(flattened)

        self.evidence_profile = (
            evidence_profile or EvidenceProfile()
        )

        self.evidence_assessment_context = dict(
            evidence_profile.metadata
        )

        self.reconciliation_context = dict(
            reconciliation_context or {}
        )
        self.coverage_context = dict(
            coverage_context or {}
        )
        self.freshness_context = dict(
            freshness_context or {}
        )
        self.authority_context = dict(
            authority_context or {}
        )
        self.independence_context = dict(
            independence_context or {}
        )
        self.dependency_context = dict(
            dependency_context or {}
        )
        self.sufficiency_context = dict(
            sufficiency_context or {}
        )

        self.tps_performance = tps_performance
        self.das_result = das_result
        self.normalized_calculation_context = normalized_calculation_context
        self.evidence_reasoning_context = evidence_reasoning_context

        self.governance_context = dict(
            governance_context or {}
        )
        self.integrity_context = dict(
            integrity_context or {}
        )
        self.review_context = dict(
            review_context or {}
        )
        self.dispute_context = dict(
            dispute_context or {}
        )

        self.metadata = dict(metadata or {})

    @property
    def claim_schema_id(self) -> int:
        return self.scope.claim_schema_id

    @property
    def workspace_id(self) -> int:
        return self.scope.workspace_id

    def evidence_collection(
        self,
        key: str,
    ) -> tuple[Any, ...]:
        return tuple(self.evidence.get(key, ()))

    def all_evidence(self) -> tuple[Any, ...]:
        objects: list[Any] = []

        for collection in self.evidence.values():
            objects.extend(collection)

        return tuple(objects)


def build_verification_context(
    *,
    scope: VerificationScope,
    registry_context: Any,
    claim: Any = None,
    workspace: Any = None,
    tps_performance: Any = None,
    das_result: Any = None,
    normalized_calculation_context: Any = None,
    evidence_reasoning_context: Any = None,
) -> VerificationContext:
    """
    Build a claim-scoped TVS context from canonical Registry output.

    Registry context may be a mapping or an object exposing equivalent
    attributes. No database or provider access occurs here.
    """

    envelope = _normalize_registry_context(registry_context)
    inventory = build_evidence_inventory(envelope)
    existing_profile = _coerce_profile(envelope.get("evidence_profile"))
    raw_claim_type = scope.metadata.get("claim_type") if isinstance(scope.metadata, Mapping) else None
    claim_contract = claim_analytical_contract(raw_claim_type)
    existing_profile = EvidenceProfile(
        state=existing_profile.state, total_objects=existing_profile.total_objects or inventory["evidence_object_count"],
        identity_objects=existing_profile.identity_objects, infrastructure_objects=existing_profile.infrastructure_objects,
        trading_objects=existing_profile.trading_objects, financial_objects=existing_profile.financial_objects,
        risk_objects=existing_profile.risk_objects, governance_objects=existing_profile.governance_objects,
        providers=existing_profile.providers or inventory["observed_providers"],
        evidence_types=existing_profile.evidence_types or inventory["observed_types"],
        evidence_type_counts=inventory["evidence_type_counts"], observed_field_counts=inventory["field_presence"],
        semantic_catalog_version=inventory["catalog_version"], coverage_state=existing_profile.coverage_state,
        freshness_state=existing_profile.freshness_state, reconciliation_state=existing_profile.reconciliation_state,
        limitations=existing_profile.limitations, registry_snapshot_id=existing_profile.registry_snapshot_id,
        metadata={**dict(existing_profile.metadata), "v2_evidence_inventory": inventory, "v2_claim_analytical_contract": claim_contract},
    )
    envelope["evidence_profile"] = existing_profile

    context = VerificationContext(
        scope=scope,
        claim=claim,
        workspace=workspace,
        evidence=envelope["evidence"],
        eligible_evidence_records=envelope.get(
            "eligible_evidence_records",
            (),
        ),
        evidence_profile=_coerce_profile(
            envelope.get("evidence_profile")
        ),
        reconciliation_context=envelope.get(
            "reconciliation_context"
        ),
        coverage_context=envelope.get(
            "coverage_context"
        ),
        freshness_context=envelope.get(
            "freshness_context"
        ),
        authority_context=envelope.get(
            "authority_context"
        ),
        independence_context=envelope.get(
            "independence_context",
        ),
        dependency_context=envelope.get(
            "dependency_context"
        ),
        representation_context=envelope.get(
            "representation_context"
        ),
        sufficiency_context=envelope.get(
            "sufficiency_context"
        ),
        tps_performance=tps_performance,
        das_result=das_result,
        normalized_calculation_context=normalized_calculation_context,
        evidence_reasoning_context=evidence_reasoning_context,
        governance_context=envelope.get(
            "governance_context"
        ),
        integrity_context=envelope.get(
            "integrity_context"
        ),
        review_context=envelope.get(
            "review_context"
        ),
        dispute_context=envelope.get(
            "dispute_context"
        ),
        metadata=envelope.get("metadata"),
    )

    validate_verification_context(context)
    return context


def validate_verification_context(
    context: VerificationContext,
) -> None:
    if context is None:
        raise VerificationContextError(
            "VerificationContext cannot be None."
        )

    if context.scope.claim_schema_id <= 0:
        raise VerificationContextError(
            "VerificationScope.claim_schema_id must be positive."
        )

    if context.scope.workspace_id <= 0:
        raise VerificationContextError(
            "VerificationScope.workspace_id must be positive."
        )

    if (
        context.scope.period_start is not None
        and context.scope.period_end is not None
        and context.scope.period_start > context.scope.period_end
    ):
        raise VerificationContextError(
            "VerificationScope.period_start cannot be after period_end."
        )

    for key, collection in context.evidence.items():
        if collection is None:
            raise VerificationContextError(
                f"Evidence collection '{key}' cannot be None."
            )


def _normalize_registry_context(
    registry_context: Any,
) -> dict[str, Any]:
    if registry_context is None:
        raise VerificationContextError(
            "Evidence Registry context cannot be None."
        )

    if isinstance(registry_context, Mapping):
        envelope = dict(registry_context)
    else:
        envelope = {
            "evidence": getattr(
                registry_context,
                "evidence",
                {},
            ),
            "eligible_evidence_records": getattr(
                registry_context,
                "eligible_evidence_records",
                (),
            ),
            "evidence_profile": getattr(
                registry_context,
                "evidence_profile",
                None,
            ),
            "reconciliation_context": getattr(
                registry_context,
                "reconciliation_context",
                getattr(
                    registry_context,
                    "reconciliation",
                    {},
                ),
            ),
            "coverage_context": getattr(
                registry_context,
                "coverage_context",
                getattr(
                    registry_context,
                    "coverage",
                    {},
                ),
            ),
            "freshness_context": getattr(
                registry_context,
                "freshness_context",
                getattr(
                    registry_context,
                    "freshness",
                    {},
                ),
            ),
            "authority_context": getattr(
                registry_context,
                "authority_context",
                getattr(
                    registry_context,
                    "authority",
                    {},
                ),
            ),
            "independence_context": getattr(
                registry_context,
                "independence_context",
                getattr(
                    registry_context,
                    "independence",
                    {},
                ),
            ),
            "dependency_context": getattr(
                registry_context,
                "dependency_context",
                getattr(
                    registry_context,
                    "dependency",
                    {},
                ),
            ),
            "sufficiency_context": getattr(
                registry_context,
                "sufficiency_context",
                getattr(
                    registry_context,
                    "sufficiency",
                    {},
                ),
            ),
            "governance_context": getattr(
                registry_context,
                "governance_context",
                {},
            ),
            "integrity_context": getattr(
                registry_context,
                "integrity_context",
                {},
            ),
            "review_context": getattr(
                registry_context,
                "review_context",
                {},
            ),
            "dispute_context": getattr(
                registry_context,
                "dispute_context",
                {},
            ),
            "metadata": getattr(
                registry_context,
                "metadata",
                {},
            ),
        }

    evidence = envelope.get("evidence")
    if not isinstance(evidence, Mapping):
        raise VerificationContextError(
            "Registry context must provide an 'evidence' mapping."
        )

    normalized = {
        str(key): _as_collection(value)
        for key, value in evidence.items()
    }

    return {
        **envelope,
        "evidence": normalized,
    }


def _as_collection(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()

    if isinstance(value, tuple):
        return value

    if isinstance(value, list):
        return tuple(value)

    if isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes),
    ):
        return tuple(value)

    raise VerificationContextError(
        f"Evidence collection must be a sequence; got {type(value)!r}."
    )


def _coerce_profile(
    value: Any,
) -> EvidenceProfile:
    if value is None:
        return EvidenceProfile()

    if isinstance(value, EvidenceProfile):
        return value

    if not isinstance(value, Mapping):
        raise VerificationContextError(
            "evidence_profile must be a mapping or EvidenceProfile."
        )

    allowed = EvidenceProfile.__dataclass_fields__

    return EvidenceProfile(
        **{
            key: item
            for key, item in value.items()
            if key in allowed
        }
    )


# Lightweight profile refresh. Actual Registry truth stays upstream.
def refresh_profile_from_context(
    context: VerificationContext,
) -> EvidenceProfile:
    objects = context.all_evidence()

    if not objects:
        state = VerificationDataState.UNAVAILABLE
    else:
        state = VerificationDataState.AVAILABLE

    def count(*keys: str) -> int:
        return sum(
            len(context.evidence_collection(key))
            for key in keys
        )

    providers = _unique_strings(
        _field(obj, "provider_name")
        or _field(obj, "provider")
        or _field(obj, "source_system")
        for obj in objects
    )

    evidence_types = _unique_strings(
        _field(obj, "evidence_type")
        or _field(obj, "type")
        or obj.__class__.__name__
        for obj in objects
    )

    profile = EvidenceProfile(
        state=state,
        total_objects=len(objects),
        identity_objects=count("identity"),
        infrastructure_objects=count("infrastructure"),
        trading_objects=count("trading"),
        financial_objects=count("financial"),
        risk_objects=count("risk"),
        governance_objects=count("governance"),
        providers=providers,
        evidence_types=evidence_types,
        coverage_state=_state_value(
            context.coverage_context,
        ),
        freshness_state=_state_value(
            context.freshness_context,
        ),
        reconciliation_state=_state_value(
            context.reconciliation_context,
        ),
        registry_snapshot_id=_first_metadata(
            context.metadata,
            "registry_snapshot_id",
            "evidence_snapshot_id",
            "snapshot_id",
        ),
        limitations=tuple(
            context.evidence_profile.limitations
        ),
        metadata=dict(
            context.evidence_profile.metadata
        ),
    )

    context.evidence_profile = profile
    return profile


def _field(
    obj: Any,
    name: str,
    default: Any = None,
) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)

    return getattr(obj, name, default)


def _unique_strings(
    values: Sequence[Any],
) -> tuple[str, ...]:
    seen: set[str] = set()
    output: list[str] = []

    for value in values:
        if value is None:
            continue

        text = str(value).strip()

        if text and text not in seen:
            seen.add(text)
            output.append(text)

    return tuple(output)


def _state_value(
    context: Mapping[str, Any],
) -> str:
    if not context:
        return "unknown"

    return str(
        context.get(
            "state",
            context.get(
                "status",
                "unknown",
            ),
        )
    )


def _first_metadata(
    metadata: Mapping[str, Any],
    *keys: str,
) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if value is not None:
            return str(value)

    return None
