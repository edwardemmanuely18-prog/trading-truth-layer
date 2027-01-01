"""Source-produced metric contract. TTL-derived analytics must use their own engine contracts."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import ContractValidationError, MetricInputBasis, assert_no_secret_material, require_non_empty, require_utc_aware
from .source_environment import normalize_source_environment
from .scope import validate_source_scope

MetricValue = str | int | float | bool | list[Any] | dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class SourceInputReference:
    """Typed source-native lineage reference supplied by an institutional system.

    Native IDs are only meaningful in their source/type/schema/scope namespace.
    The reference deliberately does not contain a TTL canonical evidence ID; IEC
    resolves it only against lineage records that match every supplied identity
    component.
    """

    source_system_id: str
    record_type: str
    schema_version: str
    source_record_id: str
    scope: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("source_system_id", "record_type", "schema_version", "source_record_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 512:
                raise ContractValidationError(f"source input reference {name} must be a non-empty string of at most 512 characters")
            object.__setattr__(self, name, value.strip())
        object.__setattr__(self, "record_type", self.record_type.upper())
        object.__setattr__(self, "scope", validate_source_scope(self.scope, field_name="source_input_reference.scope"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_system_id": self.source_system_id,
            "record_type": self.record_type,
            "schema_version": self.schema_version,
            "source_record_id": self.source_record_id,
            "scope": dict(self.scope),
        }


def serialize_source_input_reference(value: "SourceInputReference | str") -> dict[str, Any] | str:
    """Serialize a typed lineage reference while retaining legacy opaque strings."""
    if isinstance(value, SourceInputReference):
        return value.to_dict()
    if isinstance(value, str):
        return value
    raise ContractValidationError("source input references must be typed references or legacy strings")


@dataclass(frozen=True, slots=True)
class SourceMetric:
    metric_id: str
    metric_key: str
    value: MetricValue
    unit: str | None
    currency: str | None
    period_start: datetime | None
    period_end: datetime | None
    granularity: str | None
    producer: str
    producer_version: str | None
    source_metric_id: str | None
    methodology_name: str | None
    methodology_version: str | None
    methodology_reference: str | None
    input_basis: MetricInputBasis = MetricInputBasis.UNKNOWN
    input_evidence_refs: tuple[str, ...] = ()
    reported_at: datetime | None = None
    scope: dict[str, Any] = field(default_factory=dict)
    precision: str | None = None
    limitations: tuple[str, ...] = ()
    provenance_ref: str | None = None
    source_input_refs: tuple[SourceInputReference | str, ...] = ()
    # Recoverable source-native representation. This is never interpreted as a
    # TTL-derived result and is stored separately from normalized metric fields.
    source_schema_version: str | None = None
    source_system_id: str | None = None
    source_adapter_family: str | None = None
    source_profile_id: str | None = None
    source_evidence_profile_version: int | None = None
    source_adapter_ref: str | None = None
    proof_alternative_group_id: str | None = None
    proof_alternative_id: str | None = None
    # SHA-256 computed by the IEC parser from the validated source metric contract.
    source_native_payload_hash: str | None = None
    proof_integrity_valid: bool = False
    proof_alternative_contract: dict[str, Any] | None = None
    proof_alternative_registry_contracts: tuple[dict[str, Any], ...] = ()
    source_native_payload: dict[str, Any] = field(default_factory=dict)
    # Canonical institutional runtime/deployment environment, separate from
    # trading-account environment. UNKNOWN is explicit when the source does not
    # provide one; the original configured/source label is retained separately.
    source_environment: str = "UNKNOWN"
    source_environment_label: str | None = None
    # Measurement-contract metadata is kept separate from the raw payload.
    metric_definition_id: str | None = None
    period_semantics: str | None = None
    quantity_dimension: str | None = None

    def __post_init__(self) -> None:
        for name in ("metric_id", "metric_key", "producer"):
            require_non_empty(getattr(self, name), name)
        canonical_environment, source_label = normalize_source_environment(
            self.source_environment,
            label=self.source_environment_label,
        )
        object.__setattr__(self, "source_environment", canonical_environment)
        object.__setattr__(self, "source_environment_label", source_label)
        for name in ("metric_definition_id", "period_semantics", "quantity_dimension"):
            raw = getattr(self, name)
            if raw is not None and (not isinstance(raw, str) or len(raw) > 512):
                raise ContractValidationError(f"source metric {name} must be a string of at most 512 characters or null")
            if isinstance(raw, str):
                object.__setattr__(self, name, raw.strip() or None)
        for name in ("period_start", "period_end", "reported_at"):
            require_utc_aware(getattr(self, name), name)
        if self.period_start and self.period_end and self.period_start > self.period_end:
            raise ContractValidationError("source metric period_start cannot be after period_end")
        def valid_value(item: Any) -> bool:
            if item is None or isinstance(item, (str, bool, int)):
                return True
            if isinstance(item, float):
                return item == item and item not in (float("inf"), float("-inf"))
            if isinstance(item, dict):
                return all(isinstance(key, str) and valid_value(nested) for key, nested in item.items())
            if isinstance(item, (list, tuple)):
                return all(valid_value(nested) for nested in item)
            return False
        if not valid_value(self.value):
            raise ContractValidationError("source metric value must be JSON-compatible and finite at every nesting level")
        object.__setattr__(self, "scope", validate_source_scope(self.scope, field_name="source_metric.scope"))
        assert_no_secret_material(self.source_native_payload, field_name="source_metric.source_native_payload")
        if not isinstance(self.source_native_payload, dict):
            raise ContractValidationError("source_metric.source_native_payload must be an object")
        try:
            import json
            json.dumps(self.source_native_payload, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ContractValidationError("source metric native payload must be finite JSON data") from exc
        if self.source_schema_version is not None and (not isinstance(self.source_schema_version, str) or len(self.source_schema_version) > 256):
            raise ContractValidationError("source metric schema version must be a string of at most 256 characters")
        for name in ("source_profile_id", "source_adapter_ref", "source_adapter_family"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ContractValidationError(f"{name} must be a non-empty string when supplied")
        if self.source_evidence_profile_version is not None and (
            isinstance(self.source_evidence_profile_version, bool)
            or not isinstance(self.source_evidence_profile_version, int)
            or self.source_evidence_profile_version < 1
        ):
            raise ContractValidationError("source evidence profile version must be a positive integer when supplied")
        if self.source_native_payload_hash is not None:
            digest = str(self.source_native_payload_hash).strip()
            if len(digest) != 64 or any(char not in "0123456789abcdefABCDEF" for char in digest):
                raise ContractValidationError("source metric payload hash must be a 64-character SHA-256 digest")
            object.__setattr__(self, "source_native_payload_hash", digest.lower())
        if not isinstance(self.proof_integrity_valid, bool):
            raise ContractValidationError("source metric proof_integrity_valid must be a boolean")
        if self.proof_integrity_valid is True and self.source_native_payload_hash is None:
            raise ContractValidationError("source metric proof integrity cannot be valid without a server-computed payload hash")
        if self.proof_alternative_id is not None and self.proof_alternative_contract is None:
            raise ContractValidationError("source-qualified source metrics require a fingerprinted proof alternative contract")
        if self.proof_alternative_contract is not None:
            if not isinstance(self.proof_alternative_contract, dict):
                raise ContractValidationError("source metric proof alternative contract must be an object")
            assert_no_secret_material(
                self.proof_alternative_contract,
                field_name="source_metric.proof_alternative_contract",
            )
            from app.services.claim_operations_v2.proof_alternative_registry import ProofAlternative
            try:
                proof_contract = ProofAlternative.from_payload(self.proof_alternative_contract)
            except Exception as exc:
                raise ContractValidationError("source metric proof alternative contract is invalid") from exc
            if (
                proof_contract.alternative_id != self.proof_alternative_id
                or proof_contract.group_id != self.proof_alternative_group_id
                or proof_contract.source_profile_id != self.source_profile_id
                or proof_contract.source_evidence_profile_version != self.source_evidence_profile_version
                or proof_contract.source_schema_version != self.source_schema_version
                or proof_contract.source_adapter_ref != self.source_adapter_ref
            ):
                raise ContractValidationError("source metric proof contract does not match its source qualification")
        registry_payloads = tuple(self.proof_alternative_registry_contracts or ())
        if len(registry_payloads) > 500:
            raise ContractValidationError("source metric proof registry cannot exceed 500 alternatives")
        if registry_payloads:
            if self.proof_alternative_id is None:
                raise ContractValidationError("source metric proof registry requires a selected source-qualified alternative")
            from app.services.claim_operations_v2.proof_alternative_registry import ProofAlternative
            try:
                registry_alternatives = tuple(
                    ProofAlternative.from_payload(payload)
                    for payload in registry_payloads
                )
                selected_contract = ProofAlternative.from_payload(self.proof_alternative_contract or {})
            except Exception as exc:
                raise ContractValidationError("source metric proof registry contains an invalid contract") from exc
            ids = [item.alternative_id for item in registry_alternatives]
            if len(ids) != len(set(ids)):
                raise ContractValidationError("source metric proof registry contains duplicate alternative IDs")
            if len({item.registry_version for item in registry_alternatives}) != 1 or len({item.claim_type for item in registry_alternatives}) != 1:
                raise ContractValidationError("source metric proof registry must contain one claim type and one registry version")
            if not any(
                item.alternative_id == selected_contract.alternative_id
                and item.fingerprint == selected_contract.fingerprint
                for item in registry_alternatives
            ):
                raise ContractValidationError("selected source metric proof contract is missing from the approved proof registry")
            registry_payloads = tuple(dict(payload) for payload in registry_payloads)
        elif self.proof_alternative_id is not None:
            # Older source connections may still emit the selected contract only.
            registry_payloads = ()
        object.__setattr__(self, "proof_alternative_registry_contracts", registry_payloads)
        if bool(self.proof_alternative_group_id) != bool(self.proof_alternative_id):
            raise ContractValidationError("source metric proof group and alternative IDs must be supplied together")
        if self.proof_alternative_id is not None:
            if not all((
                self.source_profile_id,
                self.source_evidence_profile_version,
                self.source_schema_version,
                self.source_adapter_ref,
            )):
                raise ContractValidationError("source-qualified metrics require the complete profile/schema/adapter identity")
        for ref in self.input_evidence_refs:
            if not isinstance(ref, str) or not ref.strip():
                raise ContractValidationError("source metric canonical input evidence references must be non-empty strings")
        for ref in self.source_input_refs:
            if isinstance(ref, str):
                if not ref.strip() or len(ref.strip()) > 512:
                    raise ContractValidationError("legacy source-native input references must be non-empty strings of at most 512 characters")
            elif not isinstance(ref, SourceInputReference):
                raise ContractValidationError("source metric source_input_refs must contain typed SourceInputReference values or legacy strings")
        # Missing method/time/basis details must be explicit rather than appearing fully specified.
        limitations = list(self.limitations)
        for missing, code in (
            (not self.methodology_name and not self.methodology_reference, "SOURCE_METHODOLOGY_NOT_PROVIDED"),
            (self.input_basis == MetricInputBasis.UNKNOWN, "SOURCE_INPUT_BASIS_UNKNOWN"),
            (self.reported_at is None, "SOURCE_REPORTED_AT_NOT_PROVIDED"),
            (self.period_start is None or self.period_end is None, "SOURCE_METRIC_PERIOD_NOT_FULLY_SPECIFIED"),
            (self.source_metric_id is None, "SOURCE_METRIC_ID_NOT_PROVIDED"),
            (self.metric_definition_id is None, "SOURCE_METRIC_DEFINITION_ID_NOT_PROVIDED"),
            (self.period_semantics is None, "SOURCE_METRIC_PERIOD_SEMANTICS_NOT_PROVIDED"),
            (self.input_basis in {MetricInputBasis.SOURCE_RECORDS, MetricInputBasis.MIXED_INPUTS} and not (self.input_evidence_refs or self.source_input_refs), "SOURCE_INPUT_EVIDENCE_REFERENCES_NOT_PROVIDED"),
        ):
            if missing and code not in limitations:
                limitations.append(code)
        object.__setattr__(self, "limitations", tuple(limitations))
