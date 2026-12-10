from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

from .models import CanonicalTrustIntelligenceState, TICanonicalSnapshot

SUBDOMAIN_ID = "TI-03"
SUBDOMAIN_NAME = "Trust Composition & Pillar Drivers"
OWNER = "TRUST_INTELLIGENCE"
COMPOSITION_CONTRACT_VERSION = "TI-ELITE-V2-TI03-2.0"

LAYER_MAP: dict[str, tuple[str, ...]] = {
    "FOUNDATIONAL_TRUST": ("IDENTITY", "INFRASTRUCTURE", "FINANCIAL"),
    "OPERATIONAL_TRUST": ("TRADING", "RISK", "GOVERNANCE"),
    "VERIFICATION_TRUST": ("DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY"),
    "MARKET_TRUST": ("COMPLIANCE", "REPUTATION"),
}

POSTURE_RANK = {
    "INSUFFICIENT": -1,
    "DEVELOPING": 1,
    "LIMITED": 2,
    "SUPPORTED": 3,
    "ESTABLISHED": 4,
}

DRIVER_CLASSES = (
    "BINDING",
    "SUPPORTING",
    "DEVELOPING",
    "COUNTERVAILING",
    "INSUFFICIENT",
)


def _unique(values: Sequence[Any]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        token = str(value or "").strip()
        if token and token not in seen:
            seen.add(token)
            result.append(token)
    return tuple(result)


def _norm(value: Any) -> str:
    return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")


def layer_for_pillar(pillar: str) -> str | None:
    normalized = _norm(pillar)
    for layer, members in LAYER_MAP.items():
        if normalized in members:
            return layer
    return None


_PILLAR_PROVENANCE_FIELDS = (
    "source_system",
    "owner",
    "verification_owner",
    "analytics_owner",
    "temporal_owner",
    "claim_state_owner",
    "source_reference",
    "source_record_id",
    "requirement_id",
    "requirement_label",
    "last_successful_refresh",
    "freshness_policy",
    "methodology_version",
    "methodology_source",
    "source_observation_at",
    "source_observed_at",
    "source_reported_at",
    "source_observation_timestamp_basis",
    "source_timestamp_basis",
)


def _safe_pillar_provenance(value: Any) -> dict[str, Any]:
    """Return a bounded, allow-listed provenance projection.

    The TI-03 contract does not receive a distinct source measurement timestamp
    on every pillar. Only explicitly named source-observation fields are passed
    through; `observed_at`, `verified_at`, and snapshot generation are never
    substituted for one another.
    """
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, Any] = {}
    for key in _PILLAR_PROVENANCE_FIELDS:
        item = value.get(key)
        if item is None or isinstance(item, (Mapping, list, tuple, set)):
            continue
        if isinstance(item, (str, int, float, bool)):
            result[key] = item
        elif hasattr(item, "isoformat"):
            result[key] = item.isoformat()
    return result


def _pillar_record(pillar: Any) -> dict[str, Any]:
    intelligence = getattr(pillar, "intelligence", {}) or {}
    analytics = intelligence.get("analytics", {}) if isinstance(intelligence, Mapping) else {}
    if not isinstance(analytics, Mapping):
        analytics = {}
    owners = _unique(analytics.get("owners") or ())
    verification = intelligence.get("verification", {}) if isinstance(intelligence, Mapping) else {}
    if not isinstance(verification, Mapping):
        verification = {}
    provenance = _safe_pillar_provenance(getattr(pillar, "provenance", {}))
    source_observation_basis = (
        provenance.get("source_observation_timestamp_basis")
        or provenance.get("source_timestamp_basis")
        or "NOT_SUPPLIED"
    )
    source_observation_at = (
        provenance.get("source_observation_at")
        or provenance.get("source_observed_at")
        or provenance.get("source_reported_at")
    ) if source_observation_basis != "NOT_SUPPLIED" else None
    return {
        "pillar": getattr(pillar, "pillar", None),
        "lifecycle": getattr(pillar, "lifecycle", None),
        "posture": getattr(pillar, "pillar_posture", None),
        "verification_state": getattr(pillar, "verification_state", None),
        "verification_band": getattr(pillar, "verification_band", None),
        "snapshot_state": getattr(pillar, "snapshot_state", None),
        "dependency_health": getattr(pillar, "dependency_health", None),
        "analytics_available": bool(
            getattr(pillar, "analytics_materialized", False) or analytics.get("available")
        ),
        "analytics_signal_count": int(analytics.get("signal_count") or 0),
        "analytics_owners": owners,
        "certificate_id": getattr(pillar, "certificate_id", None),
        "verified_at": getattr(pillar, "verified_at", None),
        "verification_timestamp_basis": "TVS_VERIFIED_AT" if getattr(pillar, "verified_at", None) is not None else "NOT_SUPPLIED",
        "claim_id": getattr(pillar, "claim_id", None),
        "version_number": getattr(pillar, "version_number", None),
        "snapshot_id": getattr(pillar, "snapshot_id", None),
        "snapshot_generated_at": getattr(pillar, "snapshot_generated_at", None),
        "snapshot_timestamp_basis": "CANONICAL_PILLAR_SNAPSHOT_GENERATED_AT" if getattr(pillar, "snapshot_generated_at", None) is not None else "NOT_SUPPLIED",
        "source_observation_at": source_observation_at,
        "source_observation_timestamp_basis": source_observation_basis if source_observation_at is not None else "NOT_SUPPLIED",
        "source": getattr(pillar, "source", None),
        "provenance": provenance,
        "limitations": tuple(getattr(pillar, "limitations", ()) or ()),
        "verification_limitations": tuple(
            str(item)
            for item in (verification.get("limitations") or ())
            if str(item).strip()
        ),
    }


