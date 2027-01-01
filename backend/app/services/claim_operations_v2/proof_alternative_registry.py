"""Provider-neutral, versioned registry for alternative proofs of one semantic claim requirement.

A semantic claim requirement is mandatory once. Its approved proof alternatives are
combined with OR. Each alternative retains its own AND-composed evidence obligations,
source qualification, provenance and quality controls. This registry describes proof;
it does not issue claim lifecycle or verification decisions.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
import hashlib
import json
from typing import Any, Iterable, Mapping


DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION = "TTL-PROOF-ALTERNATIVES-V1"
PROOF_KIND_RAW_RECORD = "RAW_RECORD"
PROOF_KIND_SOURCE_METRIC = "SOURCE_METRIC"
PROOF_KIND_RAW_AND_SOURCE_METRIC = "RAW_AND_SOURCE_METRIC"
_ALLOWED_PROOF_KINDS = frozenset({
    PROOF_KIND_RAW_RECORD,
    PROOF_KIND_SOURCE_METRIC,
    PROOF_KIND_RAW_AND_SOURCE_METRIC,
})


class ProofAlternativeRegistryError(ValueError):
    """Invalid, ambiguous or unapproved proof-alternative contract."""


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")


def _tokens(values: Iterable[Any], *, lower: bool = False) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    cleaned = {
        str(getattr(value, "value", value) or "").strip()
        for value in (values or ())
    }
    cleaned.discard("")
    normalized = (item.lower() if lower else _token(item) for item in cleaned)
    return tuple(sorted(set(normalized)))


def _field_tokens(values: Iterable[Any]) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    cleaned = {
        str(getattr(value, "value", value) or "").strip()
        for value in (values or ())
    }
    cleaned.discard("")
    return tuple(sorted(cleaned))


_SECRET_KEY_NAMES = frozenset({
    "password", "passwd", "secret", "client_secret", "access_token",
    "refresh_token", "api_key", "private_key", "authorization",
    "credential", "credentials", "token",
})


def _assert_no_secret_material(value: Any, *, field_name: str) -> None:
    """Reject credential-bearing metadata without depending on an acquisition engine."""
    def visit(item: Any, path: str) -> None:
        if isinstance(item, Mapping):
            for key, nested in item.items():
                normalized = str(key).strip().lower().replace("-", "_")
                if (
                    normalized in _SECRET_KEY_NAMES
                    or normalized.endswith(("_password", "_token", "_secret", "_api_key"))
                ):
                    raise ProofAlternativeRegistryError(
                        f"{field_name} must not contain credential material at {path}.{key}; use a secret reference"
                    )
                visit(nested, f"{path}.{key}")
        elif isinstance(item, (list, tuple)):
            for index, nested in enumerate(item):
                visit(nested, f"{path}[{index}]")
    visit(value, field_name)


@dataclass(frozen=True, slots=True)
class ProofAlternative:
    """One approved, source-qualified way to establish a canonical semantic fact."""

    alternative_id: str
    group_id: str
    registry_version: str
    claim_type: str
    target_requirement: str
    proof_kind: str
    approval_status: str
    approval_reference: str
    source_adapter_family: str
    source_profile_id: str | None = None
    source_evidence_profile_version: int | None = None
    source_schema_version: str | None = None
    source_adapter_ref: str | None = None
    native_record_types: tuple[str, ...] = ()
    required_fields: tuple[str, ...] = ()
    accepted_metric_keys: tuple[str, ...] = ()
    minimum_coverage_ratio: float = 1.0
    minimum_independent_sources: int = 1
    scope_policy_ref: str | None = None
    time_coverage_policy_ref: str | None = None
    freshness_policy_ref: str | None = None
    authority_policy_ref: str | None = None
    independence_policy_ref: str | None = None
    integrity_policy_ref: str | None = None
    metadata: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        for name in (
            "alternative_id", "group_id", "registry_version", "claim_type",
            "target_requirement", "approval_reference", "source_adapter_family",
        ):
            if not str(getattr(self, name) or "").strip():
                raise ProofAlternativeRegistryError(f"{name} is required")
        object.__setattr__(self, "claim_type", _token(self.claim_type))
        object.__setattr__(self, "target_requirement", _token(self.target_requirement))
        object.__setattr__(self, "source_adapter_family", _token(self.source_adapter_family))
        object.__setattr__(self, "proof_kind", _token(self.proof_kind))
        object.__setattr__(self, "approval_status", _token(self.approval_status))
        if self.approval_status != "APPROVED":
            raise ProofAlternativeRegistryError("only APPROVED proof alternatives may enter an active registry")
        if self.proof_kind not in _ALLOWED_PROOF_KINDS:
            raise ProofAlternativeRegistryError(f"unsupported proof_kind: {self.proof_kind}")
        if self.minimum_independent_sources < 1:
            raise ProofAlternativeRegistryError("minimum_independent_sources must be >= 1")
        if not 0.0 <= float(self.minimum_coverage_ratio) <= 1.0:
            raise ProofAlternativeRegistryError("minimum_coverage_ratio must be in [0, 1]")
        for name in ("source_profile_id", "source_schema_version", "source_adapter_ref"):
            value = getattr(self, name)
            if value is None or not str(value).strip():
                raise ProofAlternativeRegistryError(
                    f"{name} is required for a source-qualified proof alternative"
                )
        if (
            isinstance(self.source_evidence_profile_version, bool)
            or not isinstance(self.source_evidence_profile_version, int)
            or self.source_evidence_profile_version < 1
        ):
            raise ProofAlternativeRegistryError(
                "source_evidence_profile_version must be a positive integer for a source-qualified proof alternative"
            )
        object.__setattr__(self, "native_record_types", _tokens(self.native_record_types))
        object.__setattr__(self, "required_fields", _field_tokens(self.required_fields))
        object.__setattr__(self, "accepted_metric_keys", _tokens(self.accepted_metric_keys, lower=True))
        has_raw = bool(self.native_record_types and self.required_fields)
        has_metrics = bool(self.accepted_metric_keys)
        if self.proof_kind == PROOF_KIND_RAW_RECORD:
            if not has_raw or has_metrics:
                raise ProofAlternativeRegistryError(
                    "RAW_RECORD alternatives require native record types and fields, and cannot declare metric keys"
                )
        elif self.proof_kind == PROOF_KIND_SOURCE_METRIC:
            if not has_metrics or self.native_record_types or self.required_fields:
                raise ProofAlternativeRegistryError(
                    "SOURCE_METRIC alternatives require metric keys and cannot declare raw record requirements"
                )
        elif self.proof_kind == PROOF_KIND_RAW_AND_SOURCE_METRIC:
            if not has_raw or not has_metrics:
                raise ProofAlternativeRegistryError(
                    "RAW_AND_SOURCE_METRIC alternatives require both raw records/fields and accepted metric keys"
                )
        if set(self.native_record_types) & set(self.required_fields):
            raise ProofAlternativeRegistryError("record types and required fields must remain distinct")
        if self.metadata is not None and not isinstance(self.metadata, Mapping):
            raise ProofAlternativeRegistryError("metadata must be a mapping")
        _assert_no_secret_material(
            dict(self.metadata or {}),
            field_name="proof_alternative.metadata",
        )

    def to_payload(self) -> dict[str, Any]:
        """Return a deterministic, JSON-safe contract for trusted Registry lineage."""
        return {
            "alternative_id": self.alternative_id,
            "group_id": self.group_id,
            "registry_version": self.registry_version,
            "claim_type": self.claim_type,
            "target_requirement": self.target_requirement,
            "proof_kind": self.proof_kind,
            "approval_status": self.approval_status,
            "approval_reference": self.approval_reference,
            "source_adapter_family": self.source_adapter_family,
            "source_profile_id": self.source_profile_id,
            "source_evidence_profile_version": self.source_evidence_profile_version,
            "source_schema_version": self.source_schema_version,
            "source_adapter_ref": self.source_adapter_ref,
            "native_record_types": list(self.native_record_types),
            "required_fields": list(self.required_fields),
            "accepted_metric_keys": list(self.accepted_metric_keys),
            "minimum_coverage_ratio": float(self.minimum_coverage_ratio),
            "minimum_independent_sources": int(self.minimum_independent_sources),
            "scope_policy_ref": self.scope_policy_ref,
            "time_coverage_policy_ref": self.time_coverage_policy_ref,
            "freshness_policy_ref": self.freshness_policy_ref,
            "authority_policy_ref": self.authority_policy_ref,
            "independence_policy_ref": self.independence_policy_ref,
            "integrity_policy_ref": self.integrity_policy_ref,
            "metadata": dict(self.metadata or {}),
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "ProofAlternative":
        """Rehydrate a proof contract only when its complete fingerprint matches."""
        if not isinstance(payload, Mapping):
            raise ProofAlternativeRegistryError("proof alternative payload must be a mapping")
        values = dict(payload)
        fingerprint = str(values.pop("fingerprint", "") or "").strip()
        allowed = {item.name for item in fields(cls)}
        unknown = set(values) - allowed
        if unknown:
            raise ProofAlternativeRegistryError(
                "proof alternative payload contains unknown fields: " + ", ".join(sorted(unknown))
            )
        alternative = cls(**values)
        if not fingerprint or fingerprint != alternative.fingerprint:
            raise ProofAlternativeRegistryError("proof alternative payload fingerprint is missing or invalid")
        return alternative

    @property
    def source_qualification(self) -> tuple[str | None, int, str | None, str | None, str]:
        return (
            self.source_profile_id,
            self.source_evidence_profile_version,
            self.source_schema_version,
            self.source_adapter_ref,
            self.source_adapter_family,
        )

    @property
    def fingerprint(self) -> str:
        payload = {
            "alternative_id": self.alternative_id,
            "group_id": self.group_id,
            "registry_version": self.registry_version,
            "claim_type": self.claim_type,
            "target_requirement": self.target_requirement,
            "proof_kind": self.proof_kind,
            "approval_status": self.approval_status,
            "approval_reference": self.approval_reference,
            "source_qualification": self.source_qualification,
            "source_evidence_profile_version": self.source_evidence_profile_version,
            "native_record_types": self.native_record_types,
            "required_fields": self.required_fields,
            "accepted_metric_keys": self.accepted_metric_keys,
            "minimum_coverage_ratio": float(self.minimum_coverage_ratio),
            "minimum_independent_sources": self.minimum_independent_sources,
            "scope_policy_ref": self.scope_policy_ref,
            "time_coverage_policy_ref": self.time_coverage_policy_ref,
            "freshness_policy_ref": self.freshness_policy_ref,
            "authority_policy_ref": self.authority_policy_ref,
            "independence_policy_ref": self.independence_policy_ref,
            "integrity_policy_ref": self.integrity_policy_ref,
            "metadata": dict(self.metadata or {}),
        }
        try:
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ProofAlternativeRegistryError("proof alternative metadata must be deterministically serializable") from exc
        return "sha256:" + hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class ProofAlternativeDecision:
    eligible: bool
    group_id: str
    satisfied_alternative_ids: tuple[str, ...]
    rejected_alternatives: Mapping[str, tuple[str, ...]]
    registry_version: str

    @property
    def satisfied(self) -> bool:
        return self.eligible


class ProofAlternativeRegistry:
    """Versioned OR-groups of source-qualified alternatives for semantic requirements."""

    def __init__(
        self,
        *,
        registry_version: str = DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        alternatives: Iterable[ProofAlternative] = (),
    ) -> None:
        self.registry_version = str(registry_version or "").strip()
        if not self.registry_version:
            raise ProofAlternativeRegistryError("registry_version is required")
        entries = tuple(alternatives)
        by_group: dict[tuple[str, str, str], list[ProofAlternative]] = {}
        by_id: dict[str, ProofAlternative] = {}
        qualifications: dict[
            tuple[str, str, str],
            set[tuple[Any, ...]],
        ] = {}
        group_ids_by_target: dict[tuple[str, str], set[str]] = {}
        group_contracts: dict[tuple[str, str, str], tuple[Any, ...]] = {}
        for item in entries:
            if item.registry_version != self.registry_version:
                raise ProofAlternativeRegistryError(
                    f"alternative {item.alternative_id} registry version differs from the active registry"
                )
            if item.alternative_id in by_id:
                raise ProofAlternativeRegistryError("duplicate alternative_id in active proof registry")
            # A claim may have more than one mandatory requirement with the same
            # display/semantic label but a different canonical requirement
            # signature. Keep those as separate AND obligations. Each group is
            # OR internally; callers must identify the group when it is ambiguous.
            key = (item.claim_type, item.target_requirement, item.group_id)
            metadata = item.metadata or {}
            group_contract = (
                _token(metadata.get("claim_family")),
                _tokens(metadata.get("pillar_refs", ())),
                bool(metadata.get("conditional_required", False)),
                _token(metadata.get("requirement_level")),
                _token(metadata.get("requirement_role")),
                str(metadata.get("applicability_rule_ref") or "").strip(),
                str(metadata.get("failure_policy") or "").strip(),
            )
            existing_group_contract = group_contracts.get(key)
            if existing_group_contract is not None and existing_group_contract != group_contract:
                raise ProofAlternativeRegistryError(
                    "proof alternative group-level requirement metadata must remain consistent across its alternatives"
                )
            group_contracts[key] = group_contract
            proof_shape = (
                item.source_qualification,
                item.proof_kind,
                item.native_record_types,
                item.required_fields,
                item.accepted_metric_keys,
                float(item.minimum_coverage_ratio),
                int(item.minimum_independent_sources),
                item.scope_policy_ref,
                item.time_coverage_policy_ref,
                item.freshness_policy_ref,
                item.authority_policy_ref,
                item.independence_policy_ref,
                item.integrity_policy_ref,
                (item.metadata or {}).get("applicability_rule_ref"),
                (item.metadata or {}).get("failure_policy"),
            )
            seen_qualifications = qualifications.setdefault(key, set())
            if proof_shape in seen_qualifications:
                raise ProofAlternativeRegistryError(
                    "duplicate source-qualified proof contract for the semantic requirement"
                )
            seen_qualifications.add(proof_shape)
            group_ids_by_target.setdefault((item.claim_type, item.target_requirement), set()).add(item.group_id)
            by_id[item.alternative_id] = item
            by_group.setdefault(key, []).append(item)
        self._by_semantic_requirement = {
            key: tuple(sorted(values, key=lambda value: value.alternative_id))
            for key, values in by_group.items()
        }
        self._group_ids_by_target = {
            key: tuple(sorted(values))
            for key, values in group_ids_by_target.items()
        }
        self._by_id = by_id

    @property
    def alternative_count(self) -> int:
        return len(self._by_id)

    @property
    def requirement_group_count(self) -> int:
        return len(self._by_semantic_requirement)

    @property
    def alternatives(self) -> tuple[ProofAlternative, ...]:
        """All active approved alternatives in deterministic identifier order."""
        return tuple(self._by_id[key] for key in sorted(self._by_id))

    def group_ids_for(self, claim_type: Any, target_requirement: Any) -> tuple[str, ...]:
        return self._group_ids_by_target.get((_token(claim_type), _token(target_requirement)), ())

    def alternatives_for(
        self,
        claim_type: Any,
        target_requirement: Any,
        *,
        group_id: str | None = None,
    ) -> tuple[ProofAlternative, ...]:
        target_key = (_token(claim_type), _token(target_requirement))
        group_ids = self._group_ids_by_target.get(target_key, ())
        if group_id is None:
            if len(group_ids) > 1:
                raise ProofAlternativeRegistryError(
                    "proof alternative group_id is required when the semantic target has multiple mandatory groups"
                )
            if not group_ids:
                return ()
            group_id = group_ids[0]
        if group_id not in group_ids:
            return ()
        return self._by_semantic_requirement.get((*target_key, group_id), ())

    def get(self, alternative_id: str) -> ProofAlternative | None:
        return self._by_id.get(str(alternative_id or "").strip())

    def evaluate(
        self,
        *,
        claim_type: Any,
        target_requirement: Any,
        proof_alternative_group_id: str | None = None,
        observed_record_types: Iterable[str] = (),
        observed_fields: Iterable[str] = (),
        observed_metric_keys: Iterable[str] = (),
        independent_source_count: int = 0,
        coverage_ratio: float = 0.0,
        independence_valid: bool = False,
        scope_valid: bool = False,
        time_coverage_valid: bool = False,
        freshness_valid: bool = False,
        provenance_valid: bool = False,
        authority_valid: bool = False,
        integrity_valid: bool = False,
        observed_source_profile_id: str | None = None,
        observed_source_evidence_profile_version: int | None = None,
        observed_source_schema_version: str | None = None,
        observed_source_adapter_ref: str | None = None,
        observed_source_adapter_family: str | None = None,
    ) -> ProofAlternativeDecision:
        """Evaluate alternatives with OR between them and AND within each alternative.

        This is a proof-contract evaluator, not a lifecycle gate. Callers must pass
        independently established quality-control facts; defaults deliberately fail
        closed. A successful alternative does not satisfy other mandatory claim
        requirements.
        """
        alternatives = self.alternatives_for(
            claim_type,
            target_requirement,
            group_id=proof_alternative_group_id,
        )
        group_id = alternatives[0].group_id if alternatives else (proof_alternative_group_id or "")
        records = set(_tokens(observed_record_types))
        fields = set(_field_tokens(observed_fields))
        metrics = set(_tokens(observed_metric_keys, lower=True))
        rejected: dict[str, tuple[str, ...]] = {}
        satisfied: list[str] = []
        for alternative in alternatives:
            reasons: list[str] = []
            if alternative.minimum_independent_sources > independent_source_count:
                reasons.append("MINIMUM_INDEPENDENT_SOURCES_NOT_MET")
            if float(coverage_ratio) < alternative.minimum_coverage_ratio:
                reasons.append("MINIMUM_COVERAGE_RATIO_NOT_MET")
            # Scope, provenance and integrity are universal proof controls.
            # Freshness and authority are conditional: require explicit validated
            # evidence only when the approved alternative declares those policies.
            # Scope, period coverage, provenance and integrity are universal
            # proof controls; freshness, authority and independence are conditional
            # on the approved alternative's declared policies.
            if not scope_valid:
                reasons.append("SCOPE_NOT_VALIDATED")
            if not time_coverage_valid:
                reasons.append("TIME_COVERAGE_NOT_VALIDATED")
            if alternative.freshness_policy_ref and not freshness_valid:
                reasons.append("FRESHNESS_NOT_VALIDATED")
            if not provenance_valid:
                reasons.append("PROVENANCE_NOT_VALIDATED")
            if alternative.authority_policy_ref and not authority_valid:
                reasons.append("SOURCE_AUTHORITY_NOT_VALIDATED")
            if (
                alternative.minimum_independent_sources > 1
                or alternative.independence_policy_ref
            ) and not independence_valid:
                reasons.append("INDEPENDENCE_NOT_VALIDATED")
            if not integrity_valid:
                reasons.append("EVIDENCE_INTEGRITY_NOT_VALIDATED")
            if alternative.source_profile_id and alternative.source_profile_id != observed_source_profile_id:
                reasons.append("SOURCE_PROFILE_MISMATCH")
            if alternative.source_evidence_profile_version != observed_source_evidence_profile_version:
                reasons.append("SOURCE_EVIDENCE_PROFILE_VERSION_MISMATCH")
            if alternative.source_schema_version and alternative.source_schema_version != observed_source_schema_version:
                reasons.append("SOURCE_SCHEMA_VERSION_MISMATCH")
            if alternative.source_adapter_ref and alternative.source_adapter_ref != observed_source_adapter_ref:
                reasons.append("SOURCE_ADAPTER_REF_MISMATCH")
            if alternative.source_adapter_family != _token(observed_source_adapter_family):
                reasons.append("SOURCE_ADAPTER_FAMILY_MISMATCH")
            if alternative.proof_kind in {PROOF_KIND_RAW_RECORD, PROOF_KIND_RAW_AND_SOURCE_METRIC}:
                if not set(alternative.native_record_types).issubset(records):
                    reasons.append("REQUIRED_NATIVE_RECORD_TYPES_MISSING")
                if not set(alternative.required_fields).issubset(fields):
                    reasons.append("REQUIRED_NATIVE_FIELDS_MISSING")
            if alternative.proof_kind in {PROOF_KIND_SOURCE_METRIC, PROOF_KIND_RAW_AND_SOURCE_METRIC}:
                if not set(alternative.accepted_metric_keys).issubset(metrics):
                    reasons.append("REQUIRED_SOURCE_METRIC_KEYS_MISSING")
            if reasons:
                rejected[alternative.alternative_id] = tuple(dict.fromkeys(reasons))
            else:
                satisfied.append(alternative.alternative_id)
        return ProofAlternativeDecision(
            eligible=bool(satisfied),
            group_id=group_id,
            satisfied_alternative_ids=tuple(satisfied),
            rejected_alternatives=rejected,
            registry_version=self.registry_version,
        )


__all__ = [
    "DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION",
    "PROOF_KIND_RAW_RECORD",
    "PROOF_KIND_SOURCE_METRIC",
    "PROOF_KIND_RAW_AND_SOURCE_METRIC",
    "ProofAlternative",
    "ProofAlternativeDecision",
    "ProofAlternativeRegistry",
    "ProofAlternativeRegistryError",
]
