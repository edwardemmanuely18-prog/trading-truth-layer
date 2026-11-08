from __future__ import annotations

"""Source-neutral TVS V2 evidence contribution scoring.

The score evaluates eligible claim-scoped evidence by canonical evidential
purpose and quality. It does not require institutions to use the same native
field names, record labels, providers, or acquisition systems.

Institution-native objects receive semantic credit only through an approved,
claim-applicable descriptor already produced by the server-owned source-native
mapping layer. Source metrics are assessed as positive-only analytical support;
no native-key allowlist is consulted and no absent optional metric lowers the
core evidence score.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
import math
from typing import Any

from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type

MAXIMUM = 30.0
METRIC_CONTRIBUTION_CAP = 4.0
METRIC_GROUP_SATURATION = 4
EVIDENCE_DEPTH_SATURATION = 12

# Shared score dimensions. Claim type changes the set of relevant canonical
# purposes, not the scoring principles or the weights.
_CORE_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("canonical_purpose_coverage", 10.0),
    ("eligible_evidence_depth", 6.0),
    ("provenance_and_integrity", 6.0),
    ("scope_and_temporal_validity", 4.0),
    ("consistency_and_reconciliation", 2.0),
)
_GENERIC_SEMANTICS = {
    "", "source_metric", "metric", "institutional_source_record",
    "institutional_source_records", "unknown", "none", "null",
}
_NUMERIC_DIMENSIONS = {
    "MONETARY", "PRICE", "RATIO", "PERCENT", "COUNT", "DURATION",
    "QUANTITY", "SCORE",
}


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping):
            if name in obj and obj[name] is not None:
                return obj[name]
        else:
            value = getattr(obj, name, None)
            if value is not None:
                return value
    return default


def _upper(value: Any) -> str:
    return str(value or "").strip().upper()


def _token(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().upper().replace("-", "_").replace(" ", "_")


def _semantic_key(value: Any) -> str:
    token = str(value or "").strip()
    if not token:
        return ""
    canonical = canonical_evidence_type(token)
    return str(canonical or token).strip().lower()


def _metadata(record: Any) -> Mapping[str, Any]:
    value = _read(record, "metadata", default={}) or {}
    return value if isinstance(value, Mapping) else {}


def _descriptor(record: Any, *names: str) -> Mapping[str, Any]:
    metadata = _metadata(record)
    for name in names or ("source_native_descriptor", "source_native_metric_descriptor"):
        value = metadata.get(name)
        if isinstance(value, Mapping):
            return value
    for name in ("source_native_descriptor", "source_native_metric_descriptor"):
        value = _read(record, name, default=None)
        if isinstance(value, Mapping):
            return value
    return {}


def _claim_type(context: Any) -> str:
    scope = _read(context, "scope")
    metadata = _read(scope, "metadata", default={}) or {}
    return _upper(metadata.get("claim_type") if isinstance(metadata, Mapping) else None)


def _contract_requirements(context: Any) -> list[dict[str, Any]]:
    metadata = _read(_read(context, "evidence_profile"), "metadata", default={}) or {}
    contract = metadata.get("v2_claim_analytical_contract") if isinstance(metadata, Mapping) else None
    if not isinstance(contract, Mapping):
        return []

    candidates: Any = contract.get("requirements")
    if candidates is None:
        candidates = []
        for role_key in ("primary", "supporting", "corroborating", "registry", "subsystem", "cross_pillar"):
            value = contract.get(role_key)
            if isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, Mapping):
                        candidates.append(dict(item))
                    elif item is not None:
                        candidates.append({"evidence_type": str(item), "role": role_key})

    output = [dict(item) for item in (candidates or ()) if isinstance(item, Mapping)]
    existing = {
        _semantic_key(item.get("evidence_type") or item.get("type"))
        for item in output
        if _upper(item.get("origin")) == "INSTITUTIONAL_SUPPORT"
    }
    institutional_values = contract.get("institutional_supporting") or ()
    if isinstance(institutional_values, (list, tuple)):
        for item in institutional_values:
            if isinstance(item, Mapping):
                record = dict(item)
                record.setdefault("role", "SUPPORTING")
                record.setdefault("origin", "INSTITUTIONAL_SUPPORT")
                semantic = _semantic_key(record.get("evidence_type") or record.get("type"))
            elif item is not None:
                semantic = _semantic_key(item)
                record = {
                    "evidence_type": str(item),
                    "role": "SUPPORTING",
                    "origin": "INSTITUTIONAL_SUPPORT",
                }
            else:
                continue
            if semantic and semantic not in existing:
                output.append(record)
                existing.add(semantic)
    return output


def _contract_purposes(requirements: Sequence[Mapping[str, Any]]) -> set[str]:
    """Return claim assessment purposes; role/level do not create score gates."""
    purposes: set[str] = set()
    for requirement in requirements:
        value = (
            requirement.get("canonical_semantic_type")
            or requirement.get("target_semantic_type")
            or requirement.get("semantic_type")
            or requirement.get("evidence_type")
            or requirement.get("type")
        )
        semantic = _semantic_key(value)
        if semantic and semantic not in _GENERIC_SEMANTICS:
            purposes.add(semantic)
    return purposes


def _records(context: Any) -> tuple[Any, ...]:
    """Merge eligible evidence and scope-approved source-metric support once."""
    ordinary = tuple(_read(context, "eligible_evidence_records", default=()) or ())
    supplemental = tuple(_read(context, "source_metric_support_records", default=()) or ())
    combined: list[Any] = []
    positions: dict[str, int] = {}

    def key_for(record: Any) -> str:
        metadata = _metadata(record)
        descriptor = metadata.get("source_native_metric_descriptor") or metadata.get("source_native_descriptor")
        descriptor = descriptor if isinstance(descriptor, Mapping) else {}
        record_id = (
            _read(record, "evidence_id", "canonical_evidence_id", "id", default=None)
            or descriptor.get("evidence_id")
        )
        return f"id:{str(record_id).strip()}" if record_id not in (None, "") else f"object:{id(record)}"

    for record in ordinary:
        key = key_for(record)
        if key not in positions:
            positions[key] = len(combined)
            combined.append(record)
    # The support-channel copy carries an explicit scope disposition and should
    # replace an ordinary duplicate without increasing the evidence population.
    for record in supplemental:
        key = key_for(record)
        if key in positions:
            combined[positions[key]] = record
        else:
            positions[key] = len(combined)
            combined.append(record)
    return tuple(combined)


def _is_source_metric_record(record: Any) -> bool:
    evidence_type = _semantic_key(_read(record, "evidence_type", "type", default=""))
    descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
    return evidence_type == "source_metric" or _token(descriptor.get("object_kind")) in {"SOURCE_METRIC", "METRIC"}


def _is_institutional_record(record: Any, descriptor_index: Mapping[str, Mapping[str, Any]] | None = None) -> bool:
    evidence_type = _semantic_key(_read(record, "evidence_type", "type", default=""))
    descriptor = _descriptor(record, "source_native_descriptor", "source_native_record_descriptor")
    if not descriptor and descriptor_index:
        record_id = _record_id(record)
        descriptor = descriptor_index.get(record_id or "", {})
    return evidence_type == "institutional_source_record" or _token(descriptor.get("object_kind")) == "INSTITUTIONAL_SOURCE_RECORD"


def _approved_descriptor_for_claim(descriptor: Mapping[str, Any], claim_type: str) -> bool:
    if _upper(descriptor.get("mapping_status")) != "APPROVED":
        return False
    if not str(descriptor.get("mapping_version") or "").strip():
        return False
    if not str(descriptor.get("mapping_fingerprint") or "").strip():
        return False
    mapped_claim_types = {
        _token(value) for value in (descriptor.get("claim_types") or ()) if _token(value)
    }
    return bool(claim_type and claim_type in mapped_claim_types)


def _record_semantic_targets(
    record: Any,
    claim_type: str,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> set[str]:
    """Resolve canonical purposes using approved mapping output, not native names.

    Raw IEC evidence may not carry its eligibility descriptor on the flattened
    record itself. In that case, use the server-built source-record inventory,
    but only when its evidence ID joins to a record already present in the
    upstream eligible evidence set.
    """
    if _is_source_metric_record(record):
        return set()

    descriptor = _descriptor(record, "source_native_descriptor", "source_native_record_descriptor")
    if not descriptor and descriptor_index:
        descriptor = descriptor_index.get(_record_id(record) or "", {})
    if _is_institutional_record(record, descriptor_index) or _token(descriptor.get("object_kind")) == "INSTITUTIONAL_SOURCE_RECORD":
        if not _approved_descriptor_for_claim(descriptor, claim_type):
            return set()
        target = _semantic_key(descriptor.get("target_semantic_type"))
        return {target} if target and target not in _GENERIC_SEMANTICS else set()

    metadata = _metadata(record)
    semantic_values = metadata.get("semantic_types")
    if isinstance(semantic_values, (list, tuple, set, frozenset)):
        semantics = {
            _semantic_key(value) for value in semantic_values
            if _semantic_key(value) and _semantic_key(value) not in _GENERIC_SEMANTICS
        }
        if semantics:
            return semantics

    evidence_type = _semantic_key(_read(record, "evidence_type", "type", default=""))
    return {evidence_type} if evidence_type and evidence_type not in _GENERIC_SEMANTICS else set()


def _record_id(record: Any) -> str | None:
    descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
    value = _read(record, "evidence_id", "canonical_evidence_id", "id", default=None) or descriptor.get("evidence_id")
    return str(value).strip() if value not in (None, "") else None


def _eligible_raw_descriptor_index(context: Any, records: Sequence[Any]) -> dict[str, Mapping[str, Any]]:
    """Join server-built IEC mapping descriptors to the eligible raw record set.

    The profile inventory is a description of Registry evidence, not itself an
    eligibility decision. Only descriptor IDs that exactly match an upstream
    eligible record enter this index, so inventory-only or excluded records do
    not contribute to TVS.
    """
    eligible_ids = {_record_id(record) for record in records}
    eligible_ids.discard(None)
    if not eligible_ids:
        return {}
    profile = _read(context, "evidence_profile")
    profile_metadata = _read(profile, "metadata", default={}) or {}
    if not isinstance(profile_metadata, Mapping):
        return {}
    inventory = profile_metadata.get("v2_source_native_record_inventory")
    if not isinstance(inventory, Mapping):
        return {}
    descriptors = inventory.get("source_records") or ()
    output: dict[str, Mapping[str, Any]] = {}
    for descriptor in descriptors:
        if not isinstance(descriptor, Mapping):
            continue
        record_id = descriptor.get("evidence_id") or descriptor.get("source_evidence_id")
        key = str(record_id).strip() if record_id not in (None, "") else ""
        if not key or key not in eligible_ids:
            continue
        if _token(descriptor.get("object_kind")) != "INSTITUTIONAL_SOURCE_RECORD":
            continue
        output[key] = descriptor
    return output


def _source_identity(
    record: Any,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> str | None:
    metadata = _metadata(record)
    descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
    if not descriptor and descriptor_index:
        descriptor = descriptor_index.get(_record_id(record) or "", {})
    candidates = (
        _read(record, "source_id", "source_system_id", "source", "evidence_source", "provider_source", "provider_name", "provider", "source_adapter_family", default=None),
        metadata.get("source_system_id"), metadata.get("source_adapter_family"),
        metadata.get("provider_name"), metadata.get("provider"),
        descriptor.get("source_system_id"), descriptor.get("source_adapter_family"),
        descriptor.get("producer"),
    )
    for candidate in candidates:
        if isinstance(candidate, Mapping):
            candidate = (
                candidate.get("source_system_id") or candidate.get("source_id")
                or candidate.get("provider_name") or candidate.get("name")
            )
        if candidate not in (None, ""):
            return _token(candidate)
    return None


def _has_integrity_proof(
    record: Any,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> bool:
    metadata = _metadata(record)
    descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
    if not descriptor and descriptor_index:
        descriptor = descriptor_index.get(_record_id(record) or "", {})
    hash_fields = (
        "source_native_payload_hash", "source_payload_hash", "raw_payload_hash", "evidence_hash",
        "content_hash", "payload_hash", "canonical_hash",
    )
    if any(_read(record, name, default=None) not in (None, "") for name in hash_fields):
        return True
    if any(metadata.get(name) not in (None, "") for name in hash_fields):
        return True
    if any(descriptor.get(name) not in (None, "") for name in hash_fields):
        return True
    integrity_state = _upper(
        metadata.get("integrity_state") or metadata.get("integrity_status")
        or descriptor.get("integrity_state") or descriptor.get("integrity_status")
    )
    return integrity_state in {"VERIFIED", "VALID", "PASSED", "INTACT", "TRUSTED"}


def _provenance_integrity_ratio(
    records: Sequence[Any],
    claim_type: str,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> float:
    if not records:
        return 0.0
    record_scores: list[float] = []
    for record in records:
        checks: list[float] = [
            1.0 if _record_id(record) else 0.0,
            1.0 if _source_identity(record, descriptor_index) else 0.0,
        ]
        # Content-integrity proof is scored when the record exposes a relevant
        # hash or integrity state. Its absence is not treated as a failed hash.
        if _has_integrity_proof(record, descriptor_index):
            checks.append(1.0)
        descriptor = _descriptor(record, "source_native_descriptor", "source_native_record_descriptor")
        if not descriptor and descriptor_index:
            descriptor = descriptor_index.get(_record_id(record) or "", {})
        if _is_institutional_record(record, descriptor_index):
            checks.append(1.0 if _approved_descriptor_for_claim(descriptor, claim_type) else 0.0)
        record_scores.append(sum(checks) / len(checks))
    return sum(record_scores) / len(record_scores)


def _has_temporal_coverage(
    record: Any,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> bool:
    metadata = _metadata(record)
    descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
    if not descriptor and descriptor_index:
        descriptor = descriptor_index.get(_record_id(record) or "", {})
    period_start = (
        _read(record, "period_start", "source_metric_period_start", "source_native_period_start", default=None)
        or metadata.get("period_start") or descriptor.get("period_start")
    )
    period_end = (
        _read(record, "period_end", "source_metric_period_end", "source_native_period_end", default=None)
        or metadata.get("period_end") or descriptor.get("period_end")
    )
    observed = (
        _read(record, "observed_at", "timestamp", "source_timestamp", "created_at", default=None)
        or metadata.get("observed_at") or descriptor.get("observed_at")
        or descriptor.get("reported_at")
    )
    return bool((period_start and period_end) or observed)


def _scope_temporal_ratio(
    records: Sequence[Any],
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> float:
    if not records:
        return 0.0
    # Membership in the upstream eligible set is the authoritative scope pass.
    # Explicit periods/timestamps increase temporal observability, but missing
    # optional period fields do not penalize otherwise eligible evidence.
    scope_pass = 1.0
    temporal_items = [record for record in records if _has_temporal_coverage(record, descriptor_index)]
    temporal_ratio = len(temporal_items) / max(len(records), 1)
    return (0.75 * scope_pass) + (0.25 * temporal_ratio)


def _metric_dimension(value: Any) -> str:
    token = _token(value)
    aliases = {
        "PERCENTAGE": "PERCENT", "PCT": "PERCENT", "%": "PERCENT",
        "MONEY": "MONETARY", "AMOUNT": "MONETARY", "CURRENCY": "MONETARY",
        "INTEGER_COUNT": "COUNT", "COUNTS": "COUNT", "MULTIPLE": "RATIO",
        "TIME": "DURATION", "SECONDS": "DURATION", "DAYS": "DURATION",
    }
    return aliases.get(token, token)


def _finite_source_metric_value(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _metric_group(descriptor: Mapping[str, Any], dimension: str) -> str:
    canonical_key = str(descriptor.get("canonical_metric_key") or "").strip().lower()
    if canonical_key:
        return f"CANONICAL_METRIC:{canonical_key}"
    approved_targets = sorted({
        _semantic_key(value) for value in (descriptor.get("approved_requirement_targets") or ())
        if _semantic_key(value)
    })
    if approved_targets:
        return "APPROVED_PURPOSES:" + "|".join(approved_targets)
    # No native field name is used as a scoring identity. Unclassified but
    # approved measurements share a neutral dimensional bucket until an
    # institution-neutral canonical metric identity is assigned by governance.
    return f"UNCLASSIFIED_METRIC_DIMENSION:{dimension}"


def _metric_quality(descriptor: Mapping[str, Any], dimension: str) -> float:
    """Assess transparency/reproducibility of a valid approved metric."""
    canonical_key = bool(str(descriptor.get("canonical_metric_key") or "").strip())
    approved_targets = bool(descriptor.get("approved_requirement_targets"))
    definition = bool(str(descriptor.get("metric_definition_id") or "").strip())
    unit = bool(str(descriptor.get("source_reported_unit") or "").strip())
    method_name = bool(str(descriptor.get("methodology_name") or "").strip())
    method_version = bool(str(descriptor.get("methodology_version") or "").strip())
    period_start = bool(descriptor.get("period_start"))
    period_end = bool(descriptor.get("period_end"))
    reported_at = bool(descriptor.get("reported_at"))
    input_basis = bool(descriptor.get("input_basis"))
    input_references = descriptor.get("input_references") or ()
    has_input_references = isinstance(input_references, (list, tuple, set, frozenset)) and bool(input_references)

    signals = (
        (0.20, 1.0),  # Exact approved mapping + claim applicability is a gate.
        (0.15, 1.0 if (canonical_key or approved_targets) else 0.5),
        (0.15, 1.0 if definition else 0.0),
        (0.15, 1.0 if dimension in _NUMERIC_DIMENSIONS and (unit or dimension) else 0.0),
        (0.15, 1.0 if (method_name and method_version) else 0.5 if (method_name or method_version) else 0.0),
        (0.10, 1.0 if (period_start and period_end) else 0.5 if (period_start or period_end or reported_at) else 0.0),
        (0.10, 1.0 if (input_basis or has_input_references) else 0.0),
    )
    return sum(weight * value for weight, value in signals)


def _source_metric_contract_coverage(
    requirements: Sequence[Mapping[str, Any]],
    records: Sequence[Any],
    *,
    claim_type: str | None = None,
) -> dict[str, Any]:
    """Evaluate approved claim-applicable metrics without native-key allowlists.

    ``requirements`` is accepted for API compatibility, but native keys listed
    there are intentionally not used to decide whether a mapped metric scores.
    The server-approved source-native descriptor is authoritative.
    """
    del requirements  # Prevent an accidental reintroduction of native-key matching.
    normalized_claim_type = _token(claim_type)
    eligible: list[Any] = []
    groups: set[str] = set()
    canonical_keys: set[str] = set()
    native_keys: set[str] = set()
    quality_by_group: dict[str, float] = {}
    rejection_counts: Counter[str] = Counter()

    for record in records:
        if not _is_source_metric_record(record):
            continue
        metadata = _metadata(record)
        descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
        if not descriptor:
            rejection_counts["MISSING_SERVER_DESCRIPTOR"] += 1
            continue
        if _upper(descriptor.get("mapping_status")) != "APPROVED":
            rejection_counts["MAPPING_NOT_APPROVED"] += 1
            continue
        if not str(descriptor.get("mapping_version") or "").strip() or not str(descriptor.get("mapping_fingerprint") or "").strip():
            rejection_counts["MAPPING_IDENTITY_INCOMPLETE"] += 1
            continue
        if _token(descriptor.get("target_semantic_type")) not in {"SOURCE_METRIC", "METRIC"}:
            rejection_counts["INVALID_TARGET_SEMANTIC_TYPE"] += 1
            continue
        mapped_claim_types = {_token(value) for value in (descriptor.get("claim_types") or ()) if _token(value)}
        if not normalized_claim_type or normalized_claim_type not in mapped_claim_types:
            rejection_counts["CLAIM_APPLICABILITY_MISSING"] += 1
            continue
        scope_eligible = metadata.get("source_metric_scope_eligible")
        record_eligible = _read(record, "eligible", default=True) is not False
        if scope_eligible is False or (not record_eligible and scope_eligible is not True):
            rejection_counts["SCOPE_NOT_ELIGIBLE"] += 1
            continue
        if bool(descriptor.get("quantity_dimension_conflict") or metadata.get("quantity_dimension_conflict")):
            rejection_counts["QUANTITY_DIMENSION_CONFLICT"] += 1
            continue
        raw_value = descriptor.get("source_reported_value", metadata.get("source_reported_value"))
        if not _finite_source_metric_value(raw_value):
            rejection_counts["NON_NUMERIC_OR_NONFINITE_VALUE"] += 1
            continue
        dimension = _metric_dimension(descriptor.get("quantity_dimension") or metadata.get("quantity_dimension"))
        if dimension not in _NUMERIC_DIMENSIONS:
            rejection_counts["UNSUPPORTED_OR_MISSING_DIMENSION"] += 1
            continue

        eligible.append(record)
        native_key = str(descriptor.get("native_key") or "").strip().lower()
        if native_key:
            native_keys.add(native_key)  # diagnostic only; never used for score identity
        canonical_key = str(descriptor.get("canonical_metric_key") or "").strip().lower()
        if canonical_key:
            canonical_keys.add(canonical_key)
        group = _metric_group(descriptor, dimension)
        groups.add(group)
        # One canonical metric group contributes one quality observation. A
        # repeated row or alias cannot change the group weight by volume.
        quality_by_group[group] = max(
            quality_by_group.get(group, 0.0),
            _metric_quality(descriptor, dimension),
        )

    group_count = len(groups)
    breadth_ratio = min(1.0, group_count / float(METRIC_GROUP_SATURATION)) if eligible else None
    quality_values = list(quality_by_group.values())
    quality_ratio = sum(quality_values) / len(quality_values) if quality_values else None
    contribution_ratio = (
        (0.60 * breadth_ratio) + (0.40 * quality_ratio)
        if breadth_ratio is not None and quality_ratio is not None else 0.0
    )
    contribution_points = round(METRIC_CONTRIBUTION_CAP * contribution_ratio, 2)
    return {
        "declared_metric_keys": (),  # retained for older detail consumers; native keys are not allowlisted
        "eligible_metric_keys": tuple(sorted(canonical_keys or groups)),
        "eligible_metric_groups": tuple(sorted(groups)),
        "eligible_metric_key_count": len(canonical_keys or groups),
        "eligible_metric_records": len(eligible),
        "eligible_native_key_count_diagnostic_only": len(native_keys),
        "coverage_ratio": round(contribution_ratio, 4) if eligible else None,
        "contribution_ratio": round(contribution_ratio, 4) if eligible else 0.0,
        "coverage_ratio_semantics": "CANONICAL_METRIC_BREADTH_AND_QUALITY",
        "breadth_ratio": round(breadth_ratio, 4) if breadth_ratio is not None else None,
        "quality_ratio": round(quality_ratio, 4) if quality_ratio is not None else None,
        "bonus_points": contribution_points,
        "bonus_cap_points": METRIC_CONTRIBUTION_CAP,
        "scoring_state": "CONTRIBUTING" if eligible else "NO_ELIGIBLE_SUPPORTING_METRICS",
        "native_key_allowlist_used": False,
        "metric_identity_basis": "CANONICAL_METRIC_KEY_OR_APPROVED_PURPOSES_OR_NEUTRAL_DIMENSION_BUCKET",
        "absence_penalty": 0.0,
        "methodology_version": "TVS_UNIVERSAL_EVIDENCE_CONTRIBUTION_V1",
        "rejection_counts": dict(sorted(rejection_counts.items())),
        "_eligible_records": tuple(eligible),
    }


def _eligible_raw_records(records: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(
        record for record in records
        if not _is_source_metric_record(record)
        and _read(record, "eligible", default=True) is not False
    )


def _effective_depth_units(
    records: Sequence[Any],
    claim_type: str,
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> int:
    purpose_counts: Counter[str] = Counter()
    seen: set[str] = set()
    for record in records:
        record_id = _record_id(record) or f"object:{id(record)}"
        if record_id in seen:
            continue
        seen.add(record_id)
        semantic = next(
            iter(sorted(_record_semantic_targets(record, claim_type, descriptor_index))),
            "unclassified_evidence",
        )
        purpose_counts[semantic] += 1
    # Bound repeated evidence for each canonical purpose, independent of how
    # an institution partitions records across source systems.
    return min(EVIDENCE_DEPTH_SATURATION, sum(min(3, count) for count in purpose_counts.values()))


def _source_diversity_contribution(
    records: Sequence[Any],
    descriptor_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Report source breadth without rewarding or penalizing system count.

    Institutions may legitimately operate one integrated platform or many
    specialised systems. Source count alone is not proof of independent
    corroboration, so it is diagnostic only and never changes the score.
    """
    sources = {
        _source_identity(record, descriptor_index)
        for record in records
        if _source_identity(record, descriptor_index)
    }
    source_count = len(sources)
    return {
        "observed_raw_evidence_source_count": source_count,
        "contribution_points": 0.0,
        "contribution_cap_points": 0.0,
        "scoring_state": (
            "MULTIPLE_SOURCES_OBSERVED_NOT_AUTOMATICALLY_REWARDED" if source_count > 1
            else "SINGLE_SOURCE_NOT_PENALIZED" if source_count == 1
            else "SOURCE_NOT_OBSERVED_NOT_PENALIZED"
        ),
        "scored_as_independent_corroboration": False,
        "absence_penalty": 0.0,
    }


