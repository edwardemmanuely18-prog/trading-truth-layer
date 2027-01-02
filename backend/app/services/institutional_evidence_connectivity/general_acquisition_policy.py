"""Server-owned mapping selection policy for the general IEC acquisition API.

Production mappings are deliberately empty until a reviewed, versioned UCS-to-UEC
mapping is approved for a concrete institutional system key, schema version, and
source role. Request bodies never select mapping IDs. Adding a production mapping
is a reviewed source-code/configuration change, not a tenant-controlled operation.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import ipaddress
import json
import re
from typing import Any, Mapping
from urllib.parse import urlsplit

from .contracts.common import MetricPolicy, Pillar
from .contracts.request import EvidenceRequirement
from .services.ucs_requirement_mapping import UCSRequirementMappingRegistry
from .integrations.institutional_api import InstitutionalApiContractError, validate_capability_document


class GeneralAcquisitionPolicyError(ValueError):
    """The server-owned mapping policy is invalid or ambiguous."""


@dataclass(frozen=True, slots=True)
class ApprovedGeneralMappingBinding:
    """One reviewed mapping subset, bound to an exact source contract."""

    system_key: str
    schema_version: str
    source_role: str
    mapping_registry: UCSRequirementMappingRegistry
    selected_mapping_ids: tuple[str, ...]
    approval_reference: str

    def __post_init__(self) -> None:
        for name in ("system_key", "schema_version", "source_role", "approval_reference"):
            if not str(getattr(self, name) or "").strip():
                raise GeneralAcquisitionPolicyError(f"{name} is required for an approved IEC mapping binding")
        object.__setattr__(self, "system_key", self.system_key.strip().casefold())
        object.__setattr__(self, "schema_version", self.schema_version.strip())
        object.__setattr__(self, "source_role", self.source_role.strip().upper())
        object.__setattr__(self, "approval_reference", self.approval_reference.strip())
        if "SYNTHETIC" in self.approval_reference.upper() or "FIXTURE" in self.approval_reference.upper():
            raise GeneralAcquisitionPolicyError("synthetic or fixture approvals cannot authorize general acquisition")
        ids = tuple(str(item or "").strip() for item in self.selected_mapping_ids)
        if not ids or any(not item for item in ids) or len(ids) != len(set(ids)):
            raise GeneralAcquisitionPolicyError("selected_mapping_ids must be non-empty and unique")
        if not isinstance(self.mapping_registry, UCSRequirementMappingRegistry):
            raise GeneralAcquisitionPolicyError("mapping_registry must be a UCSRequirementMappingRegistry")
        approved_by_id = getattr(self.mapping_registry, "_mappings_by_id", {})
        for mapping_id in ids:
            entry = approved_by_id.get(mapping_id)
            if entry is None:
                raise GeneralAcquisitionPolicyError("binding selects a mapping absent from its registry")
            if str(getattr(entry, "approval_status", "")).upper() != "APPROVED":
                raise GeneralAcquisitionPolicyError("only approved mappings may be bound to general acquisition")
            entry_approval = str(getattr(entry, "approval_reference", "") or "").strip()
            if not entry_approval or "SYNTHETIC" in entry_approval.upper() or "FIXTURE" in entry_approval.upper():
                raise GeneralAcquisitionPolicyError("synthetic or fixture mappings cannot be used by general acquisition")
            metadata = getattr(entry, "metadata", {}) or {}
            if metadata.get("fixture_marker"):
                raise GeneralAcquisitionPolicyError("fixture mappings cannot be used by general acquisition")
            if metadata.get("not_for_production") is True:
                raise GeneralAcquisitionPolicyError("staging-only mappings cannot be used by general acquisition")
            if str(metadata.get("deployment_tier", "")).upper() in {"TEST_ONLY", "STAGING_ONLY", "DEVELOPMENT_ONLY"}:
                raise GeneralAcquisitionPolicyError("non-production mappings cannot be used by general acquisition")
        object.__setattr__(self, "selected_mapping_ids", ids)


# Intentionally no default production binding. The current audited branch contains
# staging-only DEAL/risk mappings, but no reviewed production mapping catalog.
# Populate this immutable tuple only after a concrete UCS requirement mapping and
# source schema have been reviewed and approved. No HTTP input can populate it.
GENERAL_SOURCE_MAPPING_BINDINGS: tuple[ApprovedGeneralMappingBinding, ...] = ()


def approved_general_mapping_binding_for(connection: Any) -> ApprovedGeneralMappingBinding | None:
    """Return the exact code-approved binding for a persisted connection or None.

    Matching uses stable system key, declared source schema version, and source
    role. URL, capability claims, and request-supplied IDs cannot select a mapping.
    """
    system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    matches = tuple(
        binding for binding in GENERAL_SOURCE_MAPPING_BINDINGS
        if binding.system_key == system_key
        and binding.schema_version == schema_version
        and binding.source_role == source_role
    )
    if len(matches) > 1:
        raise GeneralAcquisitionPolicyError("multiple approved mapping bindings match this source contract")
    return matches[0] if matches else None


def source_profile_qualified_claim_mapping_registry(
    connection: Any,
    source_evidence_profile: Any,
) -> tuple[UCSRequirementMappingRegistry, tuple[str, ...]]:
    """Bind approved semantic mappings to one exact active persisted source profile.

    The approved mapping determines semantics, native record names, fields, and
    metric policy. The persisted ProviderEvidenceProfile contributes only its
    platform identity/version/schema selector. A discovered provider field or
    metric is never promoted into a canonical claim requirement by this helper.
    """
    binding = approved_general_mapping_binding_for(connection)
    if binding is None:
        raise GeneralAcquisitionPolicyError(
            "no server-approved semantic claim mapping exists for this source identity, schema version, and role"
        )

    system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    profile_id = str(_value(source_evidence_profile, "profile_id") or "").strip()
    profile_schema = str(_value(source_evidence_profile, "schema_identity") or "").strip()
    profile_version = _value(source_evidence_profile, "version")
    profile_workspace = _value(source_evidence_profile, "workspace_id")
    profile_psc = str(_value(source_evidence_profile, "psc_id") or "").strip()
    if (
        not profile_id
        or not profile_schema
        or profile_schema != schema_version
        or isinstance(profile_version, bool)
        or not isinstance(profile_version, int)
        or profile_version < 1
        or profile_workspace != _value(connection, "workspace_id")
        or profile_psc != str(_value(connection, "psc_id") or "")
        or _value(source_evidence_profile, "active") is not True
    ):
        raise GeneralAcquisitionPolicyError(
            "active ProviderEvidenceProfile identity, version, workspace, PSC, and schema must match the exact source connection"
        )

    from .services.ucs_requirement_mapping import INSTITUTIONAL_SOURCE_ADAPTER

    selected_entries = []
    for mapping_id in binding.selected_mapping_ids:
        entry = binding.mapping_registry._mappings_by_id.get(mapping_id)
        if entry is None:
            raise GeneralAcquisitionPolicyError(
                "approved source mapping binding references a missing mapping registry entry"
            )
        if entry.claim_type not in {item.value for item in Pillar if item != Pillar.TRUST_INTELLIGENCE}:
            raise GeneralAcquisitionPolicyError("approved mapping claim type is not a supported direct IEC pillar")
        if entry.source_adapter_families != (INSTITUTIONAL_SOURCE_ADAPTER,):
            raise GeneralAcquisitionPolicyError(
                "approved mapping is not bound exclusively to the institutional source adapter family"
            )
        # Every selector is part of the reviewed mapping approval and fingerprint.
        # Never fill an omitted selector from discovery at runtime: doing so would
        # promote a broad mapping to a new source profile without review.
        if (
            entry.source_profile_id != profile_id
            or entry.source_evidence_profile_version != profile_version
            or entry.source_schema_version != profile_schema
            or entry.source_adapter_ref != "institutional-https-json-v1"
        ):
            raise GeneralAcquisitionPolicyError(
                "approved mapping is not pinned to the exact active ProviderEvidenceProfile ID, version, schema and adapter"
            )
        selected_entries.append(entry)

    registry = UCSRequirementMappingRegistry(
        registry_version=binding.mapping_registry.registry_version,
        mappings=tuple(selected_entries),
    )
    return registry, binding.selected_mapping_ids


def _value(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


__all__ = [
    "ApprovedGeneralMappingBinding",
    "GENERAL_SOURCE_MAPPING_BINDINGS",
    "GeneralAcquisitionPolicyError",
    "GENERAL_SOURCE_ACQUISITION_BINDINGS",
    "GENERAL_SOURCE_ACQUISITION_POLICY_VERSION",
    "GeneralSourceAcquisitionBinding",
    "general_source_acquisition_binding_for",
    "approved_general_mapping_binding_for",
    "source_profile_qualified_claim_mapping_registry",
    "is_exact_local_lab_source_connection",
    "source_native_capability_selection",
    "source_native_capability_snapshot_sha256",
    "validate_source_native_grant_payload",
    "source_native_binding_for_grant",
]

# Claim-independent acquisition contracts. These describe what a source is
# approved to contribute to the canonical Evidence Registry. Claim Operations
# applies its own claim-specific period/scope when it later consumes Registry data.
GENERAL_SOURCE_ACQUISITION_POLICY_VERSION = "TTL-IEC-SOURCE-ACQUISITION-1.0"


@dataclass(frozen=True, slots=True)
class GeneralSourceAcquisitionBinding:
    """Reviewed source-contract binding, independent of any UCS claim/version."""

    contract_id: str
    system_key: str
    schema_version: str
    source_role: str
    contract_version: str
    requirements: tuple[EvidenceRequirement, ...]
    approval_status: str
    approval_reference: str
    test_only: bool = False
    metadata: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        for name in (
            "contract_id", "system_key", "schema_version", "source_role",
            "contract_version", "approval_status", "approval_reference",
        ):
            if not str(getattr(self, name) or "").strip():
                raise GeneralAcquisitionPolicyError(f"source binding {name} is required")
        object.__setattr__(self, "system_key", self.system_key.strip().casefold())
        object.__setattr__(self, "schema_version", self.schema_version.strip())
        object.__setattr__(self, "source_role", self.source_role.strip().upper())
        object.__setattr__(self, "approval_status", self.approval_status.strip().upper())
        object.__setattr__(self, "approval_reference", self.approval_reference.strip())
        object.__setattr__(self, "requirements", tuple(self.requirements))
        object.__setattr__(self, "metadata", dict(self.metadata or {}))
        if not self.requirements:
            raise GeneralAcquisitionPolicyError("source acquisition binding must include at least one evidence requirement")
        if any(not isinstance(item, EvidenceRequirement) for item in self.requirements):
            raise GeneralAcquisitionPolicyError("source acquisition requirements must use the canonical IEC EvidenceRequirement contract")
        ids = [str(item.requirement_id).strip() for item in self.requirements]
        if len(ids) != len(set(ids)):
            raise GeneralAcquisitionPolicyError("source acquisition requirement IDs must be unique")
        if self.test_only:
            if self.approval_status != "TEST_ONLY" or "NOT_PRODUCTION_APPROVAL" not in self.approval_reference.upper():
                raise GeneralAcquisitionPolicyError("local-only bindings must be explicitly marked as non-production approvals")
        else:
            if self.approval_status != "APPROVED":
                raise GeneralAcquisitionPolicyError("production source contracts must have APPROVED status")
            reference = self.approval_reference.upper()
            if any(token in reference for token in ("SYNTHETIC", "FIXTURE", "NOT_PRODUCTION")):
                raise GeneralAcquisitionPolicyError("synthetic source contracts cannot be placed in the production binding catalog")
            metadata = self.metadata or {}
            if metadata.get("fixture_marker") or metadata.get("not_for_production") is True:
                raise GeneralAcquisitionPolicyError("fixture metadata is not permitted in production source contracts")


# Deliberately empty until a real institutional source contract is reviewed and
# approved. The development-only sample below is not a member of this catalog.
GENERAL_SOURCE_ACQUISITION_BINDINGS: tuple[GeneralSourceAcquisitionBinding, ...] = ()

_LOCAL_RISK_SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"
_LOCAL_RISK_SCHEMA_VERSION = "sample-risk-v1"
_LOCAL_RISK_FIXTURE_MARKER = "IEC_LOCAL_SAMPLE_API_FIXTURE"


def _local_risk_binding() -> GeneralSourceAcquisitionBinding:
    requirement = EvidenceRequirement(
        requirement_id="source-risk-snapshot-and-reported-var",
        pillar_refs=(Pillar.RISK,),
        claim_family="INSTITUTIONAL_SOURCE_INGESTION",
        evidence_family="RISK_POSITION",
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id", "observed_at", "gross_exposure"),
        optional_fields=("net_exposure", "margin_used", "currency"),
        granularity="1d",
        evidence_role="SUPPORTING",
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
        metadata={
            "deployment_tier": "LOCAL_ONLY",
            "fixture_marker": _LOCAL_RISK_FIXTURE_MARKER,
            "not_for_production": True,
            "contract_semantics": "raw-risk-snapshot-plus-source-reported-var",
        },
    )
    return GeneralSourceAcquisitionBinding(
        contract_id="local-risk-snapshot-source-contract",
        system_key=_LOCAL_RISK_SYSTEM_KEY,
        schema_version=_LOCAL_RISK_SCHEMA_VERSION,
        source_role="RISK",
        contract_version="1.0",
        requirements=(requirement,),
        approval_status="TEST_ONLY",
        approval_reference="LOCAL_SYNTHETIC_SOURCE_NOT_PRODUCTION_APPROVAL",
        test_only=True,
        metadata={"fixture_marker": _LOCAL_RISK_FIXTURE_MARKER, "loopback_only": True},
    )


@dataclass(frozen=True, slots=True)
class _LocalLabProfileSpec:
    """Exact TEST-fixture identity allowlist; record and metric schemas are discovered dynamically."""

    profile_name: str
    system_key: str
    schema_version: str
    source_role: str


_LOCAL_LAB_BASE_URL = "http://127.0.0.1:8877"
_MATURE_FUND_BASE_URL = "http://127.0.0.1:8878"
_LOCAL_LAB_FIXTURE_MARKER = "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B"
_MATURE_FUND_FIXTURE_MARKER = "TTL_MATURE_FUND_REFERENCE_MCC_V1"

# This is an identity/transport allowlist only. Evidence families, record types,
# field names and metric keys are never authorized by this list; they are derived
# from the persisted, validated v1.1 source capability snapshot on each request.
_LOCAL_LAB_PROFILE_SPECS: tuple[_LocalLabProfileSpec, ...] = (
    _LocalLabProfileSpec("identity", "ttl-iec-lab-identity-api", "identity-source-v1", "DILIGENCE"),
    _LocalLabProfileSpec("infrastructure", "ttl-iec-lab-infrastructure-api", "infrastructure-source-v1", "TECHNOLOGY"),
    _LocalLabProfileSpec("financial", "ttl-iec-lab-financial-api", "financial-operations-v1", "FINANCIAL"),
    _LocalLabProfileSpec("trading", "ttl-iec-lab-trading-api", "trading-operations-v1", "TRADING"),
    _LocalLabProfileSpec("governance", "ttl-iec-lab-governance-api", "governance-controls-v1", "CONTROL"),
    _LocalLabProfileSpec("due-diligence", "ttl-iec-lab-due-diligence-api", "due-diligence-v1", "DILIGENCE"),
    _LocalLabProfileSpec("transparency", "ttl-iec-lab-transparency-api", "transparency-disclosure-v1", "REPORTING"),
    _LocalLabProfileSpec("integrity", "ttl-iec-lab-integrity-api", "integrity-controls-v1", "CONTROL"),
    _LocalLabProfileSpec("compliance", "ttl-iec-lab-compliance-api", "compliance-operations-v1", "CONTROL"),
    _LocalLabProfileSpec("reputation", "ttl-iec-lab-reputation-api", "reputation-cases-v1", "REPORTING"),
    _LocalLabProfileSpec("portfolio", "ttl-iec-lab-portfolio-api", "portfolio-source-v1", "PORTFOLIO"),
    # Exact, additional synthetic identities for the mature-fund reference fixture.
    # These remain TEST_ONLY and source-native/UNMAPPED; this is not a production mapping.
    _LocalLabProfileSpec("mcc-identity", "meridian-crown-identity-api", "mcc-identity-v1", "DILIGENCE"),
    _LocalLabProfileSpec("mcc-infrastructure", "meridian-crown-infrastructure-api", "mcc-infrastructure-v1", "TECHNOLOGY"),
    _LocalLabProfileSpec("mcc-financial", "meridian-crown-financial-api", "mcc-financial-v1", "FINANCIAL"),
    _LocalLabProfileSpec("mcc-trading", "meridian-crown-trading-api", "mcc-trading-v1", "TRADING"),
    _LocalLabProfileSpec("mcc-risk", "meridian-crown-risk-api", "mcc-risk-v1", "RISK"),
    _LocalLabProfileSpec("mcc-governance", "meridian-crown-governance-api", "mcc-governance-v1", "CONTROL"),
    _LocalLabProfileSpec("mcc-due-diligence", "meridian-crown-due-diligence-api", "mcc-due-diligence-v1", "DILIGENCE"),
    _LocalLabProfileSpec("mcc-transparency", "meridian-crown-transparency-api", "mcc-transparency-v1", "REPORTING"),
    _LocalLabProfileSpec("mcc-integrity", "meridian-crown-integrity-api", "mcc-integrity-v1", "CONTROL"),
    _LocalLabProfileSpec("mcc-compliance", "meridian-crown-compliance-api", "mcc-compliance-v1", "CONTROL"),
    _LocalLabProfileSpec("mcc-reputation", "meridian-crown-reputation-api", "mcc-reputation-v1", "REPORTING"),
    _LocalLabProfileSpec("mcc-portfolio", "meridian-crown-portfolio-api", "mcc-portfolio-v1", "PORTFOLIO"),
)


def _string_tuple(connection: Any, *names: str, uppercase: bool = False) -> tuple[str, ...]:
    raw = None
    for name in names:
        raw = _value(connection, name)
        if raw is not None:
            break
    if not isinstance(raw, (tuple, list, set, frozenset)):
        return ()
    values: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            continue
        value = item.strip().upper() if uppercase else item.strip()
        if value not in values:
            values.append(value)
    return tuple(values)


def _capability_snapshot(connection: Any) -> dict[str, Any]:
    raw = _value(connection, "discovered_capabilities_json")
    if raw is None:
        raw = _value(connection, "discovered_capabilities")
    if not isinstance(raw, Mapping) or not raw:
        raise GeneralAcquisitionPolicyError("a persisted source capability snapshot is required before source-native acquisition")
    snapshot = dict(raw)
    remote_system_id = snapshot.get("system_id")
    if not isinstance(remote_system_id, str) or not remote_system_id.strip():
        raise GeneralAcquisitionPolicyError("the persisted source capability snapshot has no pinned API-declared system_id")
    try:
        validated = validate_capability_document(
            snapshot,
            expected_system_id=remote_system_id.strip(),
            expected_schema_version=str(_value(connection, "expected_schema_version") or "").strip() or None,
        )
    except (InstitutionalApiContractError, TypeError, ValueError) as exc:
        raise GeneralAcquisitionPolicyError("the persisted source capability snapshot failed current contract validation") from exc
    if validated.version != "1.1" or not validated.family_capabilities:
        raise GeneralAcquisitionPolicyError(
            "source-native acquisition requires a validated capability contract v1.1 with explicit family-scoped records, fields and metrics"
        )
    return validated.to_dict()


def source_native_capability_selection(connection: Any) -> dict[str, Any]:
    """Validate the persisted workspace family selection against source-declared v1.1 capabilities.

    Returns only metadata/declarations. It never reads source records or metric values.
    Each selected family is acquired as one bounded requirement so the source's own
    record/field/metric associations are preserved instead of cross-joined.
    """
    snapshot = _capability_snapshot(connection)
    family_names = _string_tuple(
        connection, "declared_evidence_families_json", "declared_evidence_families", uppercase=True,
    )
    declared_types = set(_string_tuple(connection, "declared_record_types_json", "declared_record_types", uppercase=True))
    declared_fields = set(_string_tuple(connection, "declared_fields_json", "declared_fields"))
    declared_metrics = set(_string_tuple(connection, "declared_source_metric_keys_json", "declared_source_metric_keys"))
    if not family_names:
        raise GeneralAcquisitionPolicyError(
            "select and save one or more v1.1 source evidence families for this workspace before creating a complete source-native grant"
        )
    family_by_name = {
        str(item.get("evidence_family", "")).strip().upper(): item
        for item in snapshot.get("family_capabilities", []) if isinstance(item, dict)
    }
    unknown = set(family_names) - set(family_by_name)
    if unknown:
        raise GeneralAcquisitionPolicyError("workspace family selection is not present in the current persisted source capability snapshot")
    if "TRUST_INTELLIGENCE" in set(family_names):
        raise GeneralAcquisitionPolicyError("TRUST_INTELLIGENCE is downstream-only and cannot be acquired as a direct source family")

    selected_docs = [family_by_name[name] for name in family_names]
    for document in selected_docs:
        family_name = str(document.get("evidence_family", "")).strip().upper()
        has_records = any(str(value).strip() for value in document.get("record_types", []))
        has_metrics = any(
            isinstance(metric, dict) and str(metric.get("metric_key", "")).strip()
            for metric in document.get("source_metrics", [])
        )
        if not has_records and not has_metrics:
            raise GeneralAcquisitionPolicyError(
                f"selected source family {family_name} declares neither record types nor source metrics and cannot form an acquisition requirement"
            )
    expected_types = {str(value).strip().upper() for doc in selected_docs for value in doc.get("record_types", []) if str(value).strip()}
    expected_fields = {str(value).strip() for doc in selected_docs for value in doc.get("fields", []) if str(value).strip()}
    expected_metrics = {
        str(metric.get("metric_key", "")).strip()
        for doc in selected_docs for metric in doc.get("source_metrics", [])
        if isinstance(metric, dict) and str(metric.get("metric_key", "")).strip()
    }
    if not expected_types and not expected_metrics:
        raise GeneralAcquisitionPolicyError("selected source families declare no record types or source metrics to acquire")
    # Family selection is explicit. Do not silently form a cross-product or use
    # capabilities outside the currently selected workspace source declaration.
    if declared_types != expected_types or declared_fields != expected_fields or declared_metrics != expected_metrics:
        raise GeneralAcquisitionPolicyError(
            "persisted workspace record, field or metric declarations do not exactly match the selected source families; inspect the current snapshot and save the family selection again"
        )

    context = {
        "system_key": str(_value(connection, "system_key") or "").strip().casefold(),
        "schema_version": str(_value(connection, "expected_schema_version") or "").strip(),
        "source_role": str(_value(connection, "source_role") or "").strip().upper(),
        "connection_id": str(_value(connection, "system_connection_id") or "").strip(),
        "source_node_id": str(_value(connection, "source_node_id") or "").strip(),
        "psc_id": str(_value(connection, "psc_id") or "").strip(),
        "source_environment": str(_value(connection, "environment") or "").strip().upper(),
        "snapshot": snapshot,
        "selected_families": sorted(family_names),
        "selected_record_types": sorted(declared_types),
        "selected_fields": sorted(declared_fields),
        "selected_source_metric_keys": sorted(declared_metrics),
    }
    fingerprint = hashlib.sha256(
        json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {
        "snapshot": snapshot,
        "selected_family_capabilities": tuple(selected_docs),
        "selected_evidence_families": tuple(family_names),
        "record_types": tuple(sorted(expected_types)),
        "fields": tuple(sorted(expected_fields)),
        "source_metric_keys": tuple(sorted(expected_metrics)),
        "capability_snapshot_sha256": fingerprint,
    }


def source_native_capability_snapshot_sha256(connection: Any) -> str:
    """Return the same snapshot/selection fingerprint used to bind grants."""
    return str(source_native_capability_selection(connection)["capability_snapshot_sha256"])


def _source_metric_input_record_types(metric: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the source-declared raw record dependencies for a metric, if any."""
    values: list[str] = []
    single = metric.get("input_record_type")
    if isinstance(single, str) and single.strip():
        values.append(single.strip().upper())
    many = metric.get("input_record_types")
    if isinstance(many, (list, tuple, set, frozenset)):
        values.extend(str(item).strip().upper() for item in many if isinstance(item, str) and item.strip())
    return tuple(dict.fromkeys(values))