def _layer_projection(
    pillars: Sequence[Mapping[str, Any]],
    member_names: Sequence[str],
) -> dict[str, Any]:
    by_pillar = {_norm(item.get("pillar")): item for item in pillars}
    members = [by_pillar[_norm(name)] for name in member_names if _norm(name) in by_pillar]
    posture = Counter(str(item.get("posture") or "UNKNOWN") for item in members)
    verification = Counter(str(item.get("verification_state") or "UNKNOWN") for item in members)
    analytics_available = sum(bool(item.get("analytics_available")) for item in members)
    current = sum(_norm(item.get("snapshot_state")) == "CURRENT" for item in members)
    stale = sum(_norm(item.get("snapshot_state")) == "STALE" for item in members)
    missing = sum(_norm(item.get("snapshot_state")) in {"MISSING", "UNAVAILABLE"} for item in members)
    return {
        "lower_pillars": tuple(member_names),
        "present": len(members),
        "required": len(member_names),
        "current": current,
        "stale": stale,
        "missing": missing,
        "developing": posture.get("DEVELOPING", 0),
        "limited": posture.get("LIMITED", 0),
        "insufficient": posture.get("INSUFFICIENT", 0),
        "established": posture.get("ESTABLISHED", 0),
        "supported": posture.get("SUPPORTED", 0),
        "posture_distribution": dict(sorted(posture.items())),
        "verification_distribution": dict(sorted(verification.items())),
        "analytics_available": analytics_available,
        "analytics_unavailable": max(0, len(members) - analytics_available),
        "coverage_ratio": current / len(member_names) if member_names else None,
        "coverage_status": f"{current} / {len(member_names)} current" if member_names else "0 / 0 current",
        "pillar_records": tuple(members),
    }


def classify_driver_class(
    *,
    selected_state: str,
    pillar_posture: str,
) -> tuple[str, str, str, str]:
    posture = _norm(pillar_posture)
    selected = _norm(selected_state)
    if posture == "INSUFFICIENT":
        return "INSUFFICIENT", "UNRESOLVED", "The pillar is insufficient under the canonical institutional synthesis.", "INSUFFICIENT"
    if posture == "LIMITED":
        return "BINDING", "CONSTRAINS", "The pillar carries a limited or conditional posture that can constrain the institutional synthesis.", "LIMITED_CONSTRAINT"
    if posture in {"ESTABLISHED", "SUPPORTED"}:
        pillar_rank = POSTURE_RANK.get(posture, 0)
        selected_rank = POSTURE_RANK.get(selected, 0)
        if pillar_rank > selected_rank:
            return "SUPPORTING", "SUPPORTS", "The pillar posture is stronger than the selected institutional state and therefore provides supporting composition context.", "SUPPORTING_POSTURE"
        if pillar_rank < selected_rank:
            return "COUNTERVAILING", "COUNTERVAILS", "The pillar posture is weaker than the selected institutional state and therefore represents countervailing composition context.", "COUNTERVAILING_POSTURE"
        return "SUPPORTING", "SUPPORTS", "The pillar is established or supported within the institutional composition.", "SUPPORTED_POSTURE"
    return "DEVELOPING", "EMERGING", "The pillar remains developing and is represented as composition context rather than inferred causality.", "DEVELOPING_POSTURE"


def _materiality(driver_class: str, condition_type: str) -> str:
    if driver_class == "BINDING":
        return "HIGH"
    if driver_class == "INSUFFICIENT":
        return "CRITICAL"
    if condition_type == "COUNTERVAILING_POSTURE":
        return "MODERATE"
    if driver_class == "SUPPORTING":
        return "MODERATE"
    return "CONTEXTUAL"


def _evidence_chain(
    record: Mapping[str, Any],
    *,
    driver_class: str,
    condition_type: str,
    state: CanonicalTrustIntelligenceState,
    snapshot: TICanonicalSnapshot | None,
) -> dict[str, Any]:
    pillar_snapshot_id = record.get("snapshot_id")
    ti_snapshot_id = snapshot.state_id if snapshot else None
    provenance = _safe_pillar_provenance(record.get("provenance"))
    return {
        "pillar": record.get("pillar"),
        "pillar_posture": record.get("posture"),
        "claim_id": record.get("claim_id"),
        "version_number": record.get("version_number"),
        "snapshot": {
            "id": pillar_snapshot_id,
            "generated_at": record.get("snapshot_generated_at"),
            "timestamp_basis": record.get("snapshot_timestamp_basis") or "NOT_SUPPLIED",
        },
        "trust_intelligence_snapshot": {
            "id": ti_snapshot_id,
            "generated_at": snapshot.generated_at if snapshot else None,
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot and snapshot.generated_at is not None else "NOT_SUPPLIED",
            "contract_version": getattr(snapshot, "snapshot_contract_version", None) if snapshot else None,
        },
        "source_observation": {
            "timestamp": record.get("source_observation_at"),
            "timestamp_basis": record.get("source_observation_timestamp_basis") or "NOT_SUPPLIED",
            "status": "SUPPLIED" if record.get("source_observation_at") is not None else "NOT_SUPPLIED",
        },
        "source": {
            "system": provenance.get("source_system") or record.get("source") or "TRUST_INTELLIGENCE",
            "owner": provenance.get("owner") or OWNER,
            "reference": provenance.get("source_reference"),
            "record_id": provenance.get("source_record_id"),
        },
        "verification": {
            "owner": provenance.get("verification_owner") or "TVS",
            "state": record.get("verification_state"),
            "band": record.get("verification_band"),
            "certificate_id": record.get("certificate_id"),
            "verified_at": record.get("verified_at"),
            "verified_at_timestamp_basis": record.get("verification_timestamp_basis") or "NOT_SUPPLIED",
            "limitations": record.get("verification_limitations") or (),
        },
        "observed_condition": {
            "posture": record.get("posture"),
            "snapshot_state": record.get("snapshot_state"),
            "dependency_health": record.get("dependency_health"),
            "limitations": record.get("limitations") or (),
        },
        "classification": {
            "driver_class": driver_class,
            "condition_type": condition_type,
            "selection_rule": state.state_determination.rule_name,
            "selection_rule_code": state.state_determination.rule_code,
            "selection_rule_version": state.state_determination.rule_version,
            "methodology_version": state.methodology_version,
        },
        "institutional_state": state.current_state,
    }


def _lineage_status(record: Mapping[str, Any]) -> str:
    if record.get("claim_id") is not None and record.get("version_number") is not None:
        return "CLAIM_LINKED"
    if record.get("snapshot_id") is not None:
        return "DIRECT_CANONICAL_OBSERVATION"
    return "LINEAGE_UNAVAILABLE"