def _consistency_ratio(context: Any, records: Sequence[Any]) -> float | None:
    state = ""
    for name in ("reconciliation_context", "integrity_context"):
        candidate = _read(context, name, default={}) or {}
        if isinstance(candidate, Mapping):
            state = _upper(candidate.get("state") or candidate.get("status") or candidate.get("result"))
        else:
            state = _upper(candidate)
        if state:
            break
    if state in {"RECONCILED", "MATCHED", "CLEAR", "CONSISTENT", "VERIFIED", "PASSED", "INTACT"}:
        return 1.0
    if state in {"CONFLICT", "CONFLICTED", "UNRESOLVED", "UNRESOLVED_CONFLICT", "FAILED", "INVALID"}:
        return 0.0
    if state in {"PARTIAL", "REVIEW", "REVIEW_REQUIRED", "IN_PROGRESS"}:
        return 0.5

    explicit_conflicts = 0
    explicit_observations = 0
    for record in records:
        metadata = _metadata(record)
        conflict = _upper(metadata.get("conflict_state") or metadata.get("integrity_conflict_state"))
        if conflict:
            explicit_observations += 1
            if conflict in {"CONFLICT", "CONFLICTED", "UNRESOLVED", "FAILED"}:
                explicit_conflicts += 1
    if explicit_observations:
        return 1.0 - (explicit_conflicts / explicit_observations)
    return None