def validate_source_native_grant_payload(connection: Any, grant_values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an explicit least-privilege subset against the persisted v1.1 snapshot.

    The grant may select fewer families/records/fields/metrics than the workspace
    discovered snapshot, but it may never add tokens, broaden scope through
    wildcards, or omit raw record inputs that a selected source metric declares.
    The returned fingerprint remains bound to the full validated snapshot and
    workspace family selection; the explicit grant arrays bind the authorized subset.
    """
    selection = source_native_capability_selection(connection)
    families = tuple(str(x).strip().upper() for x in grant_values.get("evidence_families", ()) if isinstance(x, str) and x.strip())
    types = tuple(str(x).strip().upper() for x in grant_values.get("record_types", ()) if isinstance(x, str) and x.strip())
    fields = tuple(str(x).strip() for x in grant_values.get("fields", ()) if isinstance(x, str) and x.strip())
    metrics = tuple(str(x).strip() for x in grant_values.get("source_metric_keys", ()) if isinstance(x, str) and x.strip())

    for label, values in (("evidence families", families), ("record types", types), ("fields", fields), ("source metric keys", metrics)):
        if len(values) != len(set(values)):
            raise GeneralAcquisitionPolicyError(f"source-native grant contains duplicate {label}")

    selected_family_set = set(families)
    available_family_names = set(selection["selected_evidence_families"])
    if not selected_family_set:
        raise GeneralAcquisitionPolicyError("select at least one discovered evidence family for the source-native grant")
    if not selected_family_set.issubset(available_family_names):
        raise GeneralAcquisitionPolicyError("the source-native grant includes a family outside the saved workspace capability selection")
    if "TRUST_INTELLIGENCE" in selected_family_set:
        raise GeneralAcquisitionPolicyError("TRUST_INTELLIGENCE is downstream-only and cannot be included in a source-native grant")

    docs_by_name = {
        str(item.get("evidence_family", "")).strip().upper(): item
        for item in selection["selected_family_capabilities"]
        if isinstance(item, dict)
    }
    selected_docs = [docs_by_name[name] for name in families]
    available_types_by_family = {
        name: {str(value).strip().upper() for value in doc.get("record_types", []) if isinstance(value, str) and value.strip()}
        for name, doc in docs_by_name.items() if name in selected_family_set
    }
    available_fields_by_family = {
        name: {str(value).strip() for value in doc.get("fields", []) if isinstance(value, str) and value.strip()}
        for name, doc in docs_by_name.items() if name in selected_family_set
    }
    available_metrics_by_family = {
        name: {
            str(metric.get("metric_key", "")).strip(): metric
            for metric in doc.get("source_metrics", [])
            if isinstance(metric, dict) and str(metric.get("metric_key", "")).strip()
        }
        for name, doc in docs_by_name.items() if name in selected_family_set
    }

    allowed_types = set().union(*available_types_by_family.values()) if available_types_by_family else set()
    allowed_fields = set().union(*available_fields_by_family.values()) if available_fields_by_family else set()
    allowed_metrics = set().union(*available_metrics_by_family.values()) if available_metrics_by_family else set()
    if not set(types).issubset(allowed_types):
        raise GeneralAcquisitionPolicyError("the source-native grant includes a record type outside the selected families' current declarations")
    if not set(fields).issubset(allowed_fields):
        raise GeneralAcquisitionPolicyError("the source-native grant includes a field outside the selected families' current declarations")
    if not set(metrics).issubset(allowed_metrics):
        raise GeneralAcquisitionPolicyError("the source-native grant includes a metric key outside the selected families' current declarations")
    if not types and not metrics:
        raise GeneralAcquisitionPolicyError("the source-native grant must authorize at least one declared raw record type or source metric")
    if types and not fields:
        raise GeneralAcquisitionPolicyError("select at least one declared field when authorizing raw evidence record types")
    if fields and not types:
        raise GeneralAcquisitionPolicyError("field allowlists require at least one selected raw evidence record type")

    # Every selected family must contribute a selected record type or metric; a
    # family label cannot be used to imply permissions for an otherwise empty family.
    selected_types_by_family: dict[str, set[str]] = {}
    selected_metrics_by_family: dict[str, set[str]] = {}
    for family_name in families:
        family_types = available_types_by_family.get(family_name, set()) & set(types)
        family_metric_keys = set(available_metrics_by_family.get(family_name, {})) & set(metrics)
        if not family_types and not family_metric_keys:
            raise GeneralAcquisitionPolicyError(f"selected family {family_name} must contribute at least one selected record type or source metric")
        family_field_selection = available_fields_by_family.get(family_name, set()) & set(fields)
        if family_types and not family_field_selection:
            raise GeneralAcquisitionPolicyError(
                f"selected raw record types in {family_name} require at least one allowed field from that family's declaration"
            )
        family_doc = docs_by_name[family_name]
        requirements_by_type = {
            str(item.get("record_type", "")).strip().upper(): tuple(
                str(field).strip() for field in item.get("required_fields", [])
                if isinstance(field, str) and field.strip()
            )
            for item in family_doc.get("record_requirements", [])
            if isinstance(item, dict) and isinstance(item.get("record_type"), str)
        }
        for record_type in sorted(family_types):
            required_projection = set(requirements_by_type.get(record_type, ()))
            missing_projection = required_projection - family_field_selection
            if missing_projection:
                rendered = ", ".join(sorted(missing_projection))
                raise GeneralAcquisitionPolicyError(
                    f"source-native grant for {family_name}/{record_type} omits source-declared required field(s): {rendered}"
                )
        selected_types_by_family[family_name] = family_types
        selected_metrics_by_family[family_name] = family_metric_keys

    # Metric definitions that name their raw input record types require those
    # record types in the same grant. This keeps the requested acquisition able
    # to preserve canonical input lineage rather than registering detached metrics.
    all_selected_types = set(types)
    for family_name in families:
        for metric_key in selected_metrics_by_family[family_name]:
            metric_definition = available_metrics_by_family[family_name][metric_key]
            missing_inputs = set(_source_metric_input_record_types(metric_definition)) - all_selected_types
            if missing_inputs:
                rendered = ", ".join(sorted(missing_inputs))
                raise GeneralAcquisitionPolicyError(
                    f"source metric {metric_key} requires its declared input record type(s) to be selected too: {rendered}"
                )

    return {
        **selection,
        "grant_evidence_families": tuple(families),
        "grant_record_types": tuple(types),
        "grant_fields": tuple(fields),
        "grant_source_metric_keys": tuple(metrics),
    }


def source_native_binding_for_grant(
    connection: Any,
    binding: "GeneralSourceAcquisitionBinding",
    grant_values: Mapping[str, Any],
) -> "GeneralSourceAcquisitionBinding":
    """Narrow a dynamic source-native contract to the exact explicit grant subset."""
    if not ((binding.metadata or {}).get("source_native_only") and (binding.metadata or {}).get("capability_snapshot_sha256")):
        return binding
    selection = validate_source_native_grant_payload(connection, grant_values)
    family_names = set(selection["grant_evidence_families"])
    selected_types = set(selection["grant_record_types"])
    selected_fields = set(selection["grant_fields"])
    selected_metrics = set(selection["grant_source_metric_keys"])
    requirements = []
    for requirement in binding.requirements:
        family_name = str(requirement.evidence_family or "").strip().upper()
        if family_name not in family_names:
            continue
        family_record_types = tuple(value for value in requirement.record_types if str(value).strip().upper() in selected_types)
        declared_fields = tuple(str(value).strip() for value in (requirement.metadata or {}).get("authorization_required_fields", requirement.optional_fields) if str(value).strip())
        family_fields = tuple(value for value in declared_fields if value in selected_fields)
        family_metrics = tuple(value for value in requirement.accepted_source_metric_keys if value in selected_metrics)
        if not family_record_types and not family_metrics:
            continue
        if family_record_types and not family_fields:
            raise GeneralAcquisitionPolicyError(f"selected raw record types for {family_name} have no authorized field projection")
        metadata = dict(requirement.metadata or {})
        metadata["authorization_required_fields"] = list(family_fields)
        metadata["authorization_required_record_types"] = list(family_record_types)
        metadata["authorization_required_source_metric_keys"] = list(family_metrics)
        selected_family_document = next(
            (
                item for item in selection["selected_family_capabilities"]
                if isinstance(item, dict)
                and str(item.get("evidence_family", "")).strip().upper() == family_name
            ),
            {},
        )
        selected_metric_definitions = {
            str(item.get("metric_key", "")).strip(): item
            for item in selected_family_document.get("source_metrics", [])
            if isinstance(item, dict) and str(item.get("metric_key", "")).strip()
        }
        metadata["source_metric_input_record_types_by_key"] = {
            metric_key: list(_source_metric_input_record_types(selected_metric_definitions[metric_key]))
            for metric_key in family_metrics
            if metric_key in selected_metric_definitions
        }
        if family_record_types and family_metrics:
            metric_policy = MetricPolicy.RAW_AND_SOURCE_METRIC
        elif family_metrics:
            metric_policy = MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        else:
            metric_policy = MetricPolicy.RAW_EVIDENCE_REQUIRED
        requirements.append(replace(
            requirement,
            record_types=family_record_types,
            required_fields=(),
            optional_fields=family_fields,
            source_metric_policy=metric_policy,
            accepted_source_metric_keys=family_metrics,
            metadata=metadata,
        ))
    if not requirements:
        raise GeneralAcquisitionPolicyError("the selected source-native grant produces no acquirable family requirements")
    resolved_families = tuple(str(req.evidence_family).strip().upper() for req in requirements)
    if set(resolved_families) != family_names:
        raise GeneralAcquisitionPolicyError("each selected source-native family must include at least one selected raw record type or source metric")
    grant_signature = {
        "families": sorted(family_names),
        "record_types": sorted(selected_types),
        "fields": sorted(selected_fields),
        "source_metric_keys": sorted(selected_metrics),
    }
    grant_hash = hashlib.sha256(
        json.dumps(grant_signature, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()[:16]
    metadata = dict(binding.metadata or {})
    metadata["selected_evidence_families"] = sorted(family_names)
    metadata["selected_record_types"] = sorted(selected_types)
    metadata["selected_fields"] = sorted(selected_fields)
    metadata["selected_source_metric_keys"] = sorted(selected_metrics)
    metadata["authorization_required_fields"] = sorted(selected_fields)
    metadata["source_native_grant_subset_sha256"] = grant_hash
    return replace(
        binding,
        contract_id=f"{binding.contract_id}-subset-{grant_hash}",
        requirements=tuple(requirements),
        metadata=metadata,
    )


def _local_lab_profile_for(connection: Any, *, base_url: str | None = None) -> _LocalLabProfileSpec | None:
    local_system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    candidate_url = base_url if base_url is not None else _value(connection, "base_url")
    normal_url = str(candidate_url or "").strip().rstrip("/").casefold()
    # Keep the original Wave 17B fixture on 8877 and the additional Meridian
    # Crown fixture on 8878. Exact remote identity/schema/role plus the matching
    # fixture endpoint determine the MCC profile; the local stable connection key
    # may be different from the API-declared system_id. This is required for older
    # registrations whose key was generated from the display name. It is not a
    # hostname-only grant: callers still require local TEST context and this exact
    # loopback endpoint.
    if normal_url not in {_LOCAL_LAB_BASE_URL, _MATURE_FUND_BASE_URL}:
        return None

    remote_system_id = ""
    if normal_url == _MATURE_FUND_BASE_URL:
        snapshot = _value(connection, "discovered_capabilities_json")
        if snapshot is None:
            snapshot = _value(connection, "discovered_capabilities")
        if isinstance(snapshot, Mapping):
            raw_id = snapshot.get("system_id")
            if isinstance(raw_id, str):
                remote_system_id = raw_id.strip().casefold()

    for profile in _LOCAL_LAB_PROFILE_SPECS:
        is_mature_fund_profile = profile.profile_name.startswith("mcc-")
        # MCC uses the API-declared identity pin; Wave 17B retains its original
        # exact stable-key contract.
        profile_identity = remote_system_id if normal_url == _MATURE_FUND_BASE_URL and is_mature_fund_profile else local_system_key
        if (
            profile.system_key == profile_identity
            and profile.schema_version == schema_version
            and profile.source_role == source_role
        ):
            expected_url = _MATURE_FUND_BASE_URL if is_mature_fund_profile else _LOCAL_LAB_BASE_URL
            if normal_url != expected_url:
                return None
            return profile
    return None


def is_exact_local_lab_source_connection(
    connection: Any,
    *,
    source_environment: str,
    local_ui_request: bool,
) -> bool:
    """Recognize only exact, declared loopback LAB connections for local TEST UI requests.

    The original Risk fixture remains explicitly recognized with its original
    identity. Other local profiles, including Portfolio, are recognized only
    when their exact identity is in the server-owned TEST map. Their validated
    v1.1 family capabilities remain source-native and UNMAPPED; no source family
    is guessed into a canonical pillar or placed in the production mapping catalog.
    """
    if not local_ui_request or str(source_environment or "").strip().upper() != "TEST":
        return False
    system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    base_url = str(_value(connection, "base_url") or "").strip().rstrip("/").casefold()
    if base_url not in {_LOCAL_LAB_BASE_URL, _MATURE_FUND_BASE_URL}:
        return False
    if (
        base_url == _LOCAL_LAB_BASE_URL
        and system_key == _LOCAL_RISK_SYSTEM_KEY
        and schema_version == _LOCAL_RISK_SCHEMA_VERSION
        and source_role == "RISK"
    ):
        return True
    return _local_lab_profile_for(connection, base_url=base_url) is not None


def _source_native_binding(connection: Any, *, test_only: bool, profile_name: str | None = None) -> GeneralSourceAcquisitionBinding:
    selection = source_native_capability_selection(connection)
    requirements: list[EvidenceRequirement] = []
    for family in selection["selected_family_capabilities"]:
        family_name = str(family["evidence_family"]).strip().upper()
        record_types = tuple(str(item).strip().upper() for item in family.get("record_types", ()) if str(item).strip())
        fields = tuple(str(item).strip() for item in family.get("fields", ()) if str(item).strip())
        metric_keys = tuple(
            str(metric.get("metric_key", "")).strip()
            for metric in family.get("source_metrics", ())
            if isinstance(metric, dict) and str(metric.get("metric_key", "")).strip()
        )
        if record_types and metric_keys:
            metric_policy = MetricPolicy.RAW_AND_SOURCE_METRIC
        elif metric_keys:
            metric_policy = MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        else:
            metric_policy = MetricPolicy.RAW_EVIDENCE_REQUIRED
        slug = re.sub(r"[^a-z0-9]+", "-", family_name.lower()).strip("-") or "family"
        requirements.append(EvidenceRequirement(
            requirement_id=f"source-native-{hashlib.sha256(family_name.encode('utf-8')).hexdigest()[:12]}-{slug[:48]}-v1",
            pillar_refs=(),
            claim_family="INSTITUTIONAL_SOURCE_INGESTION",
            evidence_family=family_name,
            record_types=record_types,
            required_fields=(),
            optional_fields=fields,
            granularity=None,
            evidence_role="SUPPORTING",
            minimum_coverage_ratio=1.0,
            minimum_independent_sources=1,
            source_metric_policy=metric_policy,
            accepted_source_metric_keys=metric_keys,
            metadata={
                "source_native_only": True,
                "semantic_mapping_status": "UNMAPPED",
                "source_native_family": family_name,
                "authorization_required_fields": list(fields),
                "capability_snapshot_sha256": selection["capability_snapshot_sha256"],
                "source_metric_keys_are_source_reported": True,
            },
        ))
    system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    identity = "\0".join((system_key, schema_version, source_role))
    identity_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    metadata: dict[str, Any] = {
        "source_native_only": True,
        "semantic_mapping_status": "UNMAPPED",
        "dynamic_capability_contract": True,
        "capability_snapshot_sha256": selection["capability_snapshot_sha256"],
        "selected_evidence_families": list(selection["selected_evidence_families"]),
        "authorization_required_fields": list(selection["fields"]),
        "deployment_tier": "LOCAL_ONLY" if test_only else "SOURCE_NATIVE_INGESTION",
    }
    if test_only:
        profile_key = str(profile_name or "").strip().casefold()
        fixture_marker = (
            "TTL_IEC_GENERIC_HTTP_TEST_ENDPOINT_V1"
            if profile_key == "generic-http-test"
            else _MATURE_FUND_FIXTURE_MARKER
            if profile_key.startswith("mcc-")
            else _LOCAL_LAB_FIXTURE_MARKER
        )
        metadata.update({
            "fixture_marker": fixture_marker,
            "loopback_only": True,
            "not_for_production": True,
            "source_profile": profile_name or "local-lab",
        })
    return GeneralSourceAcquisitionBinding(
        contract_id=f"source-native-{identity_hash}",
        system_key=system_key,
        schema_version=schema_version,
        source_role=source_role,
        contract_version="1.0",
        requirements=tuple(requirements),
        approval_status="TEST_ONLY" if test_only else "APPROVED",
        approval_reference=(
            f"LOCAL_SYNTHETIC_{(profile_name or 'SOURCE').upper().replace('-', '_')}_NOT_PRODUCTION_APPROVAL"
            if test_only else "TTL_SOURCE_NATIVE_INGESTION_POLICY_V1_APPROVED"
        ),
        test_only=test_only,
        metadata=metadata,
    )


def general_source_acquisition_binding_for(
    connection: Any,
    *,
    runtime_environment: str,
    source_environment: str,
    normalized_base_url: str,
    allow_local_fixture: bool = False,
    allow_test_http_loopback: bool = False,
) -> GeneralSourceAcquisitionBinding | None:
    """Resolve a static reviewed contract or a dynamic source-native v1.1 contract.

    Source-native contracts preserve source families/record names/metric keys as
    received and deliberately carry no pillar mapping. Creating the contract does
    not approve semantic mappings, evaluate sufficiency or verify claims.
    """
    system_key = str(_value(connection, "system_key") or "").strip().casefold()
    schema_version = str(_value(connection, "expected_schema_version") or "").strip()
    source_role = str(_value(connection, "source_role") or "").strip().upper()
    matches = tuple(
        binding for binding in GENERAL_SOURCE_ACQUISITION_BINDINGS
        if binding.system_key == system_key
        and binding.schema_version == schema_version
        and binding.source_role == source_role
    )
    if len(matches) > 1:
        raise GeneralAcquisitionPolicyError("multiple approved source contracts match this source identity")
    if matches:
        return matches[0]

    runtime = str(runtime_environment or "").strip().lower()
    source_env = str(source_environment or "").strip().upper()
    url = str(normalized_base_url or "").strip().rstrip("/").casefold()
    local_profile = _local_lab_profile_for(connection, base_url=url)
    local_risk = (
        system_key == _LOCAL_RISK_SYSTEM_KEY
        and schema_version == _LOCAL_RISK_SCHEMA_VERSION
        and source_role == "RISK"
        and url == _LOCAL_LAB_BASE_URL
    )
    if local_profile or local_risk or url in {_LOCAL_LAB_BASE_URL, _MATURE_FUND_BASE_URL}:
        if not (
            allow_local_fixture
            and runtime in {"local", "development"}
            and source_env == "TEST"
            and url in {_LOCAL_LAB_BASE_URL, _MATURE_FUND_BASE_URL}
        ):
            return None
        if local_risk:
            binding = _local_risk_binding()
            if binding.contract_id != "local-risk-snapshot-source-contract" or not binding.test_only:
                raise GeneralAcquisitionPolicyError("the local Risk source contract failed its fixed identity checks")
            return binding
        if local_profile is None:
            return None
        binding = _source_native_binding(connection, test_only=True, profile_name=local_profile.profile_name)
        if not binding.test_only or binding.system_key != system_key or binding.schema_version != schema_version or binding.source_role != source_role:
            raise GeneralAcquisitionPolicyError("the local source contract failed its fixed identity checks")
        return binding

    # All non-loopback institutional sources use the same dynamic, capability-
    # driven source-native ingestion contract after the route's explicit runtime
    # activation, URL/host, health, connection-proof and active grant checks.
    # A validated v1.1 family capability snapshot is mandatory; v1.0 aggregate
    # declarations cannot prove which records/fields/metrics belong together.
    if runtime not in {"local", "development", "test", "staging", "production"}:
        return None
    if not url.startswith(("https://", "http://")):
        return None
    if url.startswith("http://") and allow_test_http_loopback:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        try:
            local_address = ipaddress.ip_address(hostname) if hostname else None
        except ValueError:
            local_address = None
        is_loopback = hostname == "localhost" or bool(local_address and local_address.is_loopback)
        if not (
            is_loopback
            and runtime in {"local", "development"}
            and source_env == "TEST"
        ):
            return None
        # This dynamic contract remains explicitly test-only. A local HTTP endpoint
        # never becomes an approved production source merely because it is allowlisted.
        return _source_native_binding(connection, test_only=True, profile_name="generic-http-test")
    if url.startswith("http://") and source_env == "TEST":
        # Loopback HTTP is not eligible for the ordinary dynamic path. The guarded
        # local TEST branch above is required for that transport.
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        try:
            local_address = ipaddress.ip_address(hostname) if hostname else None
        except ValueError:
            local_address = None
        if hostname == "localhost" or bool(local_address and local_address.is_loopback):
            return None
    if source_env not in {"TEST", "STAGING", "PRODUCTION"}:
        return None
    if source_env == "PRODUCTION" and runtime not in {"production", "staging"}:
        return None
    if source_env == "STAGING" and runtime == "production":
        return None
    if source_env == "TEST" and runtime == "production":
        return None
    return _source_native_binding(connection, test_only=False)