def _materiality_basis(driver_class: str) -> str:
    return {
        "BINDING": "Directly participates in the governed institutional-state constraint mechanism.",
        "SUPPORTING": "Materially strengthens or corroborates the composition without selecting the state.",
        "COUNTERVAILING": "Materially moves opposite the dominant posture without overriding the state-selection rule.",
        "INSUFFICIENT": "Potentially determination-critical because the canonical basis is unresolved or insufficient.",
        "DEVELOPING": "Meaningful composition context without direct state-selection force.",
    }.get(driver_class, "Materiality basis not established.")


def _driver_records(
    state: CanonicalTrustIntelligenceState,
    pillar_records: Sequence[Mapping[str, Any]],
    snapshot: TICanonicalSnapshot | None,
) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for record in pillar_records:
        posture = _norm(record.get("posture"))
        if not posture:
            continue
        driver_class, direction, interpretation, condition_type = classify_driver_class(
            selected_state=state.current_state,
            pillar_posture=posture,
        )
        layer = layer_for_pillar(str(record.get("pillar") or ""))
        evidence = _evidence_chain(
            record,
            driver_class=driver_class,
            condition_type=condition_type,
            state=state,
            snapshot=snapshot,
        )
        materiality = _materiality(driver_class, condition_type)
        rows.append(
            {
                "driver_id": f"TI03-DRIVER-{_norm(record.get('pillar'))}",
                "pillar": record.get("pillar"),
                "layer": layer,
                "claim_id": record.get("claim_id"),
                "version_number": record.get("version_number"),
                "snapshot_id": record.get("snapshot_id"),
                "snapshot_generated_at": record.get("snapshot_generated_at"),
                "snapshot_timestamp_basis": record.get("snapshot_timestamp_basis") or "NOT_SUPPLIED",
                "source_observation_at": record.get("source_observation_at"),
                "source_observation_timestamp_basis": record.get("source_observation_timestamp_basis") or "NOT_SUPPLIED",
                "source_reference": (record.get("provenance") or {}).get("source_reference") if isinstance(record.get("provenance"), Mapping) else None,
                "source_record_id": (record.get("provenance") or {}).get("source_record_id") if isinstance(record.get("provenance"), Mapping) else None,
                "verification_state": record.get("verification_state"),
                "verification_band": record.get("verification_band"),
                "certificate_id": record.get("certificate_id"),
                "verified_at": record.get("verified_at"),
                "verification_timestamp_basis": record.get("verification_timestamp_basis") or "NOT_SUPPLIED",
                "source_system": (
                    (record.get("provenance") or {}).get("source_system")
                    if isinstance(record.get("provenance"), Mapping) else None
                ) or record.get("source") or "TRUST_INTELLIGENCE",
                "source_owner": (
                    (record.get("provenance") or {}).get("owner")
                    if isinstance(record.get("provenance"), Mapping) else None
                ) or OWNER,
                "verification_owner": (
                    (record.get("provenance") or {}).get("verification_owner")
                    if isinstance(record.get("provenance"), Mapping) else None
                ) or "TVS",
                "state": posture,
                "driver_class": driver_class,
                "condition_type": condition_type,
                "direction": direction,
                "persistence": "CURRENT_OBSERVATION_ONLY",
                "persistence_established": False,
                "freshness": record.get("snapshot_state") or "UNKNOWN",
                "dependency_health": record.get("dependency_health") or "UNKNOWN",
                "materiality": materiality,
                "materiality_basis": _materiality_basis(driver_class),
                "lineage_status": _lineage_status(record),
                "evidence_basis_label": (
                    "Claim-linked canonical observation"
                    if _lineage_status(record) == "CLAIM_LINKED"
                    else "Direct canonical pillar observation"
                    if _lineage_status(record) == "DIRECT_CANONICAL_OBSERVATION"
                    else "Canonical lineage is not retained in this projection"
                ),
                "persistence_basis": "Persistence is not established because retained driver history is unavailable." if not record.get("driver_history") else "Persistence supported by retained canonical driver history.",
                "evidence_basis": evidence,
                "classification_interpretation": interpretation,
                "why_it_matters": (
                    f"{record.get('pillar')} is classified as {driver_class.lower()} composition context under the canonical institutional state methodology."
                ),
                "institutional_implication": (
                    "This condition is part of the current institutional composition; only binding conditions are treated as state-selection constraints."
                    if driver_class != "BINDING"
                    else "This condition is capable of constraining the institutional posture under the canonical state-selection rule."
                ),
                "what_it_does_not_establish": (
                    "The classification does not establish an unsupported causal or predictive relationship."
                ),
                "source": "TRUST_INTELLIGENCE",
                "owner": OWNER,
            }
        )
    return tuple(rows)