def _legacy_requirement_groups(requirements: Sequence[Mapping[str, Any]]) -> tuple[set[str], set[str], set[str], set[str]]:
    """Diagnostics only. These group labels no longer create weighted score gates."""
    primary: set[str] = set()
    supporting: set[str] = set()
    corroborating: set[str] = set()
    cross_pillar: set[str] = set()
    for req in requirements:
        kind = _semantic_key(req.get("evidence_type") or req.get("type"))
        if not kind or kind in _GENERIC_SEMANTICS:
            continue
        role = _upper(req.get("role"))
        level = _upper(req.get("level"))
        origin = _upper(req.get("origin"))
        if role == "PRIMARY" or level == "REQUIRED":
            primary.add(kind)
        elif role == "SUPPORTING":
            supporting.add(kind)
        elif role == "CORROBORATING":
            corroborating.add(kind)
        if origin == "CROSS_PILLAR" or kind.endswith("_claim"):
            cross_pillar.add(kind)
    return primary, supporting, corroborating, cross_pillar


def score_claim_evidence(context: Any) -> dict[str, Any]:
    """Compute the universal, source-neutral TVS Evidence score (0–30)."""
    claim_type = _claim_type(context)
    requirements = _contract_requirements(context)
    purposes = _contract_purposes(requirements)
    records = _records(context)
    metrics_result = _source_metric_contract_coverage(requirements, records, claim_type=claim_type)
    metric_records = metrics_result.pop("_eligible_records")
    raw_records = _eligible_raw_records(records)
    accepted_records = tuple((*raw_records, *metric_records))
    # The server-built inventory contains approved mappings generated by the
    # existing TVS context builder. Join only by IDs already present in the
    # eligible raw evidence set; never score inventory-only objects.
    raw_descriptor_index = _eligible_raw_descriptor_index(context, raw_records)

    raw_covered_purposes: set[str] = set()
    for record in raw_records:
        raw_covered_purposes.update(_record_semantic_targets(record, claim_type, raw_descriptor_index))
    covered_purposes: set[str] = set(raw_covered_purposes)
    # A source metric may support a canonical assessment purpose only when its
    # exact server-approved mapping explicitly grants that target. It does not
    # become raw evidence, a lifecycle requirement substitute, or an independent
    # corroborating source merely because it has an approved mapping.
    for record in metric_records:
        descriptor = _descriptor(record, "source_native_metric_descriptor", "source_native_descriptor")
        covered_purposes.update(
            _semantic_key(value) for value in (descriptor.get("approved_requirement_targets") or ())
            if _semantic_key(value)
        )

    purpose_coverage = (
        min(1.0, len(purposes & covered_purposes) / len(purposes))
        if purposes else None
    )
    # Core raw-evidence quality dimensions use eligible raw records only. Source
    # metrics earn their own separate, positive-only analytical contribution;
    # they cannot inflate raw evidence depth, provenance, source diversity or
    # integrity simply by being repeated or by sharing a source with raw records.
    depth_units = _effective_depth_units(raw_records, claim_type, raw_descriptor_index)
    depth_ratio = (
        math.log1p(depth_units) / math.log1p(EVIDENCE_DEPTH_SATURATION)
        if raw_records else 0.0
    )
    provenance_ratio = _provenance_integrity_ratio(raw_records, claim_type, raw_descriptor_index)
    scope_temporal_ratio = _scope_temporal_ratio(raw_records, raw_descriptor_index)

    source_diversity = _source_diversity_contribution(raw_records, raw_descriptor_index)
    consistency_ratio = _consistency_ratio(context, raw_records)

    dimension_values: dict[str, float | None] = {
        "canonical_purpose_coverage": purpose_coverage,
        "eligible_evidence_depth": depth_ratio if raw_records else 0.0,
        "provenance_and_integrity": provenance_ratio if raw_records else 0.0,
        "scope_and_temporal_validity": scope_temporal_ratio if raw_records else 0.0,
        "consistency_and_reconciliation": consistency_ratio,
    }
    applicable = [
        (name, dimension_values[name], weight)
        for name, weight in _CORE_WEIGHTS
        if dimension_values[name] is not None
    ]
    denominator = sum(weight for _, _, weight in applicable)
    if not raw_records or denominator <= 0:
        raw_core_score = 0.0
    else:
        weighted_ratio = sum(float(value) * weight for _, value, weight in applicable) / denominator
        raw_core_score = round(max(0.0, min(MAXIMUM, weighted_ratio * MAXIMUM)), 2)

    # Source count is intentionally diagnostic only. An institution is not
    # rewarded merely for using more systems, nor penalized for one integrated
    # platform. Corroboration needs explicit independent evidence relationships.
    pre_metric_score = round(max(0.0, min(MAXIMUM, raw_core_score)), 2)
    metric_bonus = float(metrics_result.get("bonus_points") or 0.0)
    earned_points = round(max(0.0, min(MAXIMUM, pre_metric_score + metric_bonus)), 2)
    # Core dimension points reconcile to the raw evidence score. Positive-only
    # diversity and source-metric supplements are reported separately.
    point_scale = (MAXIMUM / denominator) if denominator > 0 else 0.0
    dimension_points = {
        name: round((float(value) * weight * point_scale), 2)
        for name, value, weight in applicable
    }
    dimensions = {
        name: round(float(value), 4)
        for name, value in dimension_values.items()
        if value is not None
    }
    not_applicable = [name for name, value in dimension_values.items() if value is None]

    primary, supporting, corroborating, cross_pillar = _legacy_requirement_groups(requirements)
    profile_metadata = _read(_read(context, "evidence_profile"), "metadata", default={}) or {}
    evidence_inventory = profile_metadata.get("v2_evidence_inventory", {}) if isinstance(profile_metadata, Mapping) else {}
    explicit_independent_source_count = (
        evidence_inventory.get("independent_source_count")
        if isinstance(evidence_inventory, Mapping) else None
    )
    if explicit_independent_source_count is None and isinstance(profile_metadata, Mapping):
        explicit_independent_source_count = profile_metadata.get("independent_source_count")
    try:
        explicit_independent_source_count = int(explicit_independent_source_count or 0)
    except (TypeError, ValueError):
        explicit_independent_source_count = 0
    institutional_purposes = {
        _semantic_key(req.get("evidence_type") or req.get("type"))
        for req in requirements if _upper(req.get("origin")) == "INSTITUTIONAL_SUPPORT"
    }
    institutional_purposes.discard("")
    institutional_covered = institutional_purposes & covered_purposes
    observed_types = {
        _semantic_key(_read(record, "evidence_type", "type", default=""))
        for record in accepted_records
    }
    observed_types.discard("")
    traceable_count = sum(1 for record in raw_records if _source_identity(record, raw_descriptor_index))

    # Display compatibility aliases: these describe the new model and do not
    # recreate the old PRIMARY/REQUIRED-weighted calculation.
    dimensions_compat = dict(dimensions)
    if purpose_coverage is not None:
        dimensions_compat["semantic_evidence_coverage"] = round(purpose_coverage, 4)
    # Legacy display-only diagnostic. It is intentionally excluded from the
    # score dimensions and no longer acts as a mandatory-evidence gate.
    required_purposes = {
        _semantic_key(req.get("evidence_type") or req.get("type"))
        for req in requirements
        if _upper(req.get("role")) == "PRIMARY" or _upper(req.get("level")) == "REQUIRED"
    }
    required_purposes.discard("")
    dimensions_compat["required_evidence_coverage"] = (
        round(len(required_purposes & raw_covered_purposes) / len(required_purposes), 4)
        if required_purposes else None
    )
    dimensions_compat["source_traceability"] = round(provenance_ratio, 4) if raw_records else 0.0

    metrics_result["score_dimension"] = "APPROVED_SOURCE_METRIC_ANALYTICAL_CONTRIBUTION"
    metrics_result["semantic_boundary"] = "SOURCE_REPORTED_METRIC_IS_SUPPORTING_EVIDENCE_NOT_AUTOMATIC_PROOF_OF_TRUTH"
    metrics_result["required_evidence_substitution"] = False

    return {
        "earned_points": earned_points,
        "raw_subscore": earned_points,
        "claim_type": claim_type,
        "scoring_profile": "UNIVERSAL_EVIDENCE_CONTRIBUTION_V1",
        "scoring_semantics": "SOURCE_NEUTRAL_QUALITY_ADJUSTED_EVIDENCE_CONTRIBUTION",
        "contribution_model_version": "TVS_UNIVERSAL_EVIDENCE_CONTRIBUTION_V1",
        "tier_scoring": False,
        "component_maximum": MAXIMUM,
        "dimensions": dimensions_compat,
        "dimension_points": dimension_points,
        "dimension_weights": {name: weight for name, weight in _CORE_WEIGHTS},
        "not_applicable_dimensions": not_applicable,
        "assessment_purposes": sorted(purposes),
        "covered_assessment_purposes": sorted(purposes & covered_purposes),
        # Kept as diagnostics for existing surfaces. They do not control points.
        "required_evidence_types": sorted(primary),
        "supporting_evidence_types": sorted(supporting),
        "corroborating_evidence_types": sorted(corroborating),
        "cross_pillar_evidence_types": sorted(cross_pillar),
        "institutional_supporting_evidence_types": sorted(institutional_purposes),
        "observed_institutional_supporting_evidence_types": sorted(institutional_purposes & covered_purposes),
        "eligible_institutional_supporting_evidence_types": sorted(institutional_covered),
        "institutional_supporting_coverage_ratio": (
            round(len(institutional_covered) / len(institutional_purposes), 4)
            if institutional_purposes else None
        ),
        "observed_evidence_types": sorted(observed_types),
        "observed_evidence_count": len(accepted_records),
        "eligible_raw_evidence_count": len(raw_records),
        "eligible_source_metric_count": len(metric_records),
        "eligible_contribution_count": len(accepted_records),
        "source_traceable_count": traceable_count,
        "base_score_traceability_population_count": len(raw_records),
        "source_metric_records_excluded_from_base_traceability_denominator": len(metric_records),
        "raw_core_score": raw_core_score,
        "source_diversity_contribution": source_diversity,
        "pre_source_metric_bonus_score": pre_metric_score,
        "source_metric_contribution": metrics_result,
        # This preserves the separately governed upstream independence
        # diagnostic for existing consumers. It is not computed from a simple
        # distinct-source count and does not add or subtract TVS Evidence points.
        "independent_source_count": explicit_independent_source_count,
        "observed_source_system_count": source_diversity["observed_raw_evidence_source_count"],
        "source_independence_diagnostic_only": True,
        "legacy_requirement_role_weights_used": False,
        "legacy_required_coverage_is_diagnostic_only": True,
        "native_source_name_allowlists_used": False,
        "metric_absence_penalty": 0.0,
        "interpretation": (
            "TVS uses one source-neutral evidence contribution model across claim types. "
            "Eligible raw evidence contributes through canonical purpose coverage, evidence depth, "
            "provenance/integrity, and scope/temporal validity. Source count is diagnostic only: institutions "
            "are neither rewarded for operating more systems nor penalized for a single integrated system. "
            "Corroboration requires explicit evidence of independent support. "
            "Contract roles are descriptive and do not create mandatory artefact gates or role-specific weights. "
            "Approved claim-applicable source metrics add "
            "a positive-only analytical contribution, grouped by canonical metric identity or a neutral "
            "dimension bucket; native source field names are never scoring identities."
        ),
    }


__all__ = [
    "MAXIMUM",
    "METRIC_CONTRIBUTION_CAP",
    "score_claim_evidence",
]
