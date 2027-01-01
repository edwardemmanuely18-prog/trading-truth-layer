"""Versioned, fail-closed mapping from canonical UCS requirements to UEC requests.

This module intentionally ships with no production mapping entries. The canonical
UCS EvidenceRequirement model identifies semantic requirements and permitted
source families/metric keys, but it does not define the UEC transport family,
source-native record types, or mandatory field contract. Those fields must come
from an explicitly reviewed mapping entry; they are never inferred from the
indicative IEC pillar crosswalk or from a source's own declarations.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
from typing import Any, Iterable

from ..contracts.common import (
    CONTRACT_NAME,
    CONTRACT_VERSION,
    ContractValidationError,
    MetricPolicy,
    assert_no_secret_material,
    Pillar,
)
from ..contracts.request import EvidenceRequirement as IECRequirement
from ..contracts.request import EvidenceScope, TimeScope


DEFAULT_MAPPING_REGISTRY_VERSION = "TTL-IEC-UCS-REQUIREMENT-MAP-1.0"
INSTITUTIONAL_SOURCE_ADAPTER = "INSTITUTIONAL_SOURCE_ADAPTER"


class UCSRequirementMappingError(ContractValidationError):
    """A canonical UCS requirement cannot be mapped without loss or inference."""


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")


def _semantic(value: Any) -> str:
    return _token(value).lower()


def _tuple_tokens(value: Any, *, lower: bool = False) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        values = (value,)
    else:
        try:
            values = tuple(value)
        except TypeError:
            return ()
    cleaned = {str(getattr(item, "value", item) or "").strip() for item in values}
    cleaned.discard("")
    normalized = (item.lower() if lower else item.upper().replace("-", "_").replace(" ", "_") for item in cleaned)
    return tuple(sorted(set(normalized)))


def _tuple_fields(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        values = (value,)
    else:
        try:
            values = tuple(value)
        except TypeError:
            return ()
    cleaned = {str(getattr(item, "value", item) or "").strip() for item in values}
    cleaned.discard("")
    return tuple(sorted(cleaned))


def _profile_acquisition_requirements(profile: Any) -> tuple[Any, ...]:
    """Return the full canonical acquisition set without changing its ownership."""
    values = getattr(profile, "acquisition_requirements", None)
    if values is None:
        values = getattr(profile, "requirements", None)
    if values is None:
        raise UCSRequirementMappingError("canonical UCS profile has no requirement collection")
    try:
        requirements = tuple(values)
    except TypeError as exc:
        raise UCSRequirementMappingError("canonical UCS requirements must be iterable") from exc
    return tuple(
        requirement for requirement in requirements
        if _token(getattr(requirement, "origin", "")) == "ACQUISITION"
    )


def _profile_requirements(profile: Any) -> tuple[Any, ...]:
    """Select only UCS acquisition requirements explicitly eligible for the IEC adapter.

    This is a bounded institutional-support acquisition slice, not the complete
    canonical claim requirement profile. Desktop/Gateway/Financial requirements
    remain owned and resolved by their existing engine paths.
    """
    acquisition = _profile_acquisition_requirements(profile)
    if not acquisition:
        raise UCSRequirementMappingError("canonical UCS profile has no acquisition requirements to map")
    selected = tuple(
        requirement for requirement in acquisition
        if INSTITUTIONAL_SOURCE_ADAPTER in _tuple_tokens(
            getattr(requirement, "source_adapter_families", ())
        )
    )
    if not selected:
        raise UCSRequirementMappingError(
            "canonical UCS profile has no institutional-source acquisition requirements to map"
        )
    return selected


def _profile_version(profile: Any) -> str:
    version = str(getattr(profile, "methodology_version", "") or "").strip()
    if not version:
        raise UCSRequirementMappingError("canonical UCS evidence requirement profile has no methodology version")
    return version


def _requirement_signature(claim_type: Any, requirement: Any) -> tuple[Any, ...]:
    return (
        _token(claim_type),
        _semantic(getattr(requirement, "evidence_type", "")),
        _token(getattr(requirement, "level", "")),
        _token(getattr(requirement, "role", "")),
        _tuple_tokens(getattr(requirement, "source_engines", ())),
        _tuple_tokens(getattr(requirement, "source_adapter_families", ())),
        _tuple_tokens(getattr(requirement, "source_metric_keys", ()), lower=True),
        bool(getattr(requirement, "conditional_required", False)),
    )


@dataclass(frozen=True, slots=True)
class UCSRequirementMapping:
    """One reviewed mapping for one UCS acquisition-requirement signature.

    Every field that controls source routing or data shape is explicit. Mapping
    entries should be version-controlled and reviewed alongside the relevant UCS
    evidence contract. ``approval_reference`` identifies that review decision.
    """

    mapping_id: str
    registry_version: str
    ucs_methodology_version: str
    approval_status: str
    approval_reference: str | None
    claim_type: str
    semantic_evidence_type: str
    requirement_level: str
    requirement_role: str
    source_engines: tuple[str, ...]
    source_adapter_families: tuple[str, ...]
    source_metric_keys: tuple[str, ...]
    conditional_required: bool
    pillar_refs: tuple[Pillar, ...]
    claim_family: str
    evidence_family: str
    record_types: tuple[str, ...]
    required_fields: tuple[str, ...]
    optional_fields: tuple[str, ...]
    granularity: str | None
    minimum_coverage_ratio: float
    minimum_independent_sources: int
    source_metric_policy: MetricPolicy
    accepted_source_metric_keys: tuple[str, ...]
    maximum_age_seconds: int | None = None
    required_authority_bases: tuple[str, ...] = ()
    independence_expectation: str | None = None
    alternatives: tuple[str, ...] = ()
    applicability_rule_ref: str | None = None
    failure_policy: str = "REPORT_LIMITATION"
    source_acquisition_required: bool = True
    source_profile_id: str | None = None
    source_evidence_profile_version: int | None = None
    source_schema_version: str | None = None
    source_adapter_ref: str | None = None
    scope_policy_ref: str = "CANONICAL_CLAIM_SCOPE_V1"
    time_coverage_policy_ref: str = "CANONICAL_CLAIM_PERIOD_V1"
    uec_contract_name: str = CONTRACT_NAME
    uec_contract_version: str = CONTRACT_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "mapping_id", "registry_version", "ucs_methodology_version", "claim_type",
            "semantic_evidence_type", "requirement_level", "requirement_role",
            "claim_family", "evidence_family",
        ):
            if not str(getattr(self, name) or "").strip():
                raise UCSRequirementMappingError(f"mapping {name} is required")
        object.__setattr__(self, "claim_type", _token(self.claim_type))
        object.__setattr__(self, "semantic_evidence_type", _semantic(self.semantic_evidence_type))
        object.__setattr__(self, "requirement_level", _token(self.requirement_level))
        object.__setattr__(self, "requirement_role", _token(self.requirement_role))
        object.__setattr__(self, "claim_family", _token(self.claim_family))
        object.__setattr__(self, "evidence_family", _token(self.evidence_family))
        object.__setattr__(self, "approval_status", _token(self.approval_status))
        object.__setattr__(self, "conditional_required", bool(self.conditional_required))
        supported_claim_types = {item.value for item in Pillar if item != Pillar.TRUST_INTELLIGENCE}
        if self.claim_type not in supported_claim_types:
            raise UCSRequirementMappingError("claim_type is unsupported for direct IEC acquisition")
        normalized_pillars: list[Pillar] = []
        for pillar in self.pillar_refs:
            try:
                normalized_pillars.append(pillar if isinstance(pillar, Pillar) else Pillar(_token(pillar)))
            except ValueError as exc:
                raise UCSRequirementMappingError(f"unsupported pillar_ref: {_token(pillar) or 'EMPTY'}") from exc
        object.__setattr__(self, "pillar_refs", tuple(dict.fromkeys(normalized_pillars)))
        if not self.ucs_methodology_version.strip():
            raise UCSRequirementMappingError("ucs_methodology_version is required")
        if not self.approval_reference or not self.approval_reference.strip():
            raise UCSRequirementMappingError("approved mapping requires a non-empty approval_reference")
        if _token(self.approval_status) != "APPROVED":
            raise UCSRequirementMappingError("only APPROVED requirement mappings may be registered for resolution")
        if not self.pillar_refs:
            raise UCSRequirementMappingError("mapping pillar_refs must be explicit and non-empty")
        if not self.source_acquisition_required:
            raise UCSRequirementMappingError("UCS acquisition mapping cannot represent a derived/non-acquisition requirement")
        selectors = (
            self.source_profile_id,
            self.source_evidence_profile_version,
            self.source_schema_version,
            self.source_adapter_ref,
        )
        if any(value is not None for value in selectors):
            if (
                any(value is None or not str(value).strip() for value in (
                    self.source_profile_id,
                    self.source_schema_version,
                    self.source_adapter_ref,
                ))
                or isinstance(self.source_evidence_profile_version, bool)
                or not isinstance(self.source_evidence_profile_version, int)
                or self.source_evidence_profile_version < 1
            ):
                raise UCSRequirementMappingError(
                    "source-qualified proof mappings require profile ID, positive profile version, schema version and adapter reference"
                )
        if not str(self.scope_policy_ref or "").strip() or not str(self.time_coverage_policy_ref or "").strip():
            raise UCSRequirementMappingError("scope and time-coverage policy references are required")
        if not 0.0 <= float(self.minimum_coverage_ratio) <= 1.0:
            raise UCSRequirementMappingError("minimum_coverage_ratio must be in [0, 1]")
        if int(self.minimum_independent_sources) < 1:
            raise UCSRequirementMappingError("minimum_independent_sources must be >= 1")
        if self.maximum_age_seconds is not None and int(self.maximum_age_seconds) < 0:
            raise UCSRequirementMappingError("maximum_age_seconds cannot be negative")
        policy = self.source_metric_policy
        if not isinstance(policy, MetricPolicy):
            try:
                policy = MetricPolicy(_token(policy))
            except ValueError as exc:
                raise UCSRequirementMappingError("unsupported source_metric_policy") from exc
            object.__setattr__(self, "source_metric_policy", policy)
        accepted = _tuple_tokens(self.accepted_source_metric_keys, lower=True)
        canonical_metrics = _tuple_tokens(self.source_metric_keys, lower=True)
        object.__setattr__(self, "source_metric_keys", canonical_metrics)
        object.__setattr__(self, "accepted_source_metric_keys", accepted)
        if not set(accepted).issubset(set(canonical_metrics)):
            raise UCSRequirementMappingError("accepted source_metric_keys must be a subset of canonical source_metric_keys")
        if Pillar.TRUST_INTELLIGENCE in self.pillar_refs:
            raise UCSRequirementMappingError("IEC mappings cannot acquire raw evidence for TRUST_INTELLIGENCE")
        if _semantic(self.semantic_evidence_type) == "source_metric" and policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE:
            raise UCSRequirementMappingError("source_metric semantic requires SOURCE_METRIC_ACCEPTABLE policy")
        if policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE and _semantic(self.semantic_evidence_type) != "source_metric":
            raise UCSRequirementMappingError("SOURCE_METRIC_ACCEPTABLE requires canonical source_metric semantic")
        object.__setattr__(self, "source_engines", _tuple_tokens(self.source_engines))
        adapter_families = _tuple_tokens(self.source_adapter_families)
        object.__setattr__(self, "source_adapter_families", adapter_families)
        if INSTITUTIONAL_SOURCE_ADAPTER not in adapter_families:
            raise UCSRequirementMappingError(
                "mapping must explicitly target the INSTITUTIONAL_SOURCE_ADAPTER family"
            )
        object.__setattr__(self, "record_types", _tuple_tokens(self.record_types))
        object.__setattr__(self, "required_fields", _tuple_fields(self.required_fields))
        object.__setattr__(self, "optional_fields", _tuple_fields(self.optional_fields))
        object.__setattr__(self, "required_authority_bases", _tuple_tokens(self.required_authority_bases))
        object.__setattr__(self, "alternatives", tuple(str(v).strip() for v in self.alternatives if str(v).strip()))
        if policy == MetricPolicy.RAW_EVIDENCE_REQUIRED:
            if not self.record_types or not self.required_fields:
                raise UCSRequirementMappingError(
                    "raw-evidence mappings must explicitly declare record_types and required_fields"
                )
            if accepted:
                raise UCSRequirementMappingError(
                    "RAW_EVIDENCE_REQUIRED mapping cannot declare accepted_source_metric_keys"
                )
        elif policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE:
            if not accepted:
                raise UCSRequirementMappingError(
                    "SOURCE_METRIC_ACCEPTABLE mapping requires explicit accepted_source_metric_keys"
                )
            if self.record_types or self.required_fields:
                raise UCSRequirementMappingError(
                    "SOURCE_METRIC_ACCEPTABLE mapping must not pretend source metrics are raw record types"
                )
        elif policy == MetricPolicy.RAW_AND_SOURCE_METRIC:
            if not self.record_types or not self.required_fields or not accepted:
                raise UCSRequirementMappingError(
                    "RAW_AND_SOURCE_METRIC mapping must explicitly define record types, required fields, and accepted metric keys"
                )
        if set(self.required_fields) & set(self.optional_fields):
            raise UCSRequirementMappingError("required_fields and optional_fields must be disjoint")
        try:
            assert_no_secret_material(self.metadata, field_name="UCS requirement mapping metadata")
        except Exception as exc:
            raise UCSRequirementMappingError(str(exc)) from exc
        if self.uec_contract_name != CONTRACT_NAME or self.uec_contract_version != CONTRACT_VERSION:
            raise UCSRequirementMappingError("mapping UEC contract name/version differs from the installed contract")

    @property
    def signature(self) -> tuple[Any, ...]:
        return (
            _token(self.claim_type),
            _semantic(self.semantic_evidence_type),
            _token(self.requirement_level),
            _token(self.requirement_role),
            _tuple_tokens(self.source_engines),
            _tuple_tokens(self.source_adapter_families),
            _tuple_tokens(self.source_metric_keys, lower=True),
            bool(self.conditional_required),
        )

    @property
    def semantic_requirement_signature(self) -> tuple[Any, ...]:
        """Identity of the mandatory fact, excluding source-specific routing choices."""
        return (
            _token(self.claim_type),
            _semantic(self.semantic_evidence_type),
            _token(self.requirement_level),
            _token(self.requirement_role),
            _token(self.claim_family),
            tuple(sorted(_token(pillar) for pillar in self.pillar_refs)),
            bool(self.conditional_required),
        )

    @property
    def proof_alternative_group_id(self) -> str:
        digest = hashlib.sha256(
            repr(self.semantic_requirement_signature).encode("utf-8")
        ).hexdigest()[:24]
        return f"ucs-proof:{self.claim_type.lower()}:{digest}"

    @property
    def proof_alternative_id(self) -> str:
        return self.mapping_id

    @property
    def has_source_qualification(self) -> bool:
        return all((
            self.source_profile_id,
            self.source_evidence_profile_version,
            self.source_schema_version,
            self.source_adapter_ref,
        ))

    @property
    def source_qualification(self) -> tuple[str | None, int | None, str | None, str | None]:
        return (
            self.source_profile_id,
            self.source_evidence_profile_version,
            self.source_schema_version,
            self.source_adapter_ref,
        )

    @property
    def fingerprint(self) -> str:
        payload = (
            self.mapping_id, self.registry_version, self.ucs_methodology_version,
            self.approval_status, self.approval_reference, self.signature,
            self.source_qualification, self.record_types, self.required_fields,
            self.optional_fields, self.source_metric_policy.value,
            self.accepted_source_metric_keys, self.minimum_coverage_ratio,
            self.minimum_independent_sources, self.maximum_age_seconds,
            self.scope_policy_ref, self.time_coverage_policy_ref,
            self.required_authority_bases, self.independence_expectation,
            self.applicability_rule_ref, self.failure_policy, self.metadata,
        )
        return "sha256:" + hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()

    def to_proof_alternative(self):
        if not self.has_source_qualification:
            raise UCSRequirementMappingError(
                "unqualified legacy mappings cannot be projected as source-qualified proof alternatives"
            )
        from app.services.claim_operations_v2.proof_alternative_registry import (
            PROOF_KIND_RAW_AND_SOURCE_METRIC,
            PROOF_KIND_RAW_RECORD,
            PROOF_KIND_SOURCE_METRIC,
            ProofAlternative,
        )
        proof_kind = {
            MetricPolicy.RAW_EVIDENCE_REQUIRED: PROOF_KIND_RAW_RECORD,
            MetricPolicy.SOURCE_METRIC_ACCEPTABLE: PROOF_KIND_SOURCE_METRIC,
            MetricPolicy.RAW_AND_SOURCE_METRIC: PROOF_KIND_RAW_AND_SOURCE_METRIC,
        }[self.source_metric_policy]
        return ProofAlternative(
            alternative_id=self.proof_alternative_id,
            group_id=self.proof_alternative_group_id,
            registry_version="TTL-PROOF-ALTERNATIVES-V1",
            claim_type=self.claim_type,
            target_requirement=self.semantic_evidence_type,
            proof_kind=proof_kind,
            approval_status=self.approval_status,
            approval_reference=self.approval_reference or "",
            source_adapter_family=INSTITUTIONAL_SOURCE_ADAPTER,
            source_profile_id=self.source_profile_id,
            source_evidence_profile_version=self.source_evidence_profile_version,
            source_schema_version=self.source_schema_version,
            source_adapter_ref=self.source_adapter_ref,
            native_record_types=self.record_types,
            required_fields=self.required_fields,
            accepted_metric_keys=self.accepted_source_metric_keys,
            minimum_coverage_ratio=self.minimum_coverage_ratio,
            minimum_independent_sources=self.minimum_independent_sources,
            scope_policy_ref=self.scope_policy_ref,
            time_coverage_policy_ref=self.time_coverage_policy_ref,
            freshness_policy_ref=(
                f"MAX_AGE_SECONDS:{self.maximum_age_seconds}"
                if self.maximum_age_seconds is not None else None
            ),
            authority_policy_ref=",".join(self.required_authority_bases) if self.required_authority_bases else None,
            independence_policy_ref=self.independence_expectation,
            metadata={
                **self.metadata,
                "mapping_id": self.mapping_id,
                "mapping_registry_version": self.registry_version,
                "ucs_methodology_version": self.ucs_methodology_version,
                "mapping_fingerprint": self.fingerprint,
                "claim_family": self.claim_family,
                "pillar_refs": tuple(_token(pillar) for pillar in self.pillar_refs),
                "conditional_required": bool(self.conditional_required),
                "requirement_level": _token(self.requirement_level),
                "requirement_role": _token(self.requirement_role),
                "applicability_rule_ref": self.applicability_rule_ref,
                "failure_policy": self.failure_policy,
            },
        )

    def to_iec_requirement(self) -> IECRequirement:
        return IECRequirement(
            requirement_id=f"ucs-map:{self.mapping_id}:{self.registry_version}",
            pillar_refs=tuple(self.pillar_refs),
            claim_family=self.claim_family,
            evidence_family=self.evidence_family,
            record_types=self.record_types,
            required_fields=self.required_fields,
            optional_fields=self.optional_fields,
            granularity=self.granularity,
            evidence_role=_token(self.requirement_role),
            scope=EvidenceScope(),
            time_scope=TimeScope(),
            minimum_coverage_ratio=float(self.minimum_coverage_ratio),
            minimum_independent_sources=int(self.minimum_independent_sources),
            source_metric_policy=self.source_metric_policy,
            accepted_source_metric_keys=self.accepted_source_metric_keys,
            maximum_age_seconds=self.maximum_age_seconds,
            required_authority_bases=self.required_authority_bases,
            independence_expectation=self.independence_expectation,
            alternatives=self.alternatives,
            applicability_rule_ref=self.applicability_rule_ref,
            failure_policy=self.failure_policy,
            source_acquisition_required=True,
            proof_alternative_group_id=(self.proof_alternative_group_id if self.has_source_qualification else None),
            proof_alternative_id=(self.proof_alternative_id if self.has_source_qualification else None),
            source_profile_id=self.source_profile_id,
            source_evidence_profile_version=self.source_evidence_profile_version,
            source_schema_version=self.source_schema_version,
            source_adapter_ref=self.source_adapter_ref,
            metadata={
                **self.metadata,
                "ucs_mapping_id": self.mapping_id,
                "ucs_mapping_registry_version": self.registry_version,
                "ucs_methodology_version": self.ucs_methodology_version,
                "ucs_mapping_approval_reference": self.approval_reference,
                "ucs_mapping_approval_status": self.approval_status,
                "ucs_mapping_fingerprint": self.fingerprint,
                "proof_alternative_kind": {
                    MetricPolicy.RAW_EVIDENCE_REQUIRED: "RAW_RECORD",
                    MetricPolicy.SOURCE_METRIC_ACCEPTABLE: "SOURCE_METRIC",
                    MetricPolicy.RAW_AND_SOURCE_METRIC: "RAW_AND_SOURCE_METRIC",
                }[self.source_metric_policy],
                "proof_alternative_fingerprint": self.fingerprint,
                "proof_alternative_contract": (
                    self.to_proof_alternative().to_payload()
                    if self.has_source_qualification else None
                ),
                "proof_scope_policy_ref": self.scope_policy_ref,
                "proof_time_coverage_policy_ref": self.time_coverage_policy_ref,
                "source_profile_id": self.source_profile_id,
                "source_evidence_profile_version": self.source_evidence_profile_version,
                "source_schema_version": self.source_schema_version,
                "source_adapter_ref": self.source_adapter_ref,
                "canonical_semantic_evidence_type": self.semantic_evidence_type,
                "canonical_requirement_level": self.requirement_level,
                "canonical_source_engines": list(self.source_engines),
                "canonical_source_adapter_families": list(self.source_adapter_families),
                "ucs_mapping_scope": "INSTITUTIONAL_SOURCE_SUPPORT_ONLY",
            },
        )


@dataclass(frozen=True, slots=True)
class RequirementMappingCoverage:
    """Coverage of the IEC-eligible slice, not overall claim sufficiency."""
    ready: bool
    requirement_count: int
    resolved_count: int
    unresolved: tuple[str, ...]
    registry_version: str
    ucs_methodology_version: str
    mapping_scope: str = "INSTITUTIONAL_SOURCE_SUPPORT_ONLY"
    canonical_acquisition_requirement_count: int = 0
    excluded_non_institutional_acquisition_requirement_count: int = 0
    proof_alternative_count: int = 0


class UCSRequirementMappingRegistry:
    """Resolve only exact, approved mappings pinned to a UCS profile version."""

    def __init__(
        self,
        *,
        registry_version: str = DEFAULT_MAPPING_REGISTRY_VERSION,
        mappings: Iterable[UCSRequirementMapping] = (),
    ) -> None:
        self.registry_version = str(registry_version or "").strip()
        if not self.registry_version:
            raise UCSRequirementMappingError("registry_version is required")
        entries = tuple(mappings)
        seen_ids: set[str] = set()
        qualifications_by_signature: dict[tuple[Any, ...], set[tuple[Any, ...]]] = {}
        grouped: dict[tuple[Any, ...], list[UCSRequirementMapping]] = {}
        for entry in entries:
            if entry.registry_version != self.registry_version:
                raise UCSRequirementMappingError(
                    f"mapping {entry.mapping_id} registry version differs from the active registry"
                )
            if entry.mapping_id in seen_ids:
                raise UCSRequirementMappingError("duplicate mapping_id in active requirement registry")
            seen_ids.add(entry.mapping_id)
            qualification = (
                entry.source_qualification,
                entry.source_metric_policy.value,
                entry.record_types,
                entry.required_fields,
                entry.optional_fields,
                entry.accepted_source_metric_keys,
                entry.granularity,
                float(entry.minimum_coverage_ratio),
                int(entry.minimum_independent_sources),
                entry.maximum_age_seconds,
                entry.scope_policy_ref,
                entry.time_coverage_policy_ref,
                entry.required_authority_bases,
                entry.independence_expectation,
                entry.applicability_rule_ref,
                entry.failure_policy,
            )
            known = qualifications_by_signature.setdefault(entry.signature, set())
            existing = grouped.setdefault(entry.signature, [])
            if not entry.has_source_qualification and existing:
                if all(not item.has_source_qualification for item in existing):
                    raise UCSRequirementMappingError(
                        "duplicate active mapping signature; resolve the conflict before deployment"
                    )
                raise UCSRequirementMappingError(
                    "source-qualified alternatives cannot be mixed with an unqualified legacy mapping"
                )
            if entry.has_source_qualification and any(not item.has_source_qualification for item in existing):
                raise UCSRequirementMappingError(
                    "source-qualified alternatives cannot be mixed with an unqualified legacy mapping"
                )
            if qualification in known:
                raise UCSRequirementMappingError(
                    "duplicate active mapping signature: identical source qualification and proof contract"
                )
            known.add(qualification)
            existing.append(entry)
        self._mappings_by_signature = {
            signature: tuple(sorted(values, key=lambda item: item.mapping_id))
            for signature, values in grouped.items()
        }
        # Compatibility view for legacy callers. New resolution paths retain all alternatives.
        self._mappings = {
            signature: values[0]
            for signature, values in self._mappings_by_signature.items()
        }
        self._mappings_by_id = {entry.mapping_id: entry for entry in entries}
        from app.services.claim_operations_v2.proof_alternative_registry import (
            DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
            ProofAlternativeRegistry,
        )
        qualified_entries = tuple(entry for entry in entries if entry.has_source_qualification)
        self._proof_alternative_registry = ProofAlternativeRegistry(
            registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
            alternatives=tuple(entry.to_proof_alternative() for entry in qualified_entries),
        )

    @property
    def proof_alternative_registry(self):
        """The provider-neutral registry of source-qualified proof alternatives."""
        return self._proof_alternative_registry


    def _proof_registry_payloads_for_profile(
        self,
        *,
        claim_type: str,
        requirement_profile: Any,
    ) -> tuple[dict[str, Any], ...]:
        """Return every qualified approved proof alternative for this canonical profile.

        The registry is persisted with each source observation so background
        materialization can account for mandatory groups whose selected source
        returned no record. This is proof metadata only; it does not schedule
        additional routes or broaden the selected acquisition subset.
        """
        version = _profile_version(requirement_profile)
        signatures = {
            _requirement_signature(claim_type, requirement)
            for requirement in _profile_requirements(requirement_profile)
        }
        payloads = []
        for signature in sorted(signatures, key=repr):
            for entry in self._mappings_by_signature.get(signature, ()):
                if (
                    entry.ucs_methodology_version != version
                    or not entry.has_source_qualification
                    or not self._metric_policy_compatible(
                        next(
                            requirement for requirement in _profile_requirements(requirement_profile)
                            if _requirement_signature(claim_type, requirement) == signature
                        ),
                        entry,
                    )
                ):
                    continue
                payloads.append(entry.to_proof_alternative().to_payload())
        payloads.sort(key=lambda item: str(item.get("alternative_id") or ""))
        if len(payloads) > 500:
            raise UCSRequirementMappingError(
                "approved proof registry for one claim profile exceeds the 500-alternative persistence limit"
            )
        ids = [str(item.get("alternative_id") or "") for item in payloads]
        if len(ids) != len(set(ids)):
            raise UCSRequirementMappingError(
                "approved proof registry contains duplicate alternative identifiers"
            )
        return tuple(payloads)

    @staticmethod
    def _attach_proof_registry_payloads(
        requirements: tuple[IECRequirement, ...],
        payloads: tuple[dict[str, Any], ...],
    ) -> tuple[IECRequirement, ...]:
        if not payloads:
            return requirements
        return tuple(
            replace(
                requirement,
                metadata={
                    **dict(requirement.metadata or {}),
                    "proof_alternative_registry_contracts": payloads,
                },
            )
            for requirement in requirements
        )

    def coverage(
        self,
        *,
        canonical_claim: Any,
        requirement_profile: Any,
    ) -> RequirementMappingCoverage:
        claim_spec = getattr(canonical_claim, "specification", None)
        if claim_spec is None:
            raise UCSRequirementMappingError("canonical persisted UCS claim specification is required")
        claim_type = _token(getattr(claim_spec, "claim_type", None))
        profile_type = _token(getattr(requirement_profile, "claim_type", None))
        if not claim_type or profile_type != claim_type:
            raise UCSRequirementMappingError("claim type and evidence requirement profile type must match exactly")
        if claim_type == "TRUST_INTELLIGENCE":
            raise UCSRequirementMappingError(
                "IEC must not acquire raw evidence directly for TRUST_INTELLIGENCE; resolve canonical lower-pillar state instead"
            )
        version = _profile_version(requirement_profile)
        canonical_acquisition = _profile_acquisition_requirements(requirement_profile)
        requirements = _profile_requirements(requirement_profile)
        unresolved: list[str] = []
        resolved = 0
        proof_alternative_count = 0
        for requirement in requirements:
            signature = _requirement_signature(claim_type, requirement)
            label = (
                f"{claim_type}:{_semantic(getattr(requirement, 'evidence_type', ''))}:"
                f"{_token(getattr(requirement, 'level', ''))}:"
                f"{_tuple_tokens(getattr(requirement, 'source_metric_keys', ()), lower=True)}"
            )
            entries = self._mappings_by_signature.get(signature, ())
            if not entries:
                unresolved.append(f"{label}=MISSING_APPROVED_MAPPING")
                continue
            canonical_metrics = _tuple_tokens(getattr(requirement, "source_metric_keys", ()), lower=True)
            valid_entries = tuple(
                entry for entry in entries
                if entry.ucs_methodology_version == version
                and entry.source_metric_keys == canonical_metrics
                and self._metric_policy_compatible(requirement, entry)
            )
            if not valid_entries:
                if any(entry.ucs_methodology_version != version for entry in entries):
                    unresolved.append(f"{label}=UCS_METHODOLOGY_VERSION_MISMATCH")
                elif any(entry.source_metric_keys != canonical_metrics for entry in entries):
                    unresolved.append(f"{label}=CANONICAL_METRIC_KEY_SET_MISMATCH")
                else:
                    unresolved.append(f"{label}=METRIC_POLICY_NOT_SUPPORTED_BY_CANONICAL_REQUIREMENT")
                continue
            resolved += 1
            proof_alternative_count += sum(1 for entry in valid_entries if entry.has_source_qualification)
        return RequirementMappingCoverage(
            ready=(resolved == len(requirements) and not unresolved),
            requirement_count=len(requirements),
            resolved_count=resolved,
            unresolved=tuple(unresolved),
            registry_version=self.registry_version,
            ucs_methodology_version=version,
            mapping_scope="INSTITUTIONAL_SOURCE_SUPPORT_ONLY",
            canonical_acquisition_requirement_count=len(canonical_acquisition),
            excluded_non_institutional_acquisition_requirement_count=(
                len(canonical_acquisition) - len(requirements)
            ),
            proof_alternative_count=proof_alternative_count,
        )

    @staticmethod
    def _metric_policy_compatible(requirement: Any, entry: UCSRequirementMapping) -> bool:
        semantic = _semantic(getattr(requirement, "evidence_type", ""))
        canonical_keys = _tuple_tokens(getattr(requirement, "source_metric_keys", ()), lower=True)
        if entry.source_metric_policy == MetricPolicy.SOURCE_METRIC_ACCEPTABLE:
            return semantic == "source_metric" and bool(canonical_keys) and set(entry.accepted_source_metric_keys) == set(canonical_keys)
        if entry.source_metric_policy == MetricPolicy.RAW_AND_SOURCE_METRIC:
            return bool(canonical_keys) and set(entry.accepted_source_metric_keys) == set(canonical_keys)
        return not entry.accepted_source_metric_keys

    def resolve(
        self,
        *,
        canonical_claim: Any,
        requirement_profile: Any,
    ) -> tuple[IECRequirement, ...]:
        coverage = self.coverage(
            canonical_claim=canonical_claim,
            requirement_profile=requirement_profile,
        )
        if not coverage.ready:
            sample = "; ".join(coverage.unresolved[:12])
            suffix = "" if len(coverage.unresolved) <= 12 else f"; ... {len(coverage.unresolved) - 12} more unresolved"
            raise UCSRequirementMappingError(
                f"UCS-to-UEC institutional-support mapping coverage is incomplete "
                f"({coverage.resolved_count}/{coverage.requirement_count}); "
                f"scope={coverage.mapping_scope}; registry={coverage.registry_version}; "
                f"profile={coverage.ucs_methodology_version}; "
                f"unresolved={sample}{suffix}"
            )
        claim_type = _token(getattr(getattr(canonical_claim, "specification", None), "claim_type", None))
        requirements = _profile_requirements(requirement_profile)
        output = tuple(
            entry.to_iec_requirement()
            for requirement in requirements
            for entry in self._mappings_by_signature[_requirement_signature(claim_type, requirement)]
            if entry.ucs_methodology_version == _profile_version(requirement_profile)
            and entry.source_metric_keys == _tuple_tokens(getattr(requirement, "source_metric_keys", ()), lower=True)
            and self._metric_policy_compatible(requirement, entry)
        )
        ids = [item.requirement_id for item in output]
        if len(ids) != len(set(ids)):
            raise UCSRequirementMappingError("resolved UEC requirement IDs must be unique")
        if any(not item.source_acquisition_required for item in output):
            raise UCSRequirementMappingError("derived UCS requirements cannot enter the IEC acquisition request")
        proof_payloads = self._proof_registry_payloads_for_profile(
            claim_type=claim_type,
            requirement_profile=requirement_profile,
        )
        return self._attach_proof_registry_payloads(output, proof_payloads)

    def resolve_selected(
        self,
        *,
        canonical_claim: Any,
        requirement_profile: Any,
        mapping_ids: Iterable[str],
    ) -> tuple[IECRequirement, ...]:
        """Resolve an explicit server-selected subset of approved mappings.

        This is intended for staged, bounded rollout where one institutional
        supporting requirement is enabled before the entire institutional-support
        slice has approved mappings. The caller must choose ``mapping_ids`` in
        trusted server-side configuration; request payloads must never choose them.

        Unlike :meth:`resolve`, this method does not claim complete coverage of
        every institution-eligible requirement in the UCS profile. Every selected
        mapping must still match exactly one persisted-profile requirement and its
        methodology version.
        """
        claim_spec = getattr(canonical_claim, "specification", None)
        if claim_spec is None:
            raise UCSRequirementMappingError("canonical persisted UCS claim specification is required")
        claim_type = _token(getattr(claim_spec, "claim_type", None))
        profile_type = _token(getattr(requirement_profile, "claim_type", None))
        if not claim_type or profile_type != claim_type:
            raise UCSRequirementMappingError("claim type and evidence requirement profile type must match exactly")
        if claim_type == "TRUST_INTELLIGENCE":
            raise UCSRequirementMappingError(
                "IEC must not acquire raw evidence for TRUST_INTELLIGENCE; resolve canonical lower-pillar state instead"
            )
        methodology_version = _profile_version(requirement_profile)
        if not _profile_acquisition_requirements(requirement_profile):
            raise UCSRequirementMappingError("canonical UCS profile has no acquisition requirements to map")

        if isinstance(mapping_ids, str):
            requested_ids = (mapping_ids.strip(),)
        else:
            try:
                requested_ids = tuple(str(value or "").strip() for value in mapping_ids)
            except TypeError as exc:
                raise UCSRequirementMappingError("mapping_ids must be a non-empty collection") from exc
        if not requested_ids or any(not value for value in requested_ids):
            raise UCSRequirementMappingError("at least one non-empty selected mapping_id is required")
        if len(requested_ids) != len(set(requested_ids)):
            raise UCSRequirementMappingError("selected mapping_ids must be unique")

        selected_entries: list[UCSRequirementMapping] = []
        for mapping_id in requested_ids:
            entry = self._mappings_by_id.get(mapping_id)
            if entry is None:
                raise UCSRequirementMappingError(
                    f"selected mapping is not present in the active approved registry: {mapping_id}"
                )
            if entry.claim_type != claim_type:
                raise UCSRequirementMappingError(
                    f"selected mapping {mapping_id} does not match canonical claim type {claim_type}"
                )
            if entry.ucs_methodology_version != methodology_version:
                raise UCSRequirementMappingError(
                    f"selected mapping {mapping_id} does not match the canonical UCS methodology version"
                )
            selected_entries.append(entry)

        acquisition_requirements = _profile_acquisition_requirements(requirement_profile)
        requirement_by_signature: dict[tuple[Any, ...], list[Any]] = {}
        for requirement in acquisition_requirements:
            requirement_by_signature.setdefault(
                _requirement_signature(claim_type, requirement), []
            ).append(requirement)

        resolved_by_signature: dict[tuple[Any, ...], list[IECRequirement]] = {}
        for entry in selected_entries:
            matches = requirement_by_signature.get(entry.signature, [])
            if len(matches) != 1:
                reason = "not present" if not matches else "not unique in the canonical profile"
                raise UCSRequirementMappingError(
                    f"selected mapping {entry.mapping_id} requirement signature is {reason}"
                )
            canonical_requirement = matches[0]
            canonical_metrics = _tuple_tokens(
                getattr(canonical_requirement, "source_metric_keys", ()), lower=True
            )
            if entry.source_metric_keys != canonical_metrics:
                raise UCSRequirementMappingError(
                    f"selected mapping {entry.mapping_id} canonical source metric key set differs"
                )
            if not self._metric_policy_compatible(canonical_requirement, entry):
                raise UCSRequirementMappingError(
                    f"selected mapping {entry.mapping_id} metric policy is incompatible with the canonical requirement"
                )
            resolved = entry.to_iec_requirement()
            resolved_by_signature.setdefault(entry.signature, []).append(replace(
                resolved,
                metadata={
                    **resolved.metadata,
                    "ucs_mapping_resolution_mode": "EXPLICIT_SELECTED_MAPPINGS_ONLY",
                    "ucs_mapping_subset_complete_for_claim_profile": False,
                    "ucs_mapping_subset_does_not_establish_claim_sufficiency": True,
                },
            ))

        # Preserve the canonical profile's order rather than the caller's order.
        output = tuple(
            alternative
            for requirement in acquisition_requirements
            for alternative in resolved_by_signature.get(
                _requirement_signature(claim_type, requirement), ()
            )
        )
        # Persist every approved proof alternative for this profile, including
        # alternatives not selected as transport routes in this bounded call.
        # Verify uses this list to keep unobserved mandatory groups visible.
        proof_payloads = self._proof_registry_payloads_for_profile(
            claim_type=claim_type,
            requirement_profile=requirement_profile,
        )
        return self._attach_proof_registry_payloads(output, proof_payloads)

    def __call__(self, *, canonical_claim: Any, requirement_profile: Any) -> tuple[IECRequirement, ...]:
        return self.resolve(canonical_claim=canonical_claim, requirement_profile=requirement_profile)


__all__ = [
    "DEFAULT_MAPPING_REGISTRY_VERSION",
    "INSTITUTIONAL_SOURCE_ADAPTER",
    "RequirementMappingCoverage",
    "UCSRequirementMapping",
    "UCSRequirementMappingError",
    "UCSRequirementMappingRegistry",
]