def _trace_record(record: Mapping[str, Any], driver: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Small, inspectable trace row with exact lineage and no inferred clocks."""
    provenance = _safe_pillar_provenance(record.get("provenance"))
    driver = driver or {}
    return {
        "pillar": record.get("pillar"),
        "lifecycle": record.get("lifecycle"),
        "pillar_posture": record.get("posture"),
        "driver_class": driver.get("driver_class"),
        "direction": driver.get("direction"),
        "materiality": driver.get("materiality"),
        "claim_id": record.get("claim_id"),
        "version_number": record.get("version_number"),
        "snapshot_id": record.get("snapshot_id"),
        "snapshot_generated_at": record.get("snapshot_generated_at"),
        "snapshot_timestamp_basis": record.get("snapshot_timestamp_basis") or "NOT_SUPPLIED",
        "source_observation_at": record.get("source_observation_at"),
        "source_observation_timestamp_basis": record.get("source_observation_timestamp_basis") or "NOT_SUPPLIED",
        "source_system": record.get("source_system") or provenance.get("source_system") or record.get("source") or "TRUST_INTELLIGENCE",
        "source_owner": record.get("source_owner") or provenance.get("owner") or OWNER,
        "source_reference": record.get("source_reference") or provenance.get("source_reference"),
        "source_record_id": record.get("source_record_id") or provenance.get("source_record_id"),
        "verification_owner": record.get("verification_owner") or provenance.get("verification_owner") or "TVS",
        "verification_state": record.get("verification_state"),
        "verification_band": record.get("verification_band"),
        "certificate_id": record.get("certificate_id"),
        "verified_at": record.get("verified_at"),
        "verification_timestamp_basis": record.get("verification_timestamp_basis") or "NOT_SUPPLIED",
        "limitations": tuple(record.get("limitations") or ()),
        "verification_limitations": tuple(record.get("verification_limitations") or ()),
        "classification_basis": driver.get("condition_type"),
        "classification_interpretation": driver.get("classification_interpretation"),
    }


def _state_trace(
    state: CanonicalTrustIntelligenceState,
    drivers: Sequence[Mapping[str, Any]],
    pillar_records: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    determination = state.state_determination
    driver_by_pillar = {_norm(item.get("pillar")): item for item in drivers}
    binding = tuple(item for item in drivers if item.get("driver_class") == "BINDING")
    supporting = tuple(item for item in drivers if item.get("driver_class") == "SUPPORTING")
    countervailing = tuple(item for item in drivers if item.get("driver_class") == "COUNTERVAILING")
    insufficient = tuple(item for item in drivers if item.get("driver_class") == "INSUFFICIENT")
    developing = tuple(item for item in drivers if item.get("driver_class") == "DEVELOPING")
    classified_records = tuple(
        _trace_record(record, driver_by_pillar.get(_norm(record.get("pillar"))))
        for record in pillar_records
    )
    driver_records = tuple(
        _trace_record(
            {
                "pillar": item.get("pillar"),
                "lifecycle": None,
                "posture": item.get("state"),
                "claim_id": item.get("claim_id"),
                "version_number": item.get("version_number"),
                "snapshot_id": item.get("snapshot_id"),
                "snapshot_generated_at": item.get("snapshot_generated_at"),
                "snapshot_timestamp_basis": item.get("snapshot_timestamp_basis"),
                "source_observation_at": item.get("source_observation_at"),
                "source_observation_timestamp_basis": item.get("source_observation_timestamp_basis"),
                "source_reference": item.get("source_reference"),
                "source_record_id": item.get("source_record_id"),
                "source_system": item.get("source_system"),
                "source_owner": item.get("source_owner"),
                "verification_owner": item.get("verification_owner"),
                "verification_state": item.get("verification_state"),
                "verification_band": item.get("verification_band"),
                "certificate_id": item.get("certificate_id"),
                "verified_at": item.get("verified_at"),
                "verification_timestamp_basis": "TVS_VERIFIED_AT" if item.get("verified_at") is not None else "NOT_SUPPLIED",
                "source": item.get("source"),
            },
            item,
        )
        for item in drivers
    )
    trace_rule = {
        "name": determination.rule_name,
        "code": determination.rule_code,
        "version": determination.rule_version,
        "methodology_version": state.methodology_version,
        "priority_order": tuple(determination.priority_order),
    }
    stages = (
        {
            "stage": "PILLAR_OBSERVATIONS",
            "title": "Pillar observations",
            "status": "OBSERVED",
            "count": len(pillar_records),
            "count_label": "Retained canonical pillar records",
            "input_count": None,
            "output_count": len(pillar_records),
            "output_basis": "CANONICAL_TI_PILLAR_STATE_PROJECTION",
            "records": classified_records,
            "items": tuple(item.get("pillar") for item in pillar_records),
            "rule": trace_rule,
            "interpretation": "The canonical lower-pillar state set is the starting observation layer. Source observation time is shown only when explicitly supplied; pillar snapshot generation and TVS verification time remain separate.",
        },
        {
            "stage": "PILLAR_POSTURES",
            "title": "Pillar postures",
            "status": "CLASSIFIED",
            "count": len(pillar_records),
            "count_label": "Pillar posture classifications",
            "input_count": len(pillar_records),
            "output_count": len(pillar_records),
            "input_basis": "CANONICAL_TI_PILLAR_STATE_PROJECTION",
            "output_basis": "CANONICAL_PILLAR_POSTURE_FIELD",
            "distribution": dict(Counter(_norm(item.get("posture")) for item in pillar_records)),
            "records": classified_records,
            "rule": trace_rule,
            "interpretation": "Pillar postures are carried from the canonical Trust Intelligence pillar-state projection and are separate from TVS verification state and verification band.",
        },
        {
            "stage": "COMPOSITION_CLASSIFICATION",
            "title": "Composition classification",
            "status": "CLASSIFIED",
            "count": len(drivers),
            "count_label": "Driver classifications",
            "input_count": len(pillar_records),
            "output_count": len(drivers),
            "input_basis": "CANONICAL_PILLAR_POSTURES",
            "output_basis": "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION",
            "distribution": dict(Counter(str(item.get("driver_class")) for item in drivers)),
            "records": driver_records,
            "rule": trace_rule,
            "interpretation": "Driver classes are assigned using deterministic posture and state-selection semantics. They describe analytical role and do not create causal relationships.",
        },
        {
            "stage": "BINDING_CONSTRAINTS",
            "title": "Binding constraints",
            "status": "OBSERVED" if binding else "NONE",
            "count": len(binding),
            "count_label": "Binding driver records",
            "input_count": len(drivers),
            "output_count": len(binding),
            "pillars": tuple(item.get("pillar") for item in binding),
            "records": tuple(_trace_record({**item, "posture": item.get("state")}, item) for item in binding),
            "rule": trace_rule,
            "interpretation": "Binding conditions are the only composition relationships permitted to constrain the institutional state.",
        },
        {
            "stage": "SUPPORTING_CONDITIONS",
            "title": "Supporting conditions",
            "status": "OBSERVED" if supporting else "NONE",
            "count": len(supporting),
            "count_label": "Supporting driver records",
            "input_count": len(drivers),
            "output_count": len(supporting),
            "pillars": tuple(item.get("pillar") for item in supporting),
            "records": tuple(_trace_record({**item, "posture": item.get("state")}, item) for item in supporting),
            "rule": trace_rule,
            "interpretation": "Supporting conditions strengthen or corroborate the current composition without selecting the institutional state.",
        },
        {
            "stage": "COUNTERVAILING_CONDITIONS",
            "title": "Countervailing conditions",
            "status": "OBSERVED" if countervailing else "NONE",
            "count": len(countervailing),
            "count_label": "Countervailing driver records",
            "input_count": len(drivers),
            "output_count": len(countervailing),
            "pillars": tuple(item.get("pillar") for item in countervailing),
            "records": tuple(_trace_record({**item, "posture": item.get("state")}, item) for item in countervailing),
            "rule": trace_rule,
            "interpretation": "Countervailing conditions identify composition evidence that moves opposite the dominant posture.",
        },
        {
            "stage": "UNRESOLVED_CONDITIONS",
            "title": "Unresolved conditions",
            "status": "OBSERVED" if insufficient else "NONE",
            "count": len(insufficient),
            "count_label": "Insufficient or unresolved records",
            "input_count": len(drivers),
            "output_count": len(insufficient),
            "pillars": tuple(item.get("pillar") for item in insufficient),
            "developing_count": len(developing),
            "records": tuple(_trace_record({**item, "posture": item.get("state")}, item) for item in insufficient),
            "unresolved_reasons": tuple(
                {
                    "pillar": item.get("pillar"),
                    "limitations": tuple(item.get("evidence_basis", {}).get("observed_condition", {}).get("limitations", ())) if isinstance(item.get("evidence_basis"), Mapping) else (),
                    "verification_limitations": tuple(item.get("evidence_basis", {}).get("verification", {}).get("limitations", ())) if isinstance(item.get("evidence_basis"), Mapping) else (),
                }
                for item in insufficient
            ),
            "rule": trace_rule,
            "interpretation": "Insufficient or unresolved conditions are retained without being converted into unsupported assumptions. Empty counts mean no driver met the canonical class criteria; they do not mean the pillar population is absent.",
        },
        {
            "stage": "STATE_DETERMINATION",
            "title": "Institutional state",
            "status": state.current_state,
            "count": 1,
            "count_label": "Selected institutional state",
            "input_count": len(drivers),
            "output_count": 1,
            "input_basis": "CANONICAL_DRIVER_CLASSIFICATIONS",
            "output_basis": "CANONICAL_TI_STATE_DETERMINATION",
            "selected_state": state.current_state,
            "selection_rule": determination.rule_name,
            "selection_rule_code": determination.rule_code,
            "rule_version": determination.rule_version,
            "basis": tuple(determination.selection_basis),
            "records": ({
                "selected_state": state.current_state,
                "selection_rule": determination.rule_name,
                "selection_rule_code": determination.rule_code,
                "rule_version": determination.rule_version,
                "methodology_version": state.methodology_version,
                "priority_order": tuple(determination.priority_order),
                "selection_basis": tuple(determination.selection_basis),
                "limiting_pillars": tuple(determination.limiting_pillars),
                "blocking_pillars": tuple(determination.blocking_pillars),
                "stale_pillars": tuple(determination.stale_pillars),
            },),
            "rule": trace_rule,
            "interpretation": determination.interpretation,
        },
    )
    return stages


def _composition_pressure(
    state: CanonicalTrustIntelligenceState,
    drivers: Sequence[Mapping[str, Any]],
    pillar_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    binding = tuple(item for item in drivers if item.get("driver_class") == "BINDING")
    supporting = tuple(item for item in drivers if item.get("driver_class") == "SUPPORTING")
    countervailing = tuple(item for item in drivers if item.get("driver_class") == "COUNTERVAILING")
    unresolved = tuple(item for item in drivers if item.get("driver_class") == "INSUFFICIENT")
    developing = tuple(item for item in drivers if item.get("driver_class") == "DEVELOPING")
    freshness = tuple(
        item for item in pillar_records if _norm(item.get("snapshot_state")) == "STALE"
    )
    dependency_pressure = tuple(
        item
        for item in pillar_records
        if _norm(item.get("dependency_health")) in {"STALE", "MISSING", "UNRESOLVED", "PROJECTION_ERROR"}
    )
    conflicting_signal = bool(binding and (supporting or countervailing))
    return {
        "binding_count": len(binding),
        "supporting_count": len(supporting),
        "countervailing_count": len(countervailing),
        "developing_count": len(developing),
        "unresolved_count": len(unresolved),
        "freshness_pressure_count": len(freshness),
        "dependency_pressure_count": len(dependency_pressure),
        "conflicting_signal_count": int(conflicting_signal),
        "binding_constraints": tuple(item.get("pillar") for item in binding),
        "supporting_conditions": tuple(item.get("pillar") for item in supporting),
        "countervailing_conditions": tuple(item.get("pillar") for item in countervailing),
        "unresolved_conditions": tuple(item.get("pillar") for item in unresolved),
        "freshness_pressure": tuple(item.get("pillar") for item in freshness),
        "dependency_pressure": tuple(item.get("pillar") for item in dependency_pressure),
        "dominant_constraint": binding[0].get("pillar") if binding else None,
        "coverage_pressure": tuple(
            item.get("pillar") for item in pillar_records
            if _norm(item.get("snapshot_state")) in {"MISSING", "UNAVAILABLE", "PROJECTION_ERROR", "UNRESOLVED"}
        ),
        "selection_mechanism": state.state_determination.rule_name,
        "selection_rule_code": state.state_determination.rule_code,
        "condition_explanations": {
            "binding": (
                "A binding condition is explicitly permitted by the canonical state-selection methodology to constrain the institutional posture."
                if binding else "No pillar currently satisfies the governed criteria for a binding condition."
            ),
            "supporting": (
                "No supporting condition is currently classified because no pillar is presently in the established or supported posture relative to the selected institutional state."
                if not supporting else "Supporting conditions strengthen or corroborate the current composition without selecting the institutional state."
            ),
            "countervailing": (
                "No countervailing condition is currently classified because no canonical pillar observation meets the deterministic countervailing criteria."
                if not countervailing else "Countervailing conditions identify canonical context that moves opposite the dominant posture."
            ),
            "unresolved": (
                "No unresolved condition is currently classified because no required lower-pillar observation is INSUFFICIENT or unresolved in the canonical projection."
                if not unresolved else "Unresolved conditions remain indeterminate and are not converted into unsupported assumptions."
            ),
        },
        "transition_pressure": {
            "current_state": state.current_state,
            "binding_constraints_present": bool(binding),
            "re_evaluation_required_to_change": bool(binding or unresolved or freshness or dependency_pressure),
        },
    }


def _next_state_after_constraints_clear(state: CanonicalTrustIntelligenceState) -> str:
    current = _norm(state.current_state)
    determination = state.state_determination
    if current == "LIMITED":
        if determination.developing_pillars:
            return "DEVELOPING"
        if len(determination.established_pillars) == determination.evaluated_pillar_count:
            return "ESTABLISHED"
        return "SUPPORTED"
    if current == "DEVELOPING":
        if determination.supported_pillars:
            return "SUPPORTED"
        if determination.established_pillars and len(determination.established_pillars) == determination.evaluated_pillar_count:
            return "ESTABLISHED"
        return "SUPPORTED"
    return current


def _what_would_change_state(
    state: CanonicalTrustIntelligenceState,
    drivers: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    binding = tuple(item for item in drivers if item.get("driver_class") == "BINDING")
    unresolved = tuple(item for item in drivers if item.get("driver_class") == "INSUFFICIENT")
    stale = tuple(item for item in state.pillar_states if _norm(getattr(item, "snapshot_state", None)) == "STALE")
    blocking = tuple(item for item in state.pillar_states if _norm(getattr(item, "pillar_posture", None)) == "INSUFFICIENT")
    conditions: list[str] = []
    for item in binding:
        conditions.append(f"{item.get('pillar')} must move out of LIMITED/conditional posture or the binding condition must otherwise be cleared by the canonical state methodology.")
    for item in stale:
        conditions.append(f"{getattr(item, 'pillar', 'Pillar')} must have a current governed snapshot.")
    for item in blocking:
        conditions.append(f"{getattr(item, 'pillar', 'Pillar')} must no longer be INSUFFICIENT under the canonical state methodology.")
    if not conditions:
        conditions.append("A new canonical pillar observation or state-selection condition must materially change the current synthesis.")
    return {
        "current_state": state.current_state,
        "binding_conditions": tuple(item.get("pillar") for item in binding),
        "required_conditions": tuple(conditions),
        "next_state_candidate": _next_state_after_constraints_clear(state),
        "resulting_posture_if_re_evaluated": _next_state_after_constraints_clear(state),
        "transition_basis": "Deterministic consequence of clearing the current binding/state-blocking conditions; not a forecast.",
        "transition_semantics": "CONDITIONAL_RULE_CONSEQUENCE_NOT_FORECAST",
        "selection_rule": state.state_determination.rule_name,
        "selection_rule_code": state.state_determination.rule_code,
        "selection_rule_version": state.state_determination.rule_version,
        "methodology_version": state.methodology_version,
        "predictive": False,
        "requires_canonical_re_evaluation": True,
        "consequence": "A qualifying canonical change would trigger institutional-state re-evaluation; this section does not predict when that change will occur.",
    }


def project(
    state: CanonicalTrustIntelligenceState,
    composition: Mapping[str, Any],
    drivers: Mapping[str, Any] | Sequence[str],
    *,
    snapshot: TICanonicalSnapshot | None = None,
    graphs: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    pillar_records = tuple(_pillar_record(pillar) for pillar in state.pillar_states)
    pillar_to_layer = {pillar: layer for layer, pillars in LAYER_MAP.items() for pillar in pillars}
    layers = {
        layer: _layer_projection(pillar_records, member_names)
        for layer, member_names in LAYER_MAP.items()
    }
    posture_distribution = composition.get("posture_distribution", {}) if isinstance(composition, Mapping) else {}
    verification_distribution = dict(sorted(Counter(
        str(item.get("verification_state") or "UNKNOWN") for item in pillar_records
    ).items()))
    analytics_available_count = sum(bool(item.get("analytics_available")) for item in pillar_records)
    owner_distribution = Counter(
        owner
        for item in pillar_records
        for owner in item.get("analytics_owners") or ()
    )
    current_count = sum(_norm(item.get("snapshot_state")) == "CURRENT" for item in pillar_records)
    stale_count = sum(_norm(item.get("snapshot_state")) == "STALE" for item in pillar_records)
    missing_count = sum(_norm(item.get("snapshot_state")) in {"MISSING", "UNAVAILABLE"} for item in pillar_records)
    coverage_profile = {
        "required": len(state.pillar_states),
        "current": current_count,
        "stale": stale_count,
        "missing": missing_count,
        "coverage_ratio": current_count / len(state.pillar_states) if state.pillar_states else None,
    }
    analytical_composition = {
        "available": analytics_available_count,
        "unavailable": max(0, len(pillar_records) - analytics_available_count),
        "owner_distribution": dict(sorted(owner_distribution.items())),
        "pillars": tuple(
            {
                "pillar": item["pillar"],
                "layer": pillar_to_layer.get(str(item.get("pillar")), "UNASSIGNED"),
                "available": bool(item["analytics_available"]),
                "owners": tuple(item.get("analytics_owners") or ()),
                "signal_count": item.get("analytics_signal_count", 0),
            }
            for item in pillar_records
        ),
    }
    matrix = tuple(
        {
            **item,
            "layer": pillar_to_layer.get(str(item.get("pillar")), "UNASSIGNED"),
        }
        for item in pillar_records
    )
    driver_register = _driver_records(state, pillar_records, snapshot)
    driver_distribution = Counter(str(item.get("driver_class")) for item in driver_register)
    state_trace = _state_trace(state, driver_register, pillar_records)
    pressure = _composition_pressure(state, driver_register, pillar_records)
    what_changes = _what_would_change_state(state, driver_register)
    layer_driver_distribution: dict[str, dict[str, int]] = {}
    for layer in LAYER_MAP:
        layer_records = [item for item in driver_register if item.get("layer") == layer]
        counts = Counter(str(item.get("driver_class")) for item in layer_records)
        layer_driver_distribution[layer] = {name: counts.get(name, 0) for name in DRIVER_CLASSES}
    verification_by_layer: dict[str, dict[str, int]] = {}
    for layer, members in layers.items():
        verification_by_layer[layer] = dict(members.get("verification_distribution") or {})
    analytics_by_layer: dict[str, dict[str, Any]] = {}
    for layer, members in layers.items():
        analytics_by_layer[layer] = {
            "available": members.get("analytics_available", 0),
            "required": members.get("required", 0),
            "owners": tuple(sorted({
                owner
                for item in members.get("pillar_records") or ()
                for owner in item.get("analytics_owners") or ()
            })),
        }
    structural_layers = []
    for layer, member_names in LAYER_MAP.items():
        structural_layers.append({
            "layer": layer,
            "members": tuple(
                {
                    "pillar": name,
                    "posture": next((item.get("posture") for item in pillar_records if _norm(item.get("pillar")) == _norm(name)), "UNOBSERVED"),
                    "driver_class": next((item.get("driver_class") for item in driver_register if _norm(item.get("pillar")) == _norm(name)), "UNRESOLVED"),
                }
                for name in member_names
            ),
        })
    rule_code = _norm(state.state_determination.rule_code)
    mechanism_label = {
        "LIMITING_CONSTRAINT": "Limiting-constraint determination",
        "BLOCKING_CONSTRAINT": "Blocking-constraint determination",
        "DEVELOPING_CONSTRAINT": "Developing-posture determination",
    }.get(rule_code, "Governed institutional-state determination")
    state_summary = {
        "current_state": state.current_state,
        "selection_mechanism": mechanism_label,
        "selection_mechanism_code": state.state_determination.rule_code,
        "selection_rule": state.state_determination.rule_code,
        "selection_rule_version": state.state_determination.rule_version,
        "binding_constraints": pressure["binding_count"],
        "binding_pillars": pressure["binding_constraints"],
        "supporting_conditions": pressure["supporting_count"],
        "supporting_pillars": pressure["supporting_conditions"],
        "countervailing_conditions": pressure["countervailing_count"],
        "countervailing_pillars": pressure["countervailing_conditions"],
        "unresolved_conditions": pressure["unresolved_count"],
        "unresolved_pillars": pressure["unresolved_conditions"],
        "freshness_pressure": pressure["freshness_pressure_count"],
        "dependency_pressure": pressure["dependency_pressure_count"],
        "interpretation": state.state_determination.interpretation,
        "condition_zero_reasons": dict(pressure.get("condition_explanations") or {}),
        "classification_notes": {
            "binding": "A binding condition is one that the canonical institutional-state methodology permits to constrain the selected posture.",
            "supporting": (
                "No supporting conditions are currently classified because no pillar is presently in the established or supported posture relative to the selected LIMITED state."
                if not pressure["supporting_count"]
                else "Supporting conditions strengthen or corroborate the current composition without selecting the institutional state."
            ),
            "countervailing": (
                "No countervailing conditions are currently classified by the deterministic posture comparison rule."
                if not pressure["countervailing_count"]
                else "Countervailing conditions identify canonical context moving opposite the dominant institutional posture."
            ),
            "unresolved": (
                "No unresolved conditions are currently classified because no lower pillar is INSUFFICIENT or otherwise unresolved under the canonical projection."
                if not pressure["unresolved_count"]
                else "Unresolved conditions are retained as indeterminate; they are not converted into negative truth claims."
            ),
        },
    }
    methodology = {
        "composition_model": "STATE_BASED_STRUCTURAL_COMPOSITION",
        "driver_model": "CONSTRAINT_AND_CONDITION_CLASSIFICATION",
        "state_selection_rule": state.state_determination.rule_name,
        "state_selection_rule_display": mechanism_label,
        "state_selection_rule_code": state.state_determination.rule_code,
        "state_selection_rule_version": state.state_determination.rule_version,
        "snapshot_id": snapshot.state_id if snapshot else None,
        "snapshot_contract_version": getattr(snapshot, "snapshot_contract_version", None) if snapshot else None,
        "snapshot_timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot is not None and snapshot.generated_at is not None else "NOT_SUPPLIED",
        "claim_id": getattr(snapshot, "claim_id", None) if snapshot else None,
        "version_number": getattr(snapshot, "version_number", None) if snapshot else None,
        "generated_at": getattr(snapshot, "generated_at", None) if snapshot else None,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "canonical_methodology_version": state.methodology_version,
        "canonical_lineage": {
            "claim_id": getattr(snapshot, "claim_id", None) if snapshot else None,
            "version_number": getattr(snapshot, "version_number", None) if snapshot else None,
            "snapshot_id": snapshot.state_id if snapshot else None,
            "snapshot_contract_version": getattr(snapshot, "snapshot_contract_version", None) if snapshot else None,
            "snapshot_generated_at": getattr(snapshot, "generated_at", None) if snapshot else None,
            "snapshot_timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot is not None and snapshot.generated_at is not None else "NOT_SUPPLIED",
            "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
            "methodology_version": state.methodology_version,
        },
        "truth_owners": {"composition": OWNER, "verification": "TVS", "analytics": "DAS", "performance": "TPS", "temporal": "TEMPORAL_TRUST"},
        "numeric_contribution": False,
        "browser_scoring": False,
        "persistence_limit": "Pillar-level driver persistence is not established unless retained canonical history exists.",
        "ui_methodology_name": "Institutional composition and driver methodology",
        "ui_methodology_version": "1.0",
        "boundary": "Composition explains governed conditions and relationships; it does not create a universal trust score or investment recommendation.",
        "state_selection_priority_order": tuple(state.state_determination.priority_order),
        "classification_rules": {
            "binding": "LIMITED pillar posture under the canonical state-selection constraint rule.",
            "supporting": "ESTABLISHED or SUPPORTED pillar posture relative to a weaker selected institutional state.",
            "developing": "DEVELOPING pillar posture represented as composition context, not inferred causality.",
            "countervailing": "Canonical posture evidence weaker than the selected state where the deterministic posture comparison rule classifies it as countervailing.",
            "insufficient": "INSUFFICIENT pillar posture or unresolved canonical basis retained without unsupported assumptions.",
        },
        "data_scope": {
            "pillar_observations": len(pillar_records),
            "driver_observations": len(driver_register),
            "retained_driver_history": False,
            "numeric_contribution": False,
            "browser_state_scoring": False,
        },
    }

    classification_guide = {
        "posture_states": {
            "ESTABLISHED": "A governed pillar state that is established on the canonical evidence and verification basis.",
            "SUPPORTED": "A governed pillar state that is sufficiently supported but not classified as fully established.",
            "DEVELOPING": "A meaningful pillar state that is not yet sufficiently established or supported for a stronger posture.",
            "LIMITED": "A constrained or conditional pillar state that can limit institutional reliance when the methodology gives it precedence.",
            "INSUFFICIENT": "The canonical basis is insufficient or unresolved for a reliable pillar determination.",
        },
        "driver_classes": {
            "BINDING": "A condition explicitly permitted by the state methodology to constrain the selected institutional posture.",
            "SUPPORTING": "A condition that strengthens or corroborates the composition without selecting the institutional state.",
            "DEVELOPING": "A developing pillar condition shown as composition context, not inferred causality.",
            "COUNTERVAILING": "A canonical condition that moves opposite the dominant institutional posture.",
            "INSUFFICIENT": "An unresolved or insufficient condition retained without unsupported assumptions.",
        },
        "directions": {
            "CONSTRAINS": "The condition can constrain the institutional posture under the selected rule.",
            "SUPPORTS": "The condition provides supporting composition context.",
            "EMERGING": "The condition remains developing composition context.",
            "COUNTERVAILS": "The condition moves opposite the dominant posture.",
            "UNRESOLVED": "The condition cannot be reliably determined from the canonical basis.",
        },
        "materiality": {
            "CRITICAL": "An unresolved condition with potentially fundamental determination implications.",
            "HIGH": "A condition capable of materially constraining the institutional posture.",
            "MODERATE": "A condition materially relevant to the composition but not the primary state-selection constraint.",
            "CONTEXTUAL": "A meaningful composition observation without direct state-selection force.",
        },
        "persistence": {
            "CURRENT_OBSERVATION_ONLY": "Persistence is not established because retained historical driver observations are not available.",
            "PERSISTENT": "A condition remains supported across retained canonical observations when that history is explicitly available.",
        },
    }

    legacy_drivers = dict(drivers) if isinstance(drivers, Mapping) else {"all": tuple(str(item) for item in drivers)}
    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "contract_version": COMPOSITION_CONTRACT_VERSION,
        "state_summary": state_summary,
        "state_determination_trace": state_trace,
        "driver_register": driver_register,
        "driver_distribution": dict(driver_distribution),
        "driver_classes": DRIVER_CLASSES,
        "binding_supporting_countervailing": {
            "binding": tuple(item for item in driver_register if item.get("driver_class") == "BINDING"),
            "supporting": tuple(item for item in driver_register if item.get("driver_class") == "SUPPORTING"),
            "countervailing": tuple(item for item in driver_register if item.get("driver_class") == "COUNTERVAILING"),
            "unresolved": tuple(item for item in driver_register if item.get("driver_class") == "INSUFFICIENT"),
        },
        "composition_pressure": pressure,
        "what_would_change_state": what_changes,
        "structural_composition": {
            "layers": tuple(structural_layers),
            "layer_count": len(LAYER_MAP),
            "pillar_member_count": len(pillar_records),
            "layer_driver_distribution": layer_driver_distribution,
            "verification_by_layer": verification_by_layer,
            "analytics_by_layer": analytics_by_layer,
        },
        "layers": layers,
        "layer_composition": layers,
        "pillar_matrix": matrix,
        "posture_distribution": dict(sorted(posture_distribution.items())),
        "verification_composition": {
            "distribution": verification_distribution,
            "by_layer": verification_by_layer,
            "pillars": tuple(
                {
                    "pillar": item["pillar"],
                    "state": item["verification_state"],
                    "band": item["verification_band"],
                    "certificate_id": item["certificate_id"],
                    "verified_at": item["verified_at"],
                    "limitations": item["verification_limitations"],
                }
                for item in pillar_records
            ),
        },
        "analytical_composition": analytical_composition,
        "coverage_profile": coverage_profile,
        "drivers": legacy_drivers,
        "driver_analysis": {
            "selected_state": state.current_state,
            "selection_rule": state.state_determination.rule_code,
            "selection_basis": tuple(state.state_determination.selection_basis),
            "interpretation": state.state_determination.interpretation,
            "primary": tuple(
                item
                for item in driver_register
                if item.get("driver_class") in {"BINDING", "INSUFFICIENT"}
            ),
            "posture_factors": {
                "established": tuple(state.state_determination.established_pillars),
                "supported": tuple(state.state_determination.supported_pillars),
                "developing": tuple(state.state_determination.developing_pillars),
                "limiting": tuple(state.state_determination.limiting_pillars),
                "blocking": tuple(state.state_determination.blocking_pillars),
                "stale": tuple(state.state_determination.stale_pillars),
            },
            "driver_observation_count": len(driver_register),
        },
        "classification_guide": classification_guide,
        "graphs": {
            key: value
            for key, value in (graphs or {}).items()
            if key in {
                "trust_state_determination_trace_graph",
                "trust_driver_interaction_graph",
                "trust_layer_driver_heatmap",
                "trust_layer_composition_graph",
                "trust_verification_composition_graph",
                "trust_analytical_composition_graph",
            }
        },
        "methodology": methodology,
        "canonical_lineage": {
            "claim_id": methodology.get("claim_id"),
            "version_number": methodology.get("version_number"),
            "snapshot_id": methodology.get("snapshot_id"),
            "snapshot_contract_version": methodology.get("snapshot_contract_version"),
            "snapshot_generated_at": methodology.get("generated_at"),
            "snapshot_timestamp_basis": methodology.get("snapshot_timestamp_basis"),
            "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
            "methodology_version": state.methodology_version,
        },
        "composition_mode": "STATE_ONLY_NO_NUMERIC_CONTRIBUTION",
        "current_state": state.current_state,
        "limitations": tuple(state.limitations),
        "basis": "STATE_DETERMINATION_TRACE_AND_STRUCTURAL_COMPOSITION",
        "methodology_version": state.methodology_version,
        "synthesis_role": composition.get("synthesis_role", {}) if isinstance(composition, Mapping) else {},
    }
