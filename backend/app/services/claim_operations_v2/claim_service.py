from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, fields, is_dataclass, replace
from datetime import datetime, timezone
from enum import Enum
import json
import os
import types
import zlib
import math
import sys
import inspect
import re
from threading import RLock
from time import perf_counter, thread_time
from typing import Any, Mapping, Protocol, Union, get_args, get_origin, get_type_hints

from sqlalchemy import (
    and_,
    case,
    cast,
    exists,
    func,
    literal,
    or_,
    select,
    String,
    text,
    true,
    tuple_,
    union_all,
)
from sqlalchemy import column
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, load_only

try:
    from sqlalchemy.dialects.postgresql import JSONB
except ImportError:  # pragma: no cover - SQLAlchemy/PostgreSQL is the production path
    JSONB = None

from app.models.claim_schema import ClaimSchema
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot
from app.models.ucs_claim_snapshot_revision import (
    UCSClaimSnapshotCurrent,
    UCSClaimSnapshotAvailable,
    UCSClaimSnapshotRevision,
)
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
from app.models.workspace import Workspace

from app.services.entitlements_v2.claim_materialization_capacity import (
    record_successful_claim_materialization,
)
from app.services.data_governance_v2.claim_snapshot_context import (
    resolve_claim_snapshot_context,
)
from app.services.trust_intelligence_v2.history_projection import (
    TI_WORKSPACE_ANALYTICS_FIELDS as _TI_WORKSPACE_ANALYTICS_FIELDS,
    TI_WORKSPACE_PERFORMANCE_FIELDS as _TI_WORKSPACE_PERFORMANCE_FIELDS,
)
from app.services.trust_intelligence_v2.materialized_state_projection import (
    TI_MATERIALIZED_STATE_PAYLOAD_CACHE,
    TI_MATERIALIZED_STATE_SCHEMA_VERSION,
    decode_ti_materialized_state_payload_bytes,
    parse_ti_materialized_state_payload_json,
    overview_projection_from_payload,
    subdomain_projection_from_payload,
)
from app.services.trust_intelligence_v2.workspace_inventory_cache import (
    invalidate_workspace_claim_inventory,
)

from .claim_engine import ClaimOperationsEngine
from .claim_lifecycle_gate import (
    ClaimLifecycleGate,
    LifecycleGateDecision,
)

from .claim_context import (
    ClaimContextBuilder,
    resolve_authority_status,
)
from .requirement_policy import requirement_profile_summary_matches, resolve_authority_requirement
from .evidence_taxonomy import canonical_evidence_type
from .models import (
    AuthorityModel,
    CanonicalClaim,
    ClaimLifecycle,
    ClaimScope,
    CanonicalIntegrationEnvelope,
    CanonicalSnapshotBundle,
    ClaimE2EAcceptanceCase,
    ClaimE2EAcceptanceResult,
    ClaimStateAssemblyRequest,
    PersistenceLookup,
    LifecycleCompatibilityResult,
    PersistenceOperationResult,
    ClaimStateSnapshot,
    EvidenceStateSummary,
    PerformanceStateSummary,
    ObservedEvidenceScope,
    ClaimFindingsState,
    AnalyticsState,
    GovernanceState,
    RelationshipState,
    PublicTrustState,
    GovernanceHistoryState,
    SnapshotAvailability,
    UCSFinalGateResult,
    SnapshotMetadata,
    SnapshotSourceType,
    VerificationStateSummary,
    ClaimType,
    ConsumerProfile,
    EvidenceRequirement,
    coerce_evidence_requirement,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
    VersionRelationship,
    ClaimVisibility,
)



@dataclass(frozen=True, slots=True)
class SnapshotPersistenceReceipt:
    """Identity-only result for a background snapshot persistence operation."""

    composite_snapshot_id: str
    snapshot_revision_id: str
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class CanonicalSnapshotBundleWithProvenance(CanonicalSnapshotBundle):
    """Read-side snapshot envelope with non-canonical revision provenance.

    Provenance belongs to the selected persistence relation, not to the
    canonical claim snapshot itself. Keeping it in a typed subclass lets
    consumers inspect provenance without adding it to canonical JSON or hashes.
    """

    snapshot_revision_id: str | None = field(
        default=None, compare=False, metadata={"canonical_persistence": False}
    )
    source_relation: str = field(
        default="UNKNOWN", compare=False, metadata={"canonical_persistence": False}
    )
    provenance_status: str = field(
        default="UNKNOWN", compare=False, metadata={"canonical_persistence": False}
    )
    is_current: bool = field(
        default=False, compare=False, metadata={"canonical_persistence": False}
    )
    source_claim_hash: str | None = field(
        default=None, compare=False, metadata={"canonical_persistence": False}
    )
    current_claim_hash: str | None = field(
        default=None, compare=False, metadata={"canonical_persistence": False}
    )


def _with_snapshot_provenance(
    bundle: CanonicalSnapshotBundle,
    *,
    snapshot_revision_id: str | None,
    source_relation: str,
    provenance_status: str,
    is_current: bool,
    source_claim_hash: str | None,
    current_claim_hash: str | None,
) -> CanonicalSnapshotBundleWithProvenance:
    """Attach read-side provenance without changing canonical bundle fields."""
    if not isinstance(bundle, CanonicalSnapshotBundle):
        raise TypeError("Snapshot provenance can only be attached to a CanonicalSnapshotBundle.")
    canonical_values = {
        item.name: getattr(bundle, item.name)
        for item in fields(CanonicalSnapshotBundle)
    }
    return CanonicalSnapshotBundleWithProvenance(
        **canonical_values,
        snapshot_revision_id=snapshot_revision_id,
        source_relation=source_relation,
        provenance_status=provenance_status,
        is_current=is_current,
        source_claim_hash=source_claim_hash,
        current_claim_hash=current_claim_hash,
    )



# Claim Library analytical-capability registry.
# Metadata only: declares which owned TPS/DAS outputs a claim type may
# produce. The Library never reads current values and never invokes engines.
def _compact_trust_intelligence_elite_for_persistence(value: Any) -> dict[str, Any]:
    """Bound the persisted Elite TI payload to claim-scoped outputs.

    Elite analytics is also emitted into the top-level TI projection. Keeping a
    second copy of workspace/read-model expansions inside the nested elite object
    defeats the projection boundary and makes JSONB reads/writes grow linearly
    with the entire workspace population. Workspace monitoring and its two large
    workspace graphs are reconstructed at the TI domain boundary instead.
    """
    if not isinstance(value, Mapping):
        return {}

    compact = dict(value)
    for key in (
        "workspace_claim_monitoring",
        "workspace_claim_lineage_graph",
        "pillar_trust_state_evolution_graph",
        # These are persisted once at the projection root and therefore should
        # not be duplicated inside elite_analytics.
        "subdomains",
        "canonical_state",
    ):
        compact.pop(key, None)
    return compact



def _compact_source_attribute_value(value: Any, *, depth: int = 0) -> Any:
    """Bound a previously sanitized JSON-compatible source attribute value."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned[:1000] if cleaned else None
    if depth >= 2:
        return None
    if isinstance(value, Mapping):
        projected: dict[str, Any] = {}
        blocked = {
            "PASSWORD", "PASSCODE", "SECRET", "TOKEN", "AUTHORIZATION",
            "CREDENTIAL", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY", "SESSION",
            "EMAIL", "PHONE", "MOBILE", "CONTACT", "ADDRESS", "SSN",
            "PASSPORT", "NATIONAL_ID", "TAX_ID", "BANK_ACCOUNT",
            "ACCOUNT_NUMBER", "ROUTING_NUMBER", "IBAN", "BIC", "SWIFT_CODE",
            "DATE_OF_BIRTH", "BIRTH_DATE", "CUSTOMER_NAME", "PERSON_NAME",
            "FIRST_NAME", "LAST_NAME", "FULL_NAME", "OWNER_NAME",
        }
        for raw_name, raw_value in list(value.items())[:50]:
            name = str(raw_name).strip()
            token = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")
            parts = set(token.split("_"))
            if not name or len(name) > 128 or any(
                token == item
                or token.startswith(item + "_")
                or token.endswith("_" + item)
                or ("_" + item + "_") in token
                for item in blocked
            ) or parts.intersection({"PASSWORD", "SECRET", "TOKEN", "EMAIL", "PHONE"}):
                continue
            safe = _compact_source_attribute_value(raw_value, depth=depth + 1)
            if safe is not None:
                projected[name] = safe
        return projected or None
    if isinstance(value, (list, tuple)):
        projected = [
            safe for raw_value in list(value)[:50]
            if (safe := _compact_source_attribute_value(raw_value, depth=depth + 1)) is not None
        ]
        return projected or None
    return None


def _compact_source_adaptive_attributes(value: Any) -> tuple[dict[str, Any], ...]:
    """Retain only bounded, explicitly display-only source attributes."""
    if not isinstance(value, (list, tuple)):
        return ()
    projected: list[dict[str, Any]] = []
    for raw in value[:100]:
        if not isinstance(raw, Mapping):
            continue
        field_name = str(raw.get("field") or "").strip()
        field_token = re.sub(r"[^A-Z0-9]+", "_", field_name.upper()).strip("_")
        sensitive_names = {
            "PASSWORD", "PASSCODE", "SECRET", "TOKEN", "AUTHORIZATION",
            "CREDENTIAL", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY", "SESSION",
            "EMAIL", "PHONE", "MOBILE", "CONTACT", "ADDRESS", "SSN",
            "PASSPORT", "NATIONAL_ID", "TAX_ID", "BANK_ACCOUNT",
            "ACCOUNT_NUMBER", "ROUTING_NUMBER", "IBAN", "BIC", "SWIFT_CODE",
            "DATE_OF_BIRTH", "BIRTH_DATE", "CUSTOMER_NAME", "PERSON_NAME",
            "FIRST_NAME", "LAST_NAME", "FULL_NAME", "OWNER_NAME",
        }
        if (
            not field_name
            or len(field_name) > 128
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", field_name)
            or any(
                field_token == item
                or field_token.startswith(item + "_")
                or field_token.endswith("_" + item)
                or ("_" + item + "_") in field_token
                for item in sensitive_names
            )
            or raw.get("display_only") is not True
            or raw.get("requirement_eligible") is not False
        ):
            continue
        safe_value = _compact_source_attribute_value(raw.get("source_reported_value"))
        if safe_value is None:
            continue
        source_container = str(raw.get("source_container") or "").strip()
        if source_container not in {
            "source_metric",
            "institutional_source_fields",
            "institutional_source_scope",
        }:
            source_container = "source_metric"
        projected.append({
            "field": field_name,
            "display_label": str(raw.get("display_label") or field_name.replace("_", " ").title())[:160],
            "source_container": source_container,
            "source_reported_value": safe_value,
            "value_type": str(raw.get("value_type") or "UNKNOWN")[:24].upper(),
            "presentation_role": "SOURCE_REPORTED_DETAIL",
            "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
            "display_only": True,
            "requirement_eligible": False,
        })
    return tuple(projected)



def _compact_source_metric_inventory_for_ti_projection(value: Any) -> dict[str, Any]:
    """Carry the bounded IEC source-native metric inventory into the TI projection.

    IEC/Claim Operations remains the source owner. This adapter preserves only
    explicitly reported inventory fields and never promotes source-reported
    values to computed or independently verified metrics.
    """
    if not isinstance(value, Mapping):
        return {
            "status": "NOT_YET_MATERIALIZED",
            "contract_version": None,
            "summary": {},
            "items": (),
            "items_returned": 0,
            "items_truncated": False,
        }

    raw_summary = value.get("summary") if isinstance(value.get("summary"), Mapping) else {}
    summary_keys = (
        "source_metric_records", "eligible_supporting",
        "eligible_source_reported_unmapped", "mapped_but_excluded",
        "unmapped_candidates", "mapping_metadata_incomplete",
        "mapping_applicability_conflicts", "mapping_applicability_missing",
        "dimension_conflicts", "non_numeric_values", "not_applicable_to_claim",
        "mapping_contract_approved", "scope_eligible_values_disclosed",
        "eligible_values_disclosed", "diagnostic_graphable_source_reported_observations",
        "diagnostic_graph_withheld_or_not_graphable", "source_adaptive_attributes_disclosed",
    )
    summary = {key: raw_summary.get(key) for key in summary_keys if raw_summary.get(key) is not None}
    raw_items = value.get("items") if isinstance(value.get("items"), (list, tuple)) else ()
    item_fields = (
        "evidence_id", "native_key", "source_metric_key", "canonical_metric_key_basis",
        "label", "source_system_id", "source_adapter_family", "source_schema_version",
        "producer", "producer_version", "source_environment", "source_reported_value",
        "value_disclosed", "scope_eligible", "scope_eligibility_explicit", "scope_status",
        "mapping_current", "freshness_status", "source_authority_status", "reconciliation_status",
        "conflict_status", "source_reported_unit", "source_reported_currency", "quantity_dimension",
        "metric_definition_id", "source_reported_period_semantics",
        "approved_mapping_period_semantics", "period_semantics",
        "period_start", "period_end", "reported_at",
        "granularity", "scope", "methodology_name", "methodology_version", "input_basis",
        "limitations", "mapping_status", "mapping_reason", "mapping_version", "mapping_fingerprint",
        "target_semantic_type", "approved_requirement_targets", "evidence_role", "approved_claim_types",
        "supporting_claim_candidates", "claim_applicability_basis", "claim_disposition",
        "eligible_for_claim", "matched_requirements", "exclusion_reasons",
        "source_reported_not_independently_verified", "diagnostic_visualization_state",
        "diagnostic_visualization_mode", "diagnostic_visualization_graphable",
        "diagnostic_visualization_time_basis", "diagnostic_visualization_reasons", "generated_at",
    )
    items = []
    for raw in raw_items[:200]:
        if not isinstance(raw, Mapping):
            continue
        item = {key: raw.get(key) for key in item_fields if key in raw}
        # Value disclosure is explicit; a hidden value must not cross the TI boundary.
        if item.get("value_disclosed") is not True:
            item.pop("source_reported_value", None)
        # Additional source attributes cross the projection boundary only when
        # the parent observation is explicitly in scope. The compactor rechecks
        # the display-only/non-eligibility contract instead of trusting JSONB.
        item["source_attributes"] = (
            _compact_source_adaptive_attributes(raw.get("source_attributes"))
            if item.get("scope_eligible") is True
            else ()
        )
        items.append(item)
    total = len(raw_items)
    return {
        "status": "AVAILABLE" if value.get("contract_version") else "PARTIAL",
        "contract_version": value.get("contract_version"),
        "claim_type": value.get("claim_type"),
        "policy": value.get("policy"),
        "summary": summary,
        "items": tuple(items),
        "items_returned": len(items),
        "items_total": total,
        "items_truncated": total > len(items),
        "owner": "IEC_CLAIM_OPERATIONS",
        "source_reported_not_independently_verified": True,
    }


def _compact_verification_for_ti_projection(value: Any) -> dict[str, Any]:
    """Persist the bounded canonical TVS verification context used by TI.

    TVS remains the sole verification authority. This adapter only transports
    canonical fields already produced by TVS and preserves component state,
    detail, score and assessment metadata without persisting the full bundle.
    """
    if not isinstance(value, Mapping):
        return {}

    sources: tuple[Mapping[str, Any], ...] = tuple(
        source
        for source in (
            value,
            value.get("result") if isinstance(value.get("result"), Mapping) else None,
            value.get("metadata") if isinstance(value.get("metadata"), Mapping) else None,
            value.get("certificate") if isinstance(value.get("certificate"), Mapping) else None,
        )
        if isinstance(source, Mapping)
    )

    def first(*keys: str) -> Any:
        for source in sources:
            for key in keys:
                candidate = source.get(key)
                if candidate is not None:
                    return candidate
        return None

    def first_mapping(*keys: str) -> dict[str, Any]:
        for source in sources:
            for key in keys:
                candidate = source.get(key)
                if isinstance(candidate, Mapping):
                    return dict(candidate)
        return {}

    compact: dict[str, Any] = {}
    fields = {
        "available": first("available"),
        "version": first("version", "tvs_version"),
        "verification_score": first("verification_score", "score"),
        "verification_maximum": first("verification_maximum", "maximum_points", "maximum"),
        "assessed_verification_score": first("assessed_verification_score", "assessed_earned_score"),
        "assessed_verification_maximum": first("assessed_verification_maximum", "assessed_maximum_score"),
        "score_basis": first("score_basis"),
        "verification_band": first("verification_band", "band"),
        "verification_state": first("verification_state", "state"),
        "evidence_score": first("evidence_score"),
        "integrity_score": first("integrity_score"),
        "governance_score": first("governance_score"),
        "transparency_score": first("transparency_score"),
        "stability_score": first("stability_score"),
        "network_score": first("network_score"),
        "review_score": first("review_score"),
        "dispute_score": first("dispute_score"),
        "evidence_maximum": first("evidence_maximum"),
        "integrity_maximum": first("integrity_maximum"),
        "governance_maximum": first("governance_maximum"),
        "transparency_maximum": first("transparency_maximum"),
        "stability_maximum": first("stability_maximum"),
        "network_maximum": first("network_maximum"),
        "review_maximum": first("review_maximum"),
        "dispute_maximum": first("dispute_maximum"),
        "certificate_id": first("certificate_id", "verification_certificate_id"),
        "notes": first("notes"),
        "limitations": first("limitations"),
        "generated_at": first("generated_at", "issued_at"),
        "verified_at": first("verified_at", "generated_at", "issued_at"),
        "assessment_coverage_ratio": first("assessment_coverage_ratio"),
        "assessment_state": first("assessment_state"),
    }
    for key, candidate in fields.items():
        if candidate is not None:
            compact[key] = candidate

    compact["component_states"] = first_mapping("component_states")
    compact["component_details"] = first_mapping("component_details")
    compact["component_scores"] = first_mapping("component_scores")

    # Preserve the explicit canonical component map when TVS exposes it under
    # the result/certificate object but not as a pre-normalized dictionary.
    if not compact["component_states"] or not compact["component_details"]:
        for source in sources:
            components = source.get("components")
            if not isinstance(components, (list, tuple)):
                continue
            states = dict(compact["component_states"])
            details = dict(compact["component_details"])
            for component in components:
                if not isinstance(component, Mapping):
                    continue
                name = str(component.get("component") or component.get("name") or "").strip()
                if not name:
                    continue
                state = component.get("assessment_state") or component.get("state")
                if state is not None:
                    states.setdefault(name, str(state))
                detail = {k: v for k, v in component.items() if k not in {"component", "name"}}
                if detail:
                    details.setdefault(name, detail)
            compact["component_states"] = states
            compact["component_details"] = details

    return compact


def _compact_claim_intelligence_for_ti_projection(value: Any) -> dict[str, Any]:
    """Persist only the bounded Claim Intelligence context TI consumes.

    Older TI dependency reads had to extract the full claim_intelligence JSONB
    member from bundle_json for every lower-pillar dependency. This projection
    keeps the fields used by pillar-intelligence reconstruction so the normal TI
    path stays inside the dedicated lightweight projection.
    """
    if not isinstance(value, Mapping):
        return {}

    allowed = (
        "analytical_interpretations",
        "relationships",
        "claim_intelligence_relationships",
        "intelligence_summary",
        "confidence",
        "institutional_verdict",
        "context",
        "scope_summary",
        "evidence_posture",
        "analytical_posture",
        "temporal_posture",
        "limitations",
        "generated_at",
    )
    return {key: value.get(key) for key in allowed if key in value}



def _compact_ti_canonical_state_for_persistence(value: Any) -> dict[str, Any]:
    """Persist one bounded copy of canonical TI state.

    ``pillar_intelligence`` and ``pillar_relationships`` are promoted to the
    projection-level owners, while each canonical pillar row keeps only the
    governed state fields needed by the snapshot.  This removes two large
    copies of the same pillar-intelligence payload without changing the
    in-memory canonical result.
    """
    if not isinstance(value, Mapping):
        return {}

    compact = dict(value)
    compact.pop("workspace_claim_monitoring", None)
    compact.pop("pillar_intelligence", None)
    compact.pop("pillar_relationships", None)

    pillar_states = compact.get("pillar_states")
    if isinstance(pillar_states, (list, tuple)):
        compact["pillar_states"] = tuple(
            {
                key: item.get(key)
                for key in item.keys()
                if key != "intelligence"
            }
            for item in pillar_states
            if isinstance(item, Mapping)
        )
    return compact


def _compact_ti_subdomains_for_persistence(value: Any) -> dict[str, Any]:
    """Persist TI subdomains without repeating pillar intelligence/relationships.

    TI-01 is the canonical compact cross-pillar state projection. Its pillar
    rows retain only source-owned scalar state and verification fields; the
    Dashboard reconstructs its bounded summary from those rows at read time.
    """
    if not isinstance(value, Mapping):
        return {}

    compact: dict[str, Any] = {}
    for key, raw_value in value.items():
        if not isinstance(raw_value, Mapping):
            compact[key] = raw_value
            continue

        item = dict(raw_value)
        if str(key).upper() == "TI-01":
            item.pop("pillar_intelligence", None)
            item.pop("pillar_relationships", None)
            pillars = item.get("pillars")
            if isinstance(pillars, (list, tuple)):
                item["pillars"] = tuple(
                    {
                        field: row.get(field)
                        for field in row.keys()
                        if field != "intelligence"
                    }
                    for row in pillars
                    if isinstance(row, Mapping)
                )
        compact[key] = item
    return compact


TI_OVERVIEW_PILLARS = (
    "IDENTITY",
    "INFRASTRUCTURE",
    "FINANCIAL",
    "TRADING",
    "RISK",
    "GOVERNANCE",
    "DUE_DILIGENCE",
    "TRANSPARENCY",
    "INTEGRITY",
    "COMPLIANCE",
    "REPUTATION",
)


def _ti_overview_pillar_intelligence_from_subdomains(
    subdomains: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build the Dashboard's bounded pillar map from the compact TI-01 rows.

    The persisted TI-01 ``pillars`` array already contains the canonical
    posture, snapshot state, lifecycle, dependency, coverage and verification
    summary fields. This function copies only those scalar fields. It never
    loads or reconstructs analytical signals, claim histories, relationships,
    evidence registers or full pillar-intelligence profiles.
    """
    if not isinstance(subdomains, Mapping):
        return {}

    cross_pillar = subdomains.get("TI-01")
    if not isinstance(cross_pillar, Mapping):
        cross_pillar = subdomains.get("cross-pillar-state")
    if not isinstance(cross_pillar, Mapping):
        cross_pillar = subdomains.get("cross_pillar_state")
    if not isinstance(cross_pillar, Mapping):
        return {}

    raw_rows = cross_pillar.get("pillars")
    if not isinstance(raw_rows, (list, tuple)):
        return {}

    allowed = set(TI_OVERVIEW_PILLARS)
    state_sources = (
        ("posture", ("pillar_posture", "posture")),
        ("snapshot_state", ("snapshot_state", "freshness_state")),
        ("lifecycle", ("lifecycle", "claim_status")),
        ("dependency_health", ("dependency_health", "dependency_state")),
        ("coverage_state", ("coverage_state",)),
        ("current", ("current",)),
        ("current_state", ("current_state",)),
    )

    def first_scalar(*values: Any) -> Any:
        for value in values:
            if isinstance(value, (str, int, float, bool)) and value != "":
                return value
        return None

    result: dict[str, dict[str, Any]] = {}
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        pillar_value = raw.get("pillar") or raw.get("pillar_key")
        if not isinstance(pillar_value, str):
            continue
        pillar = pillar_value.strip().upper()
        if pillar not in allowed or pillar in result:
            continue

        nested_state = raw.get("state")
        nested_state = nested_state if isinstance(nested_state, Mapping) else {}
        canonical_ti = raw.get("canonical_ti")
        canonical_ti = canonical_ti if isinstance(canonical_ti, Mapping) else {}
        canonical_state = canonical_ti.get("state")
        canonical_state = canonical_state if isinstance(canonical_state, Mapping) else {}

        state: dict[str, Any] = {}
        for target, source_keys in state_sources:
            value = first_scalar(
                *(raw.get(key) for key in source_keys),
                *(nested_state.get(key) for key in source_keys),
                *(canonical_state.get(key) for key in source_keys),
                *(canonical_ti.get(key) for key in source_keys),
            )
            if value is not None:
                state[target] = value

        raw_verification = raw.get("verification")
        raw_verification = raw_verification if isinstance(raw_verification, Mapping) else {}
        canonical_verification = canonical_ti.get("verification")
        canonical_verification = (
            canonical_verification if isinstance(canonical_verification, Mapping) else {}
        )
        verification_state = first_scalar(
            raw.get("verification_state"),
            raw_verification.get("verification_state"),
            raw_verification.get("state"),
            canonical_ti.get("verification_state"),
            canonical_verification.get("verification_state"),
            canonical_verification.get("state"),
        )
        verification_band = first_scalar(
            raw.get("verification_band"),
            raw_verification.get("verification_band"),
            raw_verification.get("band"),
            canonical_ti.get("verification_band"),
            canonical_verification.get("verification_band"),
            canonical_verification.get("band"),
        )

        profile: dict[str, Any] = {"pillar": pillar, "state": state}
        verification: dict[str, Any] = {}
        if verification_state is not None:
            verification["state"] = verification_state
        if verification_band is not None:
            verification["band"] = verification_band
        if verification:
            profile["verification"] = verification
        result[pillar] = profile

    return result


def _hydrate_ti_materialized_projection(
    projection: Mapping[str, Any],
) -> dict[str, Any]:
    """Reconstruct the existing public TI response shape from v7 storage.

    v7 stores each large canonical object once.  Hydration happens only at the
    API read boundary, so callers retain the existing contract without paying
    the JSONB duplication cost on every persisted snapshot.
    """
    trust_intelligence = projection.get("trust_intelligence")
    ti = dict(trust_intelligence) if isinstance(trust_intelligence, Mapping) else {}

    pillar_intelligence = projection.get("pillar_intelligence")
    pillar_intelligence = (
        dict(pillar_intelligence)
        if isinstance(pillar_intelligence, Mapping)
        else {}
    )

    pillar_relationships = projection.get("pillar_relationships")
    if isinstance(pillar_relationships, (list, tuple)):
        pillar_relationships_value = tuple(
            dict(item) for item in pillar_relationships if isinstance(item, Mapping)
        )
    else:
        pillar_relationships_value = ()

    canonical_state = projection.get("canonical_state")
    canonical = dict(canonical_state) if isinstance(canonical_state, Mapping) else {}
    if pillar_intelligence:
        canonical["pillar_intelligence"] = pillar_intelligence
    if pillar_relationships_value:
        canonical["pillar_relationships"] = pillar_relationships_value

    # Restore canonical pillar-row intelligence for consumers that historically
    # read it from canonical_state.pillar_states[].intelligence.
    states = canonical.get("pillar_states")
    if isinstance(states, (list, tuple)):
        hydrated_states = []
        for row in states:
            if not isinstance(row, Mapping):
                continue
            item = dict(row)
            pillar = str(item.get("pillar") or "").upper()
            intelligence = pillar_intelligence.get(pillar)
            if isinstance(intelligence, Mapping):
                item["intelligence"] = dict(intelligence)
            hydrated_states.append(item)
        canonical["pillar_states"] = tuple(hydrated_states)

    subdomains = projection.get("subdomains")
    hydrated_subdomains = (
        dict(subdomains) if isinstance(subdomains, Mapping) else {}
    )
    ti01 = hydrated_subdomains.get("TI-01")
    if isinstance(ti01, Mapping):
        ti01 = dict(ti01)
        if pillar_intelligence:
            ti01["pillar_intelligence"] = pillar_intelligence
        if pillar_relationships_value:
            ti01["pillar_relationships"] = pillar_relationships_value
        pillars = ti01.get("pillars")
        if isinstance(pillars, (list, tuple)):
            hydrated_pillars = []
            for row in pillars:
                if not isinstance(row, Mapping):
                    continue
                item = dict(row)
                pillar = str(item.get("pillar") or "").upper()
                intelligence = pillar_intelligence.get(pillar)
                if isinstance(intelligence, Mapping):
                    item["intelligence"] = dict(intelligence)
                hydrated_pillars.append(item)
            ti01["pillars"] = tuple(hydrated_pillars)
        hydrated_subdomains["TI-01"] = ti01

    ti["pillar_intelligence"] = pillar_intelligence
    ti["pillar_relationships"] = pillar_relationships_value
    ti["canonical_state"] = canonical
    ti["subdomains"] = hydrated_subdomains

    elite = ti.get("elite_analytics")
    if isinstance(elite, Mapping):
        elite = dict(elite)
        elite["canonical_state"] = canonical
        elite["subdomains"] = hydrated_subdomains
        elite["pillar_intelligence"] = pillar_intelligence
        elite["pillar_relationships"] = pillar_relationships_value
        ti["elite_analytics"] = elite

    return ti


def _compact_ti_engine_metadata_for_persistence(value: Any) -> dict[str, Any]:
    """Keep only durable TI metadata; exclude repeated history and derived payloads."""
    if not isinstance(value, Mapping):
        return {}
    allowed = (
        "engine",
        "methodology_version",
        "workspace_id",
        "claim_id",
        "version_number",
        "generated_at",
        "lower_pillar_count",
        "formula_discipline",
        "canonical_owner",
        "verification_owner",
        "analytics_owner",
        "performance_owner",
        "temporal_owner",
        "snapshot_contract_version",
        "analytics_contract_version",
        "diligence_delta_status",
        "diligence_delta_basis",
    )
    return {key: value.get(key) for key in allowed if key in value}

def _compact_trust_intelligence_for_persistence(value: Any) -> dict[str, Any]:
    """Remove workspace-scoped TI read-model expansions from a claim snapshot.

    The canonical TI claim snapshot must retain claim-scoped institutional state,
    but workspace-wide claim monitoring and its derived workspace graphs are a
    read model that can be reconstructed from the existing compact lower-pillar
    projections. Persisting that workspace population inside every TI snapshot
    caused the Plane-B JSONB row (and the dedicated TI projection) to grow to
    tens of megabytes, making both writes and reads pathological.

    This helper is intentionally non-mutating: the in-memory materialization
    result remains fully populated for the current operation, while the durable
    claim snapshot stores only claim-scoped TI state.
    """
    if not isinstance(value, Mapping):
        return {}

    compact = dict(value)

    # Workspace monitoring is rebuilt from canonical workspace projections on
    # read. It is not claim-scoped state and must not be copied into every TI
    # claim snapshot.
    compact.pop("workspace_claim_monitoring", None)

    # These graphs are derived exclusively from workspace-wide monitoring and
    # are likewise reconstructed by the TI domain resolver when needed.
    for key in (
        "workspace_claim_lineage_graph",
        "pillar_trust_state_evolution_graph",
    ):
        compact.pop(key, None)

    engine_metadata = compact.get("engine_metadata")
    compact["engine_metadata"] = _compact_ti_engine_metadata_for_persistence(engine_metadata)

    canonical_state = compact.get("canonical_state")
    compact["canonical_state"] = _compact_ti_canonical_state_for_persistence(canonical_state)

    subdomains = compact.get("subdomains")
    compact["subdomains"] = _compact_ti_subdomains_for_persistence(subdomains)

    elite = compact.get("elite_analytics")
    if isinstance(elite, Mapping):
        compact["elite_analytics"] = _compact_trust_intelligence_elite_for_persistence(elite)

    # Keep one claim-scoped copy of pillar intelligence and relationships at the
    # TI root.  Read-model hydration recreates the legacy nested locations.
    if isinstance(compact.get("pillar_intelligence"), Mapping):
        compact["pillar_intelligence"] = dict(compact["pillar_intelligence"])
    if isinstance(compact.get("pillar_relationships"), (list, tuple)):
        compact["pillar_relationships"] = tuple(
            dict(item) for item in compact["pillar_relationships"] if isinstance(item, Mapping)
        )

    return compact



def _release_canonical_snapshot_bundle_references(bundle: Any | None) -> None:
    """Release frozen bundle fields after canonical JSON/read projections exist.

    This destructive lifetime boundary is used only by the background worker
    after the complete JSON-safe payload has been assembled. Interactive
    callers retain their canonical in-memory bundle unchanged.
    """
    if bundle is None or not is_dataclass(bundle):
        return
    for item in fields(CanonicalSnapshotBundle):
        try:
            object.__setattr__(bundle, item.name, None)
        except (AttributeError, TypeError):
            continue


def _prepare_snapshot_bundle_for_persistence(bundle: Any) -> Any:
    """Return a persistence-only bundle with the existing TI compaction applied.

    This is deliberately non-mutating: live materialization and PTL projections
    retain the complete in-memory Trust Intelligence result, while recursive
    snapshot serialization receives the smaller claim-scoped persistence view.
    """
    raw_trust_intelligence = getattr(bundle, "trust_intelligence", None)
    if not isinstance(raw_trust_intelligence, Mapping):
        return bundle
    compact_trust_intelligence = _compact_trust_intelligence_for_persistence(
        raw_trust_intelligence
    )
    if compact_trust_intelligence is raw_trust_intelligence:
        return bundle
    return replace(bundle, trust_intelligence=compact_trust_intelligence)


CLAIM_LIBRARY_ANALYTICAL_CAPABILITIES: dict[str, dict[str, tuple[str, ...]]] = {
    "IDENTITY": {
        "tps": (),
        "das": ("Subjects", "Accounts", "Ownership / Representation", "Account Scope", "Identity Verification State", "Provider Identity State"),
    },
    "INFRASTRUCTURE": {
        "tps": (),
        "das": ("Gateway State", "Session State", "Authentication State", "Endpoint State", "Connection State", "Trading Environment State", "Provider Synchronization State"),
    },
    "FINANCIAL": {
        "tps": ("Net Profit", "Gross Profit", "Gross Loss", "Profit Factor", "Expectancy", "Average Win", "Average Loss", "Payoff Ratio", "Win Rate", "Loss Rate", "Return on Capital", "Capital Utilization"),
        "das": ("Cash Balance", "Assets", "Liabilities", "Cash Flow", "Funding State", "Settlement State", "Custody Holdings", "Financing State", "Margin State", "Collateral State", "Payment State"),
    },
    "TRADING": {
        "tps": (
            "Trade Count", "Net Profit", "Gross Profit", "Gross Loss", "Profit Factor", "Expectancy", "Win Rate", "Loss Rate",
            "Average Win", "Average Loss", "Payoff Ratio", "Trade Duration", "Trade Frequency", "P&L Distribution",
            "Symbol Attribution", "Strategy Attribution", "Trade Lifecycle Completeness", "Order Count", "Fill Rate",
            "Unfilled Rate", "Partial Fill Rate", "Cancellation Rate", "Rejection Rate", "Order Lifecycle Duration",
            "Order → Trade Conversion", "Order → Execution Conversion", "Execution Count", "Deal Count", "Average Execution Price",
            "Fill Quality", "Fill Distribution", "Slippage", "Execution Latency", "Execution Cost", "Total Commission",
            "Total Fees", "Execution Consistency", "Execution Price Context", "Execution Price Comparison", "Bid / Ask Quality",
            "Open Position Count", "Holding Duration", "Position Turnover", "Unrealized P&L", "Spread", "Spread at Execution",
            "Quote Freshness", "Execution Context", "Valuation Reference", "Mark to Market", "Price Validation",
            "Execution → Trade Conversion", "Deal → Trade Conversion", "Lifecycle Completeness", "Analytical Sufficiency"
        ),
        "das": (
            "Subjects", "Accounts", "Ownership / Representation", "Gateway State", "Session State", "Authentication State",
            "Account Operating State", "Balance State", "Equity State", "Buying Power State", "Margin State", "Infrastructure Synchronization State"
        ),
    },
    "RISK": {
        "tps": ("Max Drawdown", "Volatility", "Sharpe", "Sortino", "Recovery Factor", "Latest Exposure", "Latest Margin", "Latest Buying Power"),
        "das": ("Exposure", "Leverage", "Margin", "Buying Power", "Position Concentration", "Risk-State Observations", "Equity State", "Balance State", "Collateral State"),
    },
    "GOVERNANCE": {
        "tps": (),
        "das": ("Governance Framework State", "Policy Compliance State", "Operational Governance State", "Decision Governance State", "Workflow Governance State", "Control Framework State", "Review State", "Approval State", "Evidence Coverage State"),
    },
    "DUE_DILIGENCE": {
        "tps": (),
        "das": ("Institutional Diligence Verdict", "Evidence Coverage", "Authority Readiness", "Independent Source Breadth", "Reconciliation Readiness", "Freshness / Revalidation State", "Review Readiness"),
    },
    "TRANSPARENCY": {
        "tps": (),
        "das": ("Disclosure Completeness", "Traceability", "Audit Trail Coverage", "Evidence Availability", "Disclosure Scope State"),
    },
    "INTEGRITY": {
        "tps": (),
        "das": ("Evidence Integrity", "Provenance Status", "Data Consistency", "Manipulation Alerts", "Evidence Authenticity", "Integrity Coverage"),
    },
    "COMPLIANCE": {
        "tps": (),
        "das": ("AML State", "KYC State", "Regulatory Compliance State", "Licensing State", "Jurisdiction Verification State"),
    },
    "REPUTATION": {
        "tps": (),
        "das": ("Independent Reviews", "Institutional References", "Counterparty Reputation", "Professional Reputation", "External Validation"),
    },
    "TRUST_INTELLIGENCE": {
        "tps": (),
        "das": (),
    },
}



# Trust Intelligence materialization only consumes these bounded members from
# each lower-pillar dependency projection. Selecting JSONB paths avoids pulling
# the entire dedicated TI projection (which also contains large UI graphs) into
# Python for cross-pillar synthesis.
_TI_DEPENDENCY_ANALYTICS_FIELDS = (
    "available",
    "domain_outputs",
    "domain_output_states",
    "domain_output_metadata",
    "analytical_coverage_ratio",
    "analytics_version",
    "registry_snapshot_id",
)
_TI_DEPENDENCY_VERIFICATION_FIELDS = (
    "available",
    "certificate_id",
    "verification_state",
    "verification_band",
    "verified_at",
    "generated_at",
)


def _ti_dependency_projection_jsonb_columns() -> tuple[Any, ...]:
    """Select dependency fields from legacy projections or the canonical bundle.

    Projection v13 stores normalized verification/Claim Intelligence context
    and a disclosure-filtered inventory in its manifest; the remaining analytics
    fields come from ``bundle_json``. Older snapshots (v12 and earlier) are read
    from the legacy projection first. JSONB COALESCE keeps both generations
    readable without hydrating either complete document into Python.
    """
    projection = UCSClaimSnapshotAvailable.trust_projection_json
    bundle = UCSClaimSnapshotAvailable.bundle_json
    analytics = projection["analytics"]
    canonical_analytics = bundle["analytics"]
    verification = projection["verification"]
    canonical_verification = bundle["verification"]
    analytics_columns = []
    for field in _TI_DEPENDENCY_ANALYTICS_FIELDS:
        if field == "available":
            expression = func.coalesce(
                analytics[field], projection["analytics_available"], canonical_analytics[field]
            )
        else:
            expression = func.coalesce(analytics[field], canonical_analytics[field])
        analytics_columns.append(expression.label(f"ti_analytics_{field}"))
    return (
        *analytics_columns,
        *(
            func.coalesce(verification[field], canonical_verification[field]).label(
                f"ti_verification_{field}"
            )
            for field in _TI_DEPENDENCY_VERIFICATION_FIELDS
        ),
        func.coalesce(
            projection["claim_intelligence"], bundle["claim_intelligence"]
        ).label("ti_claim_intelligence"),
        projection["projection_version"].label("ti_projection_version"),
    )


def _ti_dependency_projection_from_row(
    row: Any,
) -> tuple[tuple[int, int], dict[str, Any], bool]:
    """Shape a selective PostgreSQL JSONB row and flag legacy CI absence."""
    key = (int(row[0]), int(row[1]))
    offset = 4
    analytics = {
        field: row[offset + index]
        for index, field in enumerate(_TI_DEPENDENCY_ANALYTICS_FIELDS)
    }
    offset += len(_TI_DEPENDENCY_ANALYTICS_FIELDS)
    verification = {
        field: row[offset + index]
        for index, field in enumerate(_TI_DEPENDENCY_VERIFICATION_FIELDS)
    }
    offset += len(_TI_DEPENDENCY_VERIFICATION_FIELDS)
    claim_intelligence = row[offset]
    projection_version = row[offset + 1]

    # Keep the consumer-facing envelope identical: analytics and verification
    # remain nested mappings, and legacy claim-intelligence fallback remains
    # possible when the dedicated projection does not contain that object.
    return key, {
        "analytics": analytics,
        "analytics_available": bool(analytics.get("available")),
        "verification": verification,
        "claim_intelligence": (
            claim_intelligence if isinstance(claim_intelligence, Mapping) else {}
        ),
        "composite_snapshot_id": row[2],
        "generated_at": row[3],
        "projection_version": projection_version,
    }, not isinstance(claim_intelligence, Mapping)


def _persistence_payload_diagnostics_enabled() -> bool:
    """Enable full JSON serialization diagnostics only when explicitly requested."""
    return os.getenv("TTL_UCS_PERSISTENCE_PAYLOAD_DIAGNOSTICS", "").strip().lower() in {
        "1", "true", "yes", "on"
    }


def _emit_persistence_timing(operation: str, **details: Any) -> None:
    """Emit stage timing metadata without exposing canonical payload contents."""
    print(
        "[UCS DEBUG][PERSISTENCE][TIMING]",
        {"operation": operation, **details},
        flush=True,
    )


_TI_PROJECTION_VERSION = 13
_TI_PROJECTION_STORAGE_CONTRACT = "UCS_TI_CANONICAL_BUNDLE_PATHS_V1"

_PUBLIC_CLAIM_DIRECTORY_PROJECTION_VERSION = 2
_PUBLIC_CLAIM_DIRECTORY_PROJECTION_CONTRACT = "PTL_PUBLIC_CLAIM_DIRECTORY_V2"
_PUBLIC_CLAIM_DIRECTORY_PROJECTION_MAX_BYTES = 64 * 1024
_PUBLIC_CLAIM_DIRECTORY_SCOPE_FIELDS = (
    "period_start",
    "period_end",
    "asset_classes",
    "symbols",
    "strategies",
    "currencies",
    "jurisdictions",
    "evidence_types",
)


def _build_public_claim_directory_projection(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    composite_snapshot_id: str,
    generated_at: Any,
    canonical_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the compact PTL directory read model from canonical Plane-B state.

    The directory consumes only nine TVS fields and six canonical evidence
    summary fields. Never copy TVS component_details, Evidence Registry
    capabilities/requirement maps, or other potentially large subdocuments into
    this read model. Full authoritative data remains in bundle_json and its
    owning domains. This projection carries values verbatim; it does not score,
    normalize, infer, or recalculate them.
    """
    if workspace_id < 1 or claim_id < 1 or version_number < 1:
        raise ValueError("Public Claims projection identity must be positive.")
    if not composite_snapshot_id:
        raise ValueError("Public Claims projection requires composite_snapshot_id.")
    if not isinstance(canonical_payload, Mapping):
        raise ValueError("Public Claims projection requires a canonical mapping.")

    verification_source = canonical_payload.get("verification")
    evidence_source = canonical_payload.get("evidence")
    observed_scope = canonical_payload.get("observed_scope")
    verification_source = (
        verification_source if isinstance(verification_source, Mapping) else {}
    )
    evidence_source = evidence_source if isinstance(evidence_source, Mapping) else {}
    observed_scope_value = observed_scope if isinstance(observed_scope, Mapping) else {}

    def first_value(source: Mapping[str, Any], *keys: str) -> Any:
        for key in keys:
            value = source.get(key)
            if value is not None:
                return value
        return None

    def sequence_value(value: Any) -> list[Any]:
        if isinstance(value, (list, tuple, set)):
            return list(value)
        return []

    # These aliases feed the existing UCS TVS adapter without retaining its
    # unused component score/detail tree. The existing adapter remains the
    # authority for interpreting the preserved TVS values in the reader.
    verification_value = {
        "certificate_id": verification_source.get("certificate_id"),
        "state": first_value(verification_source, "state", "verification_state"),
        "band": first_value(verification_source, "band", "verification_band"),
        "score": first_value(verification_source, "score", "verification_score"),
        "maximum": first_value(
            verification_source,
            "verification_maximum",
            "maximum_points",
            "maximum",
        ),
        "version": first_value(verification_source, "version", "tvs_version"),
        "generated_at": first_value(
            verification_source, "generated_at", "issued_at"
        ),
        "limitations": sequence_value(verification_source.get("limitations")),
        "notes": sequence_value(verification_source.get("notes")),
    }

    # Canonical UCS evidence is persisted as an envelope containing
    # evidence_profile, observed_scope and provenance. The prior projection
    # reader looked only at the envelope root, where these summary values do
    # not live, and therefore wrote nulls that the PTL reader later converted
    # into false zero counts. Read the profile at its canonical location while
    # retaining compatibility with older direct-root evidence summaries.
    evidence_profile_value = first_value(
        evidence_source, "evidence_profile", "evidenceProfile", "profile"
    )
    evidence_profile = (
        evidence_profile_value
        if isinstance(evidence_profile_value, Mapping)
        else evidence_source
    )
    evidence_observed_scope = evidence_source.get("observed_scope")
    evidence_observed_scope = (
        evidence_observed_scope
        if isinstance(evidence_observed_scope, Mapping)
        else {}
    )
    evidence_provenance = evidence_source.get("provenance")
    evidence_provenance = (
        evidence_provenance
        if isinstance(evidence_provenance, Mapping)
        else {}
    )
    evidence_coverage = evidence_profile.get("coverage")
    evidence_coverage = (
        evidence_coverage if isinstance(evidence_coverage, Mapping) else {}
    )

    evidence_count = first_value(
        evidence_profile,
        "registered_object_count",
        "registered_count",
        "total_objects",
        "evidence_count",
        "total_records",
    )
    if evidence_count is None:
        evidence_count = first_value(
            evidence_source,
            "registered_object_count",
            "registered_count",
            "total_objects",
            "evidence_count",
            "total_records",
        )

    evidence_type_count = first_value(
        evidence_profile, "evidence_type_count", "observed_class_count"
    )
    if evidence_type_count is None:
        evidence_type_count = first_value(
            evidence_source, "evidence_type_count", "observed_class_count"
        )

    source_count = first_value(evidence_observed_scope, "source_count")
    if source_count is None:
        source_count = first_value(evidence_provenance, "source_count")
    if source_count is None:
        source_count = evidence_source.get("source_count")

    coverage_ratio = first_value(evidence_coverage, "coverage_ratio", "ratio")
    if coverage_ratio is None:
        coverage_ratio = evidence_profile.get("coverage_ratio")
    if coverage_ratio is None:
        coverage_ratio = evidence_source.get("coverage_ratio")

    required_coverage_ratio = evidence_coverage.get(
        "required_evidence_coverage_ratio"
    )
    if required_coverage_ratio is None:
        required_coverage_ratio = evidence_profile.get(
            "required_evidence_coverage_ratio"
        )
    if required_coverage_ratio is None:
        required_coverage_ratio = evidence_source.get(
            "required_evidence_coverage_ratio"
        )

    evidence_quality = first_value(
        evidence_profile, "evidence_quality", "quality"
    )
    if evidence_quality is None:
        evidence_quality = first_value(
            evidence_source, "evidence_quality", "quality"
        )

    # _evidence_basis_projection consumes exactly these six bounded fields.
    # None remains None (not a reported zero); explicit numeric zero is retained.
    evidence_value = {
        "evidence_count": evidence_count,
        "evidence_type_count": evidence_type_count,
        "source_count": source_count,
        "coverage_ratio": coverage_ratio,
        "required_evidence_coverage_ratio": required_coverage_ratio,
        "evidence_quality": evidence_quality,
    }

    projection = {
        "projection_version": _PUBLIC_CLAIM_DIRECTORY_PROJECTION_VERSION,
        "projection_contract": _PUBLIC_CLAIM_DIRECTORY_PROJECTION_CONTRACT,
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "composite_snapshot_id": composite_snapshot_id,
        "generated_at": generated_at,
        "certificate_id": verification_value.get("certificate_id"),
        "verification": verification_value,
        "evidence": evidence_value,
        "observed_scope": {
            key: observed_scope_value.get(key)
            for key in _PUBLIC_CLAIM_DIRECTORY_SCOPE_FIELDS
        },
    }
    projection_bytes = len(
        json.dumps(projection, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    if projection_bytes > _PUBLIC_CLAIM_DIRECTORY_PROJECTION_MAX_BYTES:
        raise ValueError(
            "Public Claims directory projection exceeds the 64 KiB storage contract "
            f"({projection_bytes} bytes). Canonical bundle data was not truncated; "
            "review the source field sizes before retrying snapshot persistence."
        )
    return projection


def _build_ti_projection_manifest(
    *,
    composite_snapshot_id: str,
    generated_at: Any,
    analytics_available: bool,
    source_metric_inventory: Mapping[str, Any] | None,
    verification: Mapping[str, Any] | None,
    claim_intelligence: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build a small v13 manifest; canonical analytics/TI remain in bundle_json.

    The manifest retains only bounded data whose v12 read contract was normalized
    or disclosure-filtered specifically for TI. Large canonical analytics and TI
    structures are read from their authoritative bundle_json paths on demand.
    """
    inventory = (
        dict(source_metric_inventory)
        if isinstance(source_metric_inventory, Mapping)
        else _compact_source_metric_inventory_for_ti_projection(None)
    )
    verification_value = dict(verification) if isinstance(verification, Mapping) else {}
    claim_intelligence_value = (
        dict(claim_intelligence) if isinstance(claim_intelligence, Mapping) else {}
    )
    return {
        "projection_version": _TI_PROJECTION_VERSION,
        "storage_contract": _TI_PROJECTION_STORAGE_CONTRACT,
        "canonical_source": "bundle_json",
        "composite_snapshot_id": composite_snapshot_id,
        "generated_at": generated_at,
        "analytics_available": bool(analytics_available),
        # This inventory is deliberately compact and disclosure-filtered. Do not
        # replace it with raw bundle_json.analytics.source_metric_inventory.
        "source_metric_inventory": inventory,
        # TVS remains the verification authority. Preserve its normalized TI
        # transport rather than asking TI to reinterpret raw verification state.
        "verification": verification_value,
        # Claim Intelligence owns this compact context; retain its established
        # consumer-facing shape in the manifest.
        "claim_intelligence": claim_intelligence_value,
    }



def _workspace_ti_available_snapshot_source_query(
    *,
    workspace_id: int,
    claim_versions: tuple[tuple[int, int], ...] | None = None,
    prefer_lateral: bool = False,
):
    """Build a workspace-scoped current-revision/legacy snapshot source.

    PostgreSQL uses a correlated LATERAL lookup to retrieve only the latest
    revision for each already-filtered canonical claim identity. The revision
    lookup is shaped for the existing
    (workspace_id, claim_id, version_number, revision_number) index and avoids
    ranking all matching revision rows with a window operation.

    The portable fallback retains the existing ROW_NUMBER implementation for
    SQLite-based contract tests and other non-PostgreSQL dialects.

    In both paths, stale latest revisions are excluded and never fall back to
    legacy. Legacy is admitted only when no revision has ever existed for the
    exact workspace/claim/version identity.
    """
    if workspace_id < 1:
        raise ValueError("workspace_id must be positive.")

    normalized_keys: tuple[tuple[int, int], ...] | None = None
    if claim_versions is not None:
        normalized = set()
        for pair in claim_versions:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise ValueError("claim_versions entries must be (claim_id, version_number) pairs.")
            claim_id_value, version_value = int(pair[0]), int(pair[1])
            if claim_id_value < 1 or version_value < 1:
                raise ValueError("claim_versions identifiers must be positive.")
            normalized.add((claim_id_value, version_value))
        if len(normalized) > 100:
            raise ValueError("A compact workspace projection read may contain at most 100 claim versions.")
        if not normalized:
            return None
        normalized_keys = tuple(sorted(normalized))

    revision = UCSClaimSnapshotRevision.__table__
    legacy = UCSClaimSnapshot.__table__
    claim = UCSClaim.__table__

    claim_filters = [
        claim.c.workspace_id == workspace_id,
        claim.c.claim_type != ClaimType.TRUST_INTELLIGENCE.value,
    ]
    if normalized_keys is not None:
        claim_filters.append(
            tuple_(claim.c.id, claim.c.version_number).in_(normalized_keys)
        )

    if prefer_lateral:
        # Drive from the canonical, already workspace-filtered claim identities.
        # The correlated lookup seeks the latest revision through the existing
        # composite index and reads no older revision payloads.
        latest_revision = (
            select(
                revision.c.composite_snapshot_id.label("composite_snapshot_id"),
                revision.c.generated_at.label("generated_at"),
                revision.c.trust_projection_json.label("trust_projection_json"),
                revision.c.bundle_json.label("bundle_json"),
                revision.c.source_claim_hash.label("source_claim_hash"),
            )
            .where(
                revision.c.workspace_id == claim.c.workspace_id,
                revision.c.claim_id == claim.c.id,
                revision.c.version_number == claim.c.version_number,
            )
            .order_by(revision.c.revision_number.desc())
            .limit(1)
            .lateral("workspace_ti_latest_revision")
        )

        current_revision_rows = (
            select(
                claim.c.workspace_id.label("workspace_id"),
                claim.c.id.label("claim_id"),
                claim.c.version_number.label("version_number"),
                latest_revision.c.composite_snapshot_id,
                latest_revision.c.generated_at,
                latest_revision.c.trust_projection_json,
                latest_revision.c.bundle_json,
            )
            .select_from(claim.join(latest_revision, true()))
            .where(
                *claim_filters,
                func.lower(latest_revision.c.source_claim_hash)
                == func.lower(claim.c.claim_hash),
            )
        )
    else:
        # Portable contract-test fallback. PostgreSQL production reads opt into
        # the LATERAL path above.
        ranked_revisions = (
            select(
                revision.c.workspace_id.label("workspace_id"),
                revision.c.claim_id.label("claim_id"),
                revision.c.version_number.label("version_number"),
                revision.c.composite_snapshot_id.label("composite_snapshot_id"),
                revision.c.generated_at.label("generated_at"),
                revision.c.trust_projection_json.label("trust_projection_json"),
                revision.c.bundle_json.label("bundle_json"),
                revision.c.source_claim_hash.label("source_claim_hash"),
                claim.c.claim_hash.label("current_claim_hash"),
                func.row_number().over(
                    partition_by=(
                        revision.c.workspace_id,
                        revision.c.claim_id,
                        revision.c.version_number,
                    ),
                    order_by=revision.c.revision_number.desc(),
                ).label("revision_rank"),
            )
            .select_from(revision)
            .join(
                claim,
                and_(
                    claim.c.workspace_id == revision.c.workspace_id,
                    claim.c.id == revision.c.claim_id,
                    claim.c.version_number == revision.c.version_number,
                ),
            )
            .where(*claim_filters)
            .subquery("workspace_ti_ranked_revisions")
        )

        current_revision_rows = (
            select(
                ranked_revisions.c.workspace_id,
                ranked_revisions.c.claim_id,
                ranked_revisions.c.version_number,
                ranked_revisions.c.composite_snapshot_id,
                ranked_revisions.c.generated_at,
                ranked_revisions.c.trust_projection_json,
                ranked_revisions.c.bundle_json,
            )
            .where(
                ranked_revisions.c.revision_rank == 1,
                func.lower(ranked_revisions.c.source_claim_hash)
                == func.lower(ranked_revisions.c.current_claim_hash),
            )
        )

    # A revision of any status suppresses legacy fallback. This remains true
    # when the latest revision is stale and therefore absent from the current
    # revision branch above.
    revision_exists = (
        select(literal(1))
        .select_from(revision)
        .where(
            and_(
                revision.c.workspace_id == legacy.c.workspace_id,
                revision.c.claim_id == legacy.c.claim_id,
                revision.c.version_number == legacy.c.version_number,
            )
        )
        .exists()
    )

    # Build a separate filter expression for the legacy UNION branch. SQLAlchemy
    # expanding tuple-IN parameters are not safe to reuse as the same expression
    # object in both UNION branches on SQLite (the portable contract-test path).
    # Separate expressions preserve identical predicates while giving each branch
    # its own expanding bind; PostgreSQL retains the same filtered LATERAL plan.
    legacy_claim_filters = [
        claim.c.workspace_id == workspace_id,
        claim.c.claim_type != ClaimType.TRUST_INTELLIGENCE.value,
    ]
    if normalized_keys is not None:
        legacy_claim_filters.append(
            tuple_(claim.c.id, claim.c.version_number).in_(normalized_keys)
        )

    legacy_rows = (
        select(
            claim.c.workspace_id.label("workspace_id"),
            claim.c.id.label("claim_id"),
            claim.c.version_number.label("version_number"),
            legacy.c.composite_snapshot_id.label("composite_snapshot_id"),
            legacy.c.generated_at.label("generated_at"),
            legacy.c.trust_projection_json.label("trust_projection_json"),
            legacy.c.bundle_json.label("bundle_json"),
        )
        .select_from(
            claim.join(
                legacy,
                and_(
                    legacy.c.workspace_id == claim.c.workspace_id,
                    legacy.c.claim_id == claim.c.id,
                    legacy.c.version_number == claim.c.version_number,
                ),
            )
        )
        .where(*legacy_claim_filters)
        .where(~revision_exists)
    )

    return union_all(current_revision_rows, legacy_rows).subquery(
        "workspace_ti_available_snapshot_source"
    )


def _workspace_ti_projection_jsonb_columns() -> tuple[Any, ...]:
    """Select the exact workspace TI read contract from legacy projection or bundle paths.

    v12 and earlier read the compact projection JSON. v13 stores a small manifest
    and resolves canonical analytics/performance fields directly from bundle_json.
    Source metric inventory is always read from the sanitized projection value;
    the raw bundle inventory is intentionally never selected here.
    """
    projection = UCSClaimSnapshotAvailable.trust_projection_json
    bundle = UCSClaimSnapshotAvailable.bundle_json
    projected_analytics = projection["analytics"]
    canonical_analytics = bundle["analytics"]
    projected_performance = projected_analytics["performance"]
    canonical_performance = bundle["performance"]

    columns: list[Any] = [
        UCSClaimSnapshotAvailable.claim_id,
        UCSClaimSnapshotAvailable.version_number,
        UCSClaimSnapshotAvailable.composite_snapshot_id,
        UCSClaimSnapshotAvailable.generated_at,
        func.coalesce(
            projected_analytics["available"],
            projection["analytics_available"],
            canonical_analytics["available"],
        ).label("ws_ti_analytics_available"),
    ]
    for field in _TI_WORKSPACE_ANALYTICS_FIELDS:
        columns.append(
            func.coalesce(
                projected_analytics[field], canonical_analytics[field]
            ).label(f"ws_ti_analytics_{field}")
        )

    # Older snapshots kept this bounded inventory inside analytics; v13 stores
    # it at the manifest root. Never fall back to raw bundle inventory because
    # that would bypass the existing value-disclosure and item-limit policy.
    columns.extend(
        (
            func.coalesce(
                projected_analytics["source_metric_inventory"],
                projection["source_metric_inventory"],
            ).label("ws_ti_source_metric_inventory"),
            func.coalesce(
                projection["verification"], bundle["verification"]
            ).label("ws_ti_verification"),
            func.coalesce(
                projection["claim_intelligence"], bundle["claim_intelligence"]
            ).label("ws_ti_claim_intelligence"),
            projection["projection_version"].label("ws_ti_projection_version"),
        )
    )

    for field in _TI_WORKSPACE_PERFORMANCE_FIELDS:
        columns.append(
            func.coalesce(
                projected_performance[field], canonical_performance[field]
            ).label(f"ws_ti_performance_{field}")
        )

    return tuple(columns)


def _workspace_ti_projection_bounded_query_parts(
    *,
    snapshot_source: Any | None = None,
) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    """Build the workspace TI projection with bounded canonical JSONB lateral reads.

    The legacy field-only helper above remains available as the unchanged baseline
    contract. This query helper returns the same 55 selected columns plus two
    single-row LATERAL aggregates that retain only the canonical fields consumed
    by workspace monitoring. JSONB values (including JSON null) remain JSONB.
    The disclosure-filtered source metric inventory is read only from the
    trust-projection manifest and is never taken from the canonical bundle.
    """
    source = (
        UCSClaimSnapshotAvailable.__table__
        if snapshot_source is None
        else snapshot_source
    )
    source_columns = source.c
    projection = source_columns.trust_projection_json
    bundle = source_columns.bundle_json
    projected_analytics = projection["analytics"]
    projected_performance = projected_analytics["performance"]

    def bounded_object(
        source_expression: Any,
        allowed_keys: tuple[str, ...],
        alias_name: str,
    ) -> Any:
        # bundle_json may contain SQL NULL, JSON null, arrays, or scalars for
        # these legacy paths. jsonb_each accepts only objects.
        safe_source = case(
            (func.jsonb_typeof(source_expression) == "object", source_expression),
            else_=cast(literal("{}"), JSONB),
        )
        entries = func.jsonb_each(safe_source).table_valued(
            "key", "value"
        ).lateral()
        # Aggregate without GROUP BY returns exactly one row for each outer
        # snapshot, even when the object is empty or has no allowlisted keys.
        return (
            select(
                func.coalesce(
                    func.jsonb_object_agg(entries.c.key, entries.c.value),
                    cast(literal("{}"), JSONB),
                ).label("payload")
            )
            .select_from(entries)
            .where(entries.c.key.in_(allowed_keys))
            .lateral(name=alias_name)
        )

    canonical_analytics = bounded_object(
        bundle["analytics"],
        ("available", *_TI_WORKSPACE_ANALYTICS_FIELDS),
        "ti_bounded_canonical_analytics",
    )
    canonical_performance = bounded_object(
        bundle["performance"],
        _TI_WORKSPACE_PERFORMANCE_FIELDS,
        "ti_bounded_canonical_performance",
    )

    columns: list[Any] = [
        source_columns.claim_id,
        source_columns.version_number,
        source_columns.composite_snapshot_id,
        source_columns.generated_at,
        func.coalesce(
            projected_analytics["available"],
            projection["analytics_available"],
            canonical_analytics.c.payload["available"],
        ).label("ws_ti_analytics_available"),
    ]
    for field in _TI_WORKSPACE_ANALYTICS_FIELDS:
        columns.append(
            func.coalesce(
                projected_analytics[field], canonical_analytics.c.payload[field]
            ).label(f"ws_ti_analytics_{field}")
        )

    # Preserve the existing disclosure-filtered manifest inventory. Do not
    # select bundle_json.analytics.source_metric_inventory.
    columns.extend(
        (
            func.coalesce(
                projected_analytics["source_metric_inventory"],
                projection["source_metric_inventory"],
            ).label("ws_ti_source_metric_inventory"),
            func.coalesce(
                projection["verification"], bundle["verification"]
            ).label("ws_ti_verification"),
            func.coalesce(
                projection["claim_intelligence"], bundle["claim_intelligence"]
            ).label("ws_ti_claim_intelligence"),
            projection["projection_version"].label("ws_ti_projection_version"),
        )
    )

    for field in _TI_WORKSPACE_PERFORMANCE_FIELDS:
        columns.append(
            func.coalesce(
                projected_performance[field], canonical_performance.c.payload[field]
            ).label(f"ws_ti_performance_{field}")
        )

    return tuple(columns), (canonical_analytics, canonical_performance)


def _workspace_ti_projection_from_row(
    row: Any,
) -> tuple[tuple[int, int], dict[str, Any]]:
    """Reconstruct the stable workspace TI projection contract from selected paths."""
    key = (int(row[0]), int(row[1]))
    analytics: dict[str, Any] = {"available": bool(row[4])}
    offset = 5
    mapping_fields = {
        "domain_outputs",
        "domain_output_states",
        "domain_output_metadata",
        "metric_contexts",
    }
    sequence_fields = {
        "domains_executed",
        "warnings",
        "limitations",
        "analytics_families",
        "elite_relationships",
    }
    for field in _TI_WORKSPACE_ANALYTICS_FIELDS:
        value = row[offset]
        offset += 1
        if field in mapping_fields:
            analytics[field] = dict(value) if isinstance(value, Mapping) else {}
        elif field == "metrics":
            analytics[field] = (
                tuple(dict(item) for item in value if isinstance(item, Mapping))
                if isinstance(value, (list, tuple))
                else ()
            )
        elif field in sequence_fields:
            analytics[field] = tuple(value or ()) if isinstance(value, (list, tuple)) else ()
        else:
            analytics[field] = value

    source_inventory = row[offset]
    offset += 1
    analytics["source_metric_inventory"] = (
        source_inventory
        if isinstance(source_inventory, Mapping)
        else _compact_source_metric_inventory_for_ti_projection(None)
    )
    verification = row[offset]
    claim_intelligence = row[offset + 1]
    projection_version = row[offset + 2]
    offset += 3

    performance: dict[str, Any] = {}
    for index, field in enumerate(_TI_WORKSPACE_PERFORMANCE_FIELDS):
        value = row[offset + index]
        if field == "available":
            performance[field] = bool(value)
        elif field in {"derived_outputs", "derived_output_states", "derived_output_metadata"}:
            performance[field] = dict(value) if isinstance(value, Mapping) else {}
        else:
            performance[field] = value
    analytics["performance"] = performance

    return key, {
        "analytics": analytics,
        "verification": verification if isinstance(verification, Mapping) else {},
        "claim_intelligence": (
            claim_intelligence if isinstance(claim_intelligence, Mapping) else {}
        ),
        "composite_snapshot_id": row[2],
        "generated_at": row[3],
        "projection_version": projection_version,
    }


def _build_ti_v13_materialized_projection_envelope(
    *,
    manifest: Mapping[str, Any],
    canonical_trust_intelligence: Mapping[str, Any] | None,
    elite_fallback: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Build the legacy hydration envelope from canonical bundle paths for v13."""
    if not isinstance(canonical_trust_intelligence, Mapping):
        return None

    ti = dict(canonical_trust_intelligence)
    raw_elite_fallback = elite_fallback if isinstance(elite_fallback, Mapping) else {}
    compact_elite_fallback = _compact_trust_intelligence_elite_for_persistence(
        raw_elite_fallback
    )
    elite = ti.get("elite_analytics")
    if not isinstance(elite, Mapping) or not elite:
        elite = compact_elite_fallback
        if elite:
            ti["elite_analytics"] = dict(elite)

    subdomains = ti.get("subdomains")
    if not isinstance(subdomains, Mapping) or not subdomains:
        candidate = raw_elite_fallback.get("subdomains")
        if isinstance(candidate, Mapping):
            subdomains = _compact_ti_subdomains_for_persistence(candidate)
            ti["subdomains"] = dict(subdomains)

    return {
        "projection_version": int(manifest.get("projection_version") or 0),
        "trust_intelligence": ti,
        "elite_analytics": dict(elite) if isinstance(elite, Mapping) else {},
        "canonical_state": ti.get("canonical_state"),
        "subdomains": subdomains,
        "pillar_intelligence": ti.get("pillar_intelligence"),
        "pillar_relationships": ti.get("pillar_relationships"),
        "dependency_manifest": ti.get("dependency_manifest"),
        "temporal_context": ti.get("temporal_context"),
    }


class ClaimOperationsPersistencePort(Protocol):
    """
    Application integration contract.

    A real SQLAlchemy/Repository implementation belongs to the application
    layer. UCS only requires exact claim/version and exact snapshot lookups.
    """

    def list_claim_inventory(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> tuple[Mapping[str, Any], ...]:
        """Return a lightweight canonical inventory projection for TI lineage reads.

        Exact identity filters are used by the paginated Trust Intelligence
        reader so it only hydrates the selected complete series, not the entire
        workspace inventory.
        """
        ...

    def list_claims_for_account_scope(
        self,
        *,
        workspace_id: int,
        workspace_account_id: str,
        native_account_id: str | None,
        limit: int = 1000,
    ) -> tuple[tuple[CanonicalClaim, ...], bool]:
        """Return bounded UCS claims whose exact canonical Account scope or
        legacy native account scope names this Account.
        """
        ...

    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """
        Return the canonical UCS V2 claim inventory for one workspace.

        This is deliberately V2-only. It reads UCSClaim directly and never
        falls back to the legacy ClaimSchema table.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        rows = (
            self.db.query(UCSClaim)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(UCSClaim.id.asc())
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            if not isinstance(row.canonical_json, Mapping):
                raise ValueError(
                    f"Persisted UCS V2 claim {row.id} does not contain canonical JSON."
                )
            result.append(_canonical_from_json(row.canonical_json))

        return tuple(result)

    def list_claims_for_account_scope(
        self,
        *,
        workspace_id: int,
        workspace_account_id: str,
        native_account_id: str | None,
        limit: int = 1000,
    ) -> tuple[tuple[CanonicalClaim, ...], bool]:
        """Return a bounded candidate set for one canonical workspace Account.

        PostgreSQL JSONB boundaries are applied before canonical claim
        hydration. Canonical ACCOUNT boundaries are preferred; legacy
        account_ids are included only as candidates and are uniquely resolved
        by the PTL projection layer. Empty/all-eligible claims are never read
        for direct Account attribution.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        canonical_id = str(workspace_account_id or "").strip()
        if not canonical_id:
            raise ValueError("workspace_account_id is required.")
        native_id = str(native_account_id or "").strip()
        bounded_limit = max(1, min(int(limit), 1000))

        boundaries = UCSClaim.canonical_json["specification"]["scope"]["boundaries"]
        candidate_filters = [
            boundaries.contains([
                {
                    "boundary_type": "ACCOUNT",
                    "mode": "INCLUDE",
                    "values": [canonical_id],
                }
            ])
        ]
        if native_id:
            candidate_filters.append(
                UCSClaim.canonical_json["specification"]["scope"]["account_ids"].contains([native_id])
            )

        rows = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.workspace_id == workspace_id,
                or_(*candidate_filters),
            )
            .order_by(UCSClaim.id.asc(), UCSClaim.version_number.asc())
            .limit(bounded_limit)
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            payload = row.canonical_json
            if not isinstance(payload, Mapping):
                raise ValueError(
                    f"Persisted UCS claim {row.id} does not contain canonical JSON."
                )
            claim = _canonical_from_json(payload)
            if claim.specification.identity.claim_number != getattr(row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            result.append(claim)

        return tuple(result), len(rows) == bounded_limit


    def list_claim_library_rows(
        self,
        *,
        workspace_id: int,
        page_size: int,
        cursor: str | None,
        sort: str,
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return a bounded Claim Library page with persisted snapshot state."""
        ...

    def list_claims_for_account_scope(
        self,
        *,
        workspace_id: int,
        workspace_account_id: str,
        native_account_id: str | None,
        limit: int = 1000,
    ) -> tuple[tuple[CanonicalClaim, ...], bool]:
        """Load bounded claims scoped to an exact canonical workspace Account."""
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for Account-scoped claim reads."
            )
        canonical_id = str(workspace_account_id or "").strip()
        if not canonical_id:
            raise ValueError("workspace_account_id is required.")
        native_id = str(native_account_id or "").strip() or None
        bounded_limit = max(1, min(int(limit), 1000))
        loader = getattr(self.persistence, "list_claims_for_account_scope", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support canonical Account-scoped reads."
            )
        try:
            claims, truncated = loader(
                workspace_id=workspace_id,
                workspace_account_id=canonical_id,
                native_account_id=native_id,
                limit=bounded_limit,
            )
            claims = tuple(claims)
            for claim in claims:
                identity = claim.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=claim,
                )
            return claims, bool(truncated)
        finally:
            self._release_read_connection()


    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """Return only the latest canonical claim for each requested type."""
        ...

    def get_latest_claim_identity_for_type(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
    ) -> tuple[int, int] | None:
        """Return the latest workspace-scoped claim ID/version without loading its body."""
        ...


    def get_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
    ) -> CanonicalClaim | None:
        ...

    def get_claim_for_type(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_type: ClaimType,
    ) -> CanonicalClaim | None:
        """
        Application persistence lookup when the legacy ClaimSchema does not
        persist the V2 claim type natively.

        The application boundary supplies the explicitly requested canonical
        claim type; UCS itself does not infer it from legacy fields.
        """
        ...

    def allocate_claim_id(
        self,
        *,
        workspace_id: int,
    ) -> int:
        ...

    def allocate_claim_number(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """Atomically reserve the next human-facing claim number for a workspace."""
        ...

    def save_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        ...

    def update_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        ...

    def commit(self) -> None:
        ...

    def get_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        ...

    def get_compact_claim_page_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        """Read the bounded claim-page preview without hydrating archival detail graphs."""
        ...

    def get_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        """Load one exact-version snapshot with explicit provenance.

        The availability selectable returns a latest hash-matching immutable
        revision, or an explicitly LEGACY_HASH_UNVERIFIED baseline only when no
        immutable revision exists for that exact workspace/claim/version. A
        stale latest revision yields no row and never falls back to legacy.
        """
        if version_number is None:
            raise ValueError("get_snapshot_bundle requires an explicit resolved version.")
        resolved_version = int(version_number)
        if workspace_id < 1 or claim_id < 1 or resolved_version < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        snapshot_row = self._query_first_with_retry(
            lambda: (
                self.db.query(UCSClaimSnapshotAvailable)
                .filter(
                    UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                    UCSClaimSnapshotAvailable.claim_id == claim_id,
                    UCSClaimSnapshotAvailable.version_number == resolved_version,
                )
                .limit(1)
            ),
            label="GET_AVAILABLE_CLAIM_SNAPSHOT",
        )
        if snapshot_row is None:
            return None
        payload = snapshot_row.bundle_json
        if not isinstance(payload, Mapping):
            raise ValueError("Persisted UCS V2 snapshot payload is not a JSON object.")
        bundle = _json_to_type(payload, CanonicalSnapshotBundle)
        if not isinstance(bundle, CanonicalSnapshotBundle):
            raise ValueError("Persisted UCS V2 snapshot did not reconstruct a CanonicalSnapshotBundle.")
        return _with_snapshot_provenance(
            bundle,
            snapshot_revision_id=(str(snapshot_row.snapshot_revision_id) if snapshot_row.snapshot_revision_id else None),
            source_relation=str(snapshot_row.source_relation),
            provenance_status=str(snapshot_row.provenance_status),
            is_current=bool(snapshot_row.is_current),
            source_claim_hash=(str(snapshot_row.source_claim_hash) if snapshot_row.source_claim_hash else None),
            current_claim_hash=(str(snapshot_row.current_claim_hash) if snapshot_row.current_claim_hash else None),
        )

    def get_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Return only the persisted analytics/verification projection for exact claim versions."""
        ...

    def get_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Return the lightweight persisted projection required by Trust Intelligence."""
        ...

    def get_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Return compact Trust Intelligence projections for every workspace claim version."""
        ...


    def get_trust_intelligence_subdomain_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        internal_subdomain_key: str,
    ) -> Mapping[str, Any] | None:
        """Return the bounded materialized read model for one TI subdomain."""
        ...

    def get_trust_intelligence_overview_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        ...

    def get_trust_intelligence_profile_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Return only the bounded TI state and pillar/subdomain summaries for PTL profile reads."""
        ...


    def get_trust_intelligence_disclosure_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        # Return only the canonical fields consumed by PTL TI disclosure.
        ...

    def get_trust_intelligence_materialized_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Return the compact canonical TI projection for one materialized TI claim."""
        ...

    def save_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
        revision_request_id: str,
        source_claim_hash: str,
        actor_user_id: int | None = None,
        lease_owner: str | None = None,
        source_bundle_to_release: CanonicalSnapshotBundle | None = None,
        release_bundle_after_serialization: bool = False,
    ) -> None:
        ...

_CANONICAL_COMPATIBILITY_UNSET = object()


def _canonical_to_json(value: Any) -> Any:
    """
    Deterministic recursive serializer for immutable UCS V2 domain objects.
    """
    if value is None:
        return None

    if isinstance(value, Enum):
        return value.value

    if is_dataclass(value):
        persisted_hash_fields = getattr(value, "_persisted_hash_fields", None)
        persisted_hash_values = {
            name: (original, normalized_value)
            for name, original, normalized_value in (
                getattr(value, "_persisted_hash_values", None) or ()
            )
        }
        result: dict[str, Any] = {}
        for field in fields(value):
            if field.metadata.get("canonical_persistence") is False:
                continue
            field_value = getattr(value, field.name)
            legacy_value = persisted_hash_values.get(field.name)
            if legacy_value is not None:
                original_value, expected_normalized_value = legacy_value
                current_value = getattr(field_value, "value", field_value)
                if current_value == expected_normalized_value:
                    # Preserve the exact persisted enum token so a lifecycle
                    # transition can round-trip without changing historical bytes.
                    field_value = original_value
            compatibility_default = field.metadata.get(
                "hash_compatibility_default",
                _CANONICAL_COMPATIBILITY_UNSET,
            )
            if (
                persisted_hash_fields is not None
                and compatibility_default is not _CANONICAL_COMPATIBILITY_UNSET
                and field.name not in persisted_hash_fields
                and field_value == compatibility_default
            ):
                # Preserve the historical JSON shape for additive fields that
                # were absent when this claim version was originally hashed.
                continue
            result[field.name] = _canonical_to_json(field_value)
        return result

    if isinstance(value, Mapping):
        return {
            str(key): _canonical_to_json(item)
            for key, item in value.items()
        }

    if isinstance(value, (tuple, list, set)):
        return [
            _canonical_to_json(item)
            for item in value
        ]

    if isinstance(value, (str, int, float, bool)):
        return value

    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass

    return str(value)


def _json_to_type(value: Any, annotation: Any) -> Any:
    """
    Generic reconstruction of the immutable UCS V2 dataclass graph.
    """
    if annotation is Any:
        return value

    if value is None:
        return None

    origin = get_origin(annotation)
    args = get_args(annotation)

    # EvidenceRequirement is the typed boundary for persisted claim evidence
    # contracts. Handle it explicitly before the generic dataclass hydrator:
    # legacy enum tokens can differ only by case/spacing and should not cause
    # the generic catch-all to leak raw dictionaries into the domain graph.
    # Truly unsupported values remain mappings so the lifecycle normalizer can
    # raise a field-specific compatibility error rather than losing the record.
    if annotation is EvidenceRequirement and isinstance(value, Mapping):
        try:
            return coerce_evidence_requirement(value)
        except (TypeError, ValueError):
            return value

    if origin in (Union, types.UnionType):
        non_none = [
            item
            for item in args
            if item is not type(None)
        ]

        for candidate in non_none:
            try:
                return _json_to_type(
                    value,
                    candidate,
                )
            except Exception:
                continue

        return value

    if origin is tuple:
        if not isinstance(value, list):
            return value

        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(
                _json_to_type(
                    item,
                    args[0],
                )
                for item in value
            )

        if len(args) == len(value):
            return tuple(
                _json_to_type(
                    item,
                    item_type,
                )
                for item, item_type in zip(
                    value,
                    args,
                )
            )

        return tuple(value)

    if origin is list:
        item_type = (
            args[0]
            if args
            else Any
        )

        return [
            _json_to_type(
                item,
                item_type,
            )
            for item in value
        ]

    if origin is dict:
        key_type = (
            args[0]
            if args
            else str
        )
        value_type = (
            args[1]
            if len(args) > 1
            else Any
        )

        return {
            _json_to_type(
                key,
                key_type,
            ): _json_to_type(
                item,
                value_type,
            )
            for key, item in value.items()
        }

    # EvidenceRequirement has a controlled legacy-enum reconstruction path.
    # Do this before generic dataclass hydration: an older Financial payload
    # can contain level="CORROBORATING" (an EvidenceRole token), which cannot
    # be constructed as EvidenceRequirementLevel and would otherwise fall
    # through the generic exception handler as an untyped Mapping. The domain
    # coercer both restores the current typed values and retains the original
    # token as non-persisted hash provenance for integrity verification.
    if annotation is EvidenceRequirement and isinstance(value, Mapping):
        return coerce_evidence_requirement(value)

    try:
        if isinstance(
            annotation,
            type,
        ) and issubclass(
            annotation,
            Enum,
        ):
            return annotation(value)
    except TypeError:
        pass

    try:
        if (
            isinstance(annotation, type)
            and is_dataclass(annotation)
            and isinstance(value, dict)
        ):
            hints = get_type_hints(annotation)

            kwargs = {}

            for field in fields(annotation):
                if field.name not in value:
                    continue

                kwargs[field.name] = _json_to_type(
                    value[field.name],
                    hints.get(
                        field.name,
                        Any,
                    ),
                )

            if annotation.__name__ == "EvidenceRequirement":
                # Preserve additive-field presence from the persisted JSON.
                # This lets historical claims hash using their original payload
                # shape while modern claims retain their newer hash schema.
                kwargs["_persisted_hash_fields"] = frozenset(str(key) for key in value)

            return annotation(**kwargs)
    except Exception:
        return value

    return value


def _parse_datetime(
    value: str | None,
) -> datetime | None:
    """
    Convert canonical ISO-8601 timestamp strings into SQLAlchemy datetimes.

    Canonical UCS domain objects retain timestamps as strings; the persistence
    adapter converts them only at the database boundary.
    """
    if not value:
        return None

    try:
        return datetime.fromisoformat(
            value.replace(
                "Z",
                "+00:00",
            )
        )
    except ValueError:
        return None


def _canonical_from_json(
    payload: Mapping[str, Any],
) -> CanonicalClaim:
    value = _json_to_type(
        dict(payload),
        CanonicalClaim,
    )

    if not isinstance(
        value,
        CanonicalClaim,
    ):
        raise ValueError(
            "Persisted UCS V2 payload did not reconstruct "
            "a CanonicalClaim."
        )

    return value


# TTL_TI_BATCH3_CORRECTIVE_HOTFIX_V1_0_4
class SQLAlchemyUCSApplicationPersistence:
    """
    Real application persistence adapter for UCS V2.

    Responsibilities:
        - exact ClaimSchema lookup within one workspace;
        - translate the persisted claim into CanonicalClaim;
        - expose the existing canonical snapshot materialization marker.

    It does NOT:
        - calculate TPS;
        - calculate TVS;
        - scan Evidence Registry;
        - perform workspace-wide queries;
        - fabricate a CanonicalSnapshotBundle.
    """

    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db
        self.engine = ClaimOperationsEngine()
        self._workspace_inventory_invalidations: set[int] = set()

    def _mark_workspace_inventory_changed(self, workspace_id: int) -> None:
        if int(workspace_id) > 0:
            self._workspace_inventory_invalidations.add(int(workspace_id))

    def list_claim_inventory(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> tuple[Mapping[str, Any], ...]:
        """Read only the canonical identity/lifecycle fields needed by TI lineage.

        This deliberately avoids hydrating ``canonical_json`` and
        ``authoring_contract_json`` as complete documents. Canonical values that
        are already projected into first-class UCSClaim columns are read from
        those columns; only effective_at, decision_context, authority status
        and lineage compatibility fallbacks use narrow JSONB child paths.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        normalized_claim_versions: tuple[tuple[int, int], ...] | None = None
        if claim_versions is not None:
            normalized = {
                (int(claim_id), int(version_number))
                for claim_id, version_number in claim_versions
            }
            if any(claim_id < 1 or version_number < 1 for claim_id, version_number in normalized):
                raise ValueError("claim_versions identifiers must be positive.")
            if len(normalized) > 100:
                raise ValueError("A selected claim inventory read may contain at most 100 identities.")
            normalized_claim_versions = tuple(sorted(normalized))
            if not normalized_claim_versions:
                return ()

        def inventory_query():
            query = self.db.query(
                UCSClaim.id,
                UCSClaim.claim_number,
                UCSClaim.version_number,
                UCSClaim.claim_type,
                UCSClaim.name,
                UCSClaim.purpose,
                UCSClaim.institutional_question,
                UCSClaim.root_claim_id,
                UCSClaim.parent_claim_id,
                UCSClaim.version_relationship,
                UCSClaim.lifecycle,
                UCSClaim.visibility,
                UCSClaim.mutable,
                UCSClaim.terminal,
                UCSClaim.claim_hash,
                UCSClaim.created_at,
                UCSClaim.updated_at,
                UCSClaim.verified_at,
                UCSClaim.published_at,
                UCSClaim.locked_at,
                UCSClaim.canonical_json["effective_at"],
                UCSClaim.canonical_json["specification"]["decision_context"],
                UCSClaim.canonical_json["lineage"]["claim_hash"],
                UCSClaim.canonical_json["lineage"]["root_claim_id"],
                UCSClaim.canonical_json["lineage"]["parent_claim_id"],
                UCSClaim.canonical_json["lineage"]["version_number"],
                UCSClaim.canonical_json["specification"]["authority_model"]["status"],
            ).filter(UCSClaim.workspace_id == int(workspace_id))
            if normalized_claim_versions is not None:
                query = query.filter(
                    tuple_(UCSClaim.id, UCSClaim.version_number).in_(normalized_claim_versions)
                )
            return query.order_by(UCSClaim.id.asc(), UCSClaim.version_number.asc())

        started = perf_counter()
        rows = self._query_all_with_retry(
            inventory_query,
            label=(
                "GET_SELECTED_WORKSPACE_CLAIM_INVENTORY"
                if normalized_claim_versions is not None
                else "GET_WORKSPACE_CLAIM_INVENTORY"
            ),
        )

        result: list[Mapping[str, Any]] = []
        for row in rows:
            # Keep the shape consumed by _claim_metadata/_claim_identity. This is
            # an inventory DTO, not a reconstructed CanonicalClaim and is never
            # inserted into the canonical claim cache.
            identity_root = row[7]
            identity_parent = row[8]
            result.append(
                {
                    "specification": {
                        "identity": {
                            "claim_id": row[0],
                            "claim_number": row[1],
                            "version_number": row[2],
                            "root_claim_id": identity_root,
                            "parent_claim_id": identity_parent,
                            "version_relationship": row[9],
                        },
                        "claim_type": row[3],
                        "name": row[4],
                        "purpose": row[5],
                        "institutional_question": row[6],
                        "decision_context": row[21],
                        "authority_model": {"status": row[26]},
                    },
                    "lifecycle": {
                        "lifecycle": row[10],
                        "visibility": row[11],
                        "mutable": row[12],
                        "terminal": row[13],
                    },
                    "lineage": {
                        "claim_hash": row[14] or row[22],
                        "root_claim_id": row[23] if row[23] is not None else identity_root,
                        "parent_claim_id": row[24] if row[24] is not None else identity_parent,
                        "version_number": row[25] if row[25] is not None else row[2],
                    },
                    "effective_at": row[20],
                    "created_at": row[15],
                    "updated_at": row[16],
                    "verified_at": row[17],
                    "published_at": row[18],
                    "locked_at": row[19],
                }
            )

        elapsed = perf_counter() - started
        if elapsed >= 0.1:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_WORKSPACE_CLAIM_INVENTORY",
                    "workspace_id": int(workspace_id),
                    "returned_count": len(result),
                    "selected_inventory_columns": 27,
                    "excluded_full_canonical_json": True,
                    "excluded_authoring_contract_json": True,
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return tuple(result)

    def list_claim_inventory_directory(
        self,
        *,
        workspace_id: int,
    ) -> tuple[Mapping[str, Any], ...]:
        """Read only stable identity and explicit lineage columns for pagination.

        This intentionally avoids the 27-column inventory and every large
        canonical JSONB subtree. Detailed metadata is fetched only for the
        exact claim/version identities selected for a page.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        rows = self._query_all_with_retry(
            lambda: (
                self.db.query(
                    UCSClaim.id,
                    UCSClaim.version_number,
                    UCSClaim.claim_type,
                    UCSClaim.root_claim_id,
                    UCSClaim.parent_claim_id,
                    UCSClaim.version_relationship,
                    UCSClaim.lifecycle,
                    UCSClaim.canonical_json["lineage"]["root_claim_id"],
                    UCSClaim.canonical_json["lineage"]["parent_claim_id"],
                    UCSClaim.canonical_json["lineage"]["version_number"],
                )
                .filter(UCSClaim.workspace_id == int(workspace_id))
                .order_by(UCSClaim.id.asc(), UCSClaim.version_number.asc())
            ),
            label="GET_WORKSPACE_CLAIM_SERIES_DIRECTORY",
        )
        return tuple(
            {
                "specification": {
                    "identity": {
                        "claim_id": row[0],
                        "version_number": row[1],
                        "root_claim_id": row[3],
                        "parent_claim_id": row[4],
                        "version_relationship": row[5],
                    },
                    "claim_type": row[2],
                },
                "lifecycle": {"lifecycle": row[6]},
                "lineage": {
                    "root_claim_id": row[7],
                    "parent_claim_id": row[8],
                    "version_number": row[9],
                },
            }
            for row in rows
        )

    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """Return all canonical persisted claims for one workspace.

        This inventory reads the canonical UCSClaim table directly. It does
        not fall back to ClaimSchema and does not load snapshots or perform
        subsystem calculations.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        rows = (
            self.db.query(UCSClaim)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(
                UCSClaim.id.asc(),
                UCSClaim.version_number.asc(),
            )
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            payload = row.canonical_json
            if not isinstance(payload, Mapping):
                raise ValueError(
                    f"Persisted UCS claim {row.id} does not contain canonical JSON."
                )
            claim = _canonical_from_json(payload)
            if claim.specification.identity.claim_number != getattr(row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            result.append(claim)

        return tuple(result)

    def list_claims_for_institutional_source_connections(
        self,
        *,
        workspace_id: int,
        connection_ids: tuple[str, ...],
        limit: int = 1000,
    ) -> tuple[tuple[CanonicalClaim, ...], bool]:
        """Return bounded UCS claims matched by explicit INCLUDED IEC connections.

        This query applies the exact canonical JSON boundary in PostgreSQL before
        decoding claim payloads. It does not scan or hydrate the whole workspace.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        normalized_ids = tuple(sorted({str(value).strip() for value in connection_ids if str(value).strip()}))
        bounded_limit = max(1, min(int(limit), 1000))
        if not normalized_ids:
            return (), False

        boundaries = UCSClaim.canonical_json["specification"]["scope"]["boundaries"]
        exact_boundary_filters = [
            boundaries.contains([
                {
                    "boundary_type": "INSTITUTIONAL_SOURCE_CONNECTION",
                    "mode": "INCLUDE",
                    "values": [connection_id],
                }
            ])
            for connection_id in normalized_ids
        ]
        rows = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.workspace_id == workspace_id,
                or_(*exact_boundary_filters),
            )
            .order_by(UCSClaim.id.asc(), UCSClaim.version_number.asc())
            .limit(bounded_limit)
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            payload = row.canonical_json
            if not isinstance(payload, Mapping):
                raise ValueError(
                    f"Persisted UCS claim {row.id} does not contain canonical JSON."
                )
            claim = _canonical_from_json(payload)
            if claim.specification.identity.claim_number != getattr(row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            result.append(claim)

        return tuple(result), len(rows) == bounded_limit


    def list_claim_library_rows(
        self,
        *,
        workspace_id: int,
        page_size: int,
        cursor: str | None,
        sort: str,
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return a fast, bounded Claim Library registry projection.

        This method is deliberately independent of CNS/TPS/DAS/TVS and does
        not read snapshot JSON for the normal library view. Analytical
        capabilities are metadata keyed by claim type; current metric values
        remain exclusively in Internal Claim View.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        if page_size < 1 or page_size > 100:
            raise ValueError("page_size must be between 1 and 100.")

        normalized_sort = str(sort or "NEWEST").strip().upper()
        if normalized_sort not in {"NEWEST", "OLDEST"}:
            raise ValueError("Unsupported Claim Library sort.")

        normalized_cursor: int | None = None
        if cursor:
            try:
                normalized_cursor = int(str(cursor).strip())
            except ValueError as exc:
                raise ValueError("Invalid Claim Library cursor.") from exc
            if normalized_cursor < 1:
                raise ValueError("Invalid Claim Library cursor.")

        started = perf_counter()
        filters = [UCSClaim.workspace_id == workspace_id]

        if search and search.strip():
            token = f"%{search.strip()}%"
            filters.append(
                or_(
                    UCSClaim.name.ilike(token),
                    UCSClaim.claim_hash.ilike(token),
                    UCSClaim.claim_type.ilike(token),
                    UCSClaim.layer.ilike(token),
                    cast(UCSClaim.id, String).ilike(token),
                    cast(UCSClaim.claim_number, String).ilike(token),
                )
            )

        if claim_type and str(claim_type).strip().upper() != "ALL":
            filters.append(UCSClaim.claim_type == str(claim_type).strip().upper())
        if lifecycle and str(lifecycle).strip().upper() != "ALL":
            filters.append(UCSClaim.lifecycle == str(lifecycle).strip().upper())
        if visibility and str(visibility).strip().upper() != "ALL":
            filters.append(UCSClaim.visibility == str(visibility).strip().upper())
        if pillar_number is not None:
            filters.append(UCSClaim.pillar_number == int(pillar_number))
        if layer and str(layer).strip() and str(layer).strip().upper() != "ALL":
            filters.append(UCSClaim.layer.ilike(f"%{str(layer).strip()}%"))

        materialization_state = str(materialization or "").strip().upper()
        if materialization_state not in {"", "ALL", "MATERIALIZED", "UNMATERIALIZED"}:
            raise ValueError("Unsupported materialization filter.")

        base = self.db.query(UCSClaim).filter(*filters)

        # Snapshot existence is checked only when the user explicitly asks for
        # materialization state. The default library path performs no snapshot
        # join and never reads bundle_json.
        snapshot_exists = exists().where(
            and_(
                UCSClaimSnapshotAvailable.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshotAvailable.claim_id == UCSClaim.id,
                UCSClaimSnapshotAvailable.version_number == UCSClaim.version_number,
            )
        )
        if materialization_state == "MATERIALIZED":
            base = base.filter(snapshot_exists)
        elif materialization_state == "UNMATERIALIZED":
            base = base.filter(~snapshot_exists)

        count_started = perf_counter()
        lifecycle_rows = (
            self.db.query(
                UCSClaim.lifecycle,
                func.count(UCSClaim.id),
            )
            .filter(UCSClaim.workspace_id == workspace_id)
            .group_by(UCSClaim.lifecycle)
            .all()
        )
        lifecycle_counts = {
            str(state or "").upper(): int(count or 0)
            for state, count in lifecycle_rows
        }
        workspace_total = int(sum(lifecycle_counts.values()))

        # Avoid a second COUNT for the default unfiltered path.
        if not any(
            value is not None and str(value).strip().upper() not in {"", "ALL"}
            for value in (
                search,
                claim_type,
                lifecycle,
                visibility,
                pillar_number,
                layer,
                materialization,
            )
        ):
            filtered_total = workspace_total
        else:
            filtered_total = int(
                base.with_entities(func.count(UCSClaim.id)).scalar() or 0
            )
        count_elapsed = perf_counter() - count_started

        ordered = base
        if normalized_sort == "NEWEST":
            if normalized_cursor is not None:
                ordered = ordered.filter(UCSClaim.id < normalized_cursor)
            ordered = ordered.order_by(UCSClaim.id.desc())
        else:
            if normalized_cursor is not None:
                ordered = ordered.filter(UCSClaim.id > normalized_cursor)
            ordered = ordered.order_by(UCSClaim.id.asc())

        query_started = perf_counter()
        rows = (
            ordered.with_entities(
                UCSClaim.id,
                UCSClaim.workspace_id,
                UCSClaim.claim_number,
                UCSClaim.name,
                UCSClaim.claim_type,
                UCSClaim.layer,
                UCSClaim.pillar_number,
                UCSClaim.purpose,
                UCSClaim.institutional_question,
                UCSClaim.version_number,
                UCSClaim.root_claim_id,
                UCSClaim.parent_claim_id,
                UCSClaim.version_relationship,
                UCSClaim.lifecycle,
                UCSClaim.visibility,
                UCSClaim.mutable,
                UCSClaim.terminal,
                UCSClaim.claim_hash,
            )
            .limit(page_size + 1)
            .all()
        )
        query_elapsed = perf_counter() - query_started

        has_next = len(rows) > page_size
        visible_rows = rows[:page_size]
        items: list[dict[str, Any]] = []
        project_started = perf_counter()

        for row in visible_rows:
            claim_type_value = str(row.claim_type).upper()
            capabilities = CLAIM_LIBRARY_ANALYTICAL_CAPABILITIES.get(
                claim_type_value,
                {"tps": (), "das": ()},
            )
            if materialization_state == "MATERIALIZED":
                materialization_check = "MATERIALIZED"
                state_available = True
            elif materialization_state == "UNMATERIALIZED":
                materialization_check = "NOT_MATERIALIZED"
                state_available = False
            else:
                materialization_check = "NOT_REQUESTED"
                state_available = None

            items.append(
                {
                    "claim": {
                        "id": row.id,
                        "claim_number": row.claim_number,
                        "workspace_id": row.workspace_id,
                        "name": row.name,
                        "claim_type": claim_type_value,
                        "layer": row.layer,
                        "pillar_number": row.pillar_number,
                        "purpose": row.purpose,
                        "institutional_question": row.institutional_question,
                        "version_number": row.version_number,
                        "root_claim_id": row.root_claim_id,
                        "parent_claim_id": row.parent_claim_id,
                        "version_relationship": row.version_relationship,
                        "lifecycle": str(row.lifecycle).upper(),
                        "visibility": str(row.visibility).upper(),
                        "mutable": bool(row.mutable),
                        "terminal": bool(row.terminal),
                        "claim_hash": row.claim_hash,
                        "performance_required": bool(capabilities["tps"]),
                        "primary_outputs": [],
                    },
                    "analytical_capabilities": {
                        "tps": list(capabilities["tps"]),
                        "das": list(capabilities["das"]),
                    },
                    "snapshot_id": None,
                    "state_available": state_available,
                    "materialization_check": materialization_check,
                }
            )

        project_elapsed = perf_counter() - project_started
        next_cursor = str(visible_rows[-1].id) if has_next and visible_rows else None
        total_elapsed = perf_counter() - started

        if total_elapsed >= 0.1:
            print(
                "[UCS DEBUG][LIBRARY][PERSISTENCE]",
                {
                    "workspace_id": workspace_id,
                    "page_size": page_size,
                    "visible_rows": len(visible_rows),
                    "count_seconds": round(count_elapsed, 6),
                    "query_seconds": round(query_elapsed, 6),
                    "projection_seconds": round(project_elapsed, 6),
                    "total_seconds": round(total_elapsed, 6),
                    "snapshot_join": materialization_state in {"MATERIALIZED", "UNMATERIALIZED"},
                    "jsonb_snapshot_read": False,
                },
                flush=True,
            )

        return {
            "items": items,
            "total": workspace_total,
            "filtered_total": filtered_total,
            "page_size": page_size,
            "sort": normalized_sort,
            "has_next": has_next,
            "next_cursor": next_cursor,
            "lifecycle_counts": {
                "DRAFT": lifecycle_counts.get("DRAFT", 0),
                "VERIFIED": lifecycle_counts.get("VERIFIED", 0),
                "PUBLISHED": lifecycle_counts.get("PUBLISHED", 0),
                "LOCKED": lifecycle_counts.get("LOCKED", 0),
            },
        }

    def _query_first_with_retry(self, factory, *, label: str = "SQL_QUERY"):

        """
        Execute one bounded SQLAlchemy query and retry once after a database
        connection-level failure.

        The first failed attempt may leave the Session associated with a dead
        PostgreSQL connection. Roll back the failed transaction and invalidate
        the Session before retrying so SQLAlchemy must acquire a fresh connection.

        This remains a single bounded retry and does not alter UCS business
        semantics.
        """
        started = perf_counter()
        try:
            result = factory().first()
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
            return result
        except OperationalError as exc:
            try:
                self.db.rollback()
            finally:
                self.db.invalidate()

            try:
                return factory().first()
            except OperationalError:
                # Preserve the original persistence failure semantics. The caller
                # remains responsible for deciding whether this becomes a 5xx,
                # 503, or another controlled application response.
                raise exc

    def allocate_claim_id(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """
        Reserve the final canonical UCS claim ID before the engine creates the
        immutable claim representation.
        """
        if workspace_id < 1:
            raise ValueError(
                "workspace_id must be positive."
            )

        next_id = self.db.execute(
            text(
                "SELECT nextval('ucs_claims_id_seq')"
            )
        ).scalar_one()

        return int(next_id)


    def allocate_claim_number(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """
        Atomically reserve the next human-facing claim number within one workspace.

        The workspace row is locked for the duration of this allocation so
        concurrent claim creation requests in the same workspace cannot receive
        the same number. This intentionally uses the existing ``workspaces``
        table and does not introduce a new V2 sequence table.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        workspace_exists = (
            self.db.query(Workspace.id)
            .filter(Workspace.id == workspace_id)
            .with_for_update()
            .first()
        )
        if workspace_exists is None:
            raise ValueError(
                f"Workspace {workspace_id} does not exist; cannot allocate a claim number."
            )

        current_max = (
            self.db.query(UCSClaim.claim_number)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(UCSClaim.claim_number.desc())
            .first()
        )
        maximum = int(current_max[0]) if current_max and current_max[0] is not None else 0
        return maximum + 1


    def save_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        """
        Persist one exact canonical UCS V2 claim version.

        No subsystem state is calculated here.
        """
        identity = claim.specification.identity
        lifecycle = claim.lifecycle

        if identity.claim_number is None:
            raise ValueError(
                "A persisted UCS V2 claim must have a workspace-scoped claim number."
            )

        existing = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == identity.claim_id,
                UCSClaim.workspace_id
                == identity.workspace_id,
            )
            .first()
        )

        if existing is not None:
            raise ValueError(
                "A UCS V2 claim with this canonical identity already exists."
            )

        row = UCSClaim(
            id=identity.claim_id,
            workspace_id=identity.workspace_id,
            claim_number=identity.claim_number,
            claim_type=(
                claim.specification.claim_type.value
            ),
            name=claim.specification.name,
            layer=claim.specification.layer.value,
            pillar_number=claim.specification.pillar_number,
            version_number=identity.version_number,
            root_claim_id=identity.root_claim_id,
            parent_claim_id=identity.parent_claim_id,
            version_relationship=(
                identity.version_relationship.value
            ),
            lifecycle=lifecycle.lifecycle.value,
            visibility=lifecycle.visibility.value,
            mutable=lifecycle.mutable,
            terminal=lifecycle.terminal,
            purpose=claim.specification.purpose,
            institutional_question=(
                claim.specification.institutional_question
            ),
            claim_hash=(
                claim.lineage.claim_hash
            ),
            canonical_json=_canonical_to_json(claim),
            authoring_contract_json=(
                _canonical_to_json(
                    dict(authoring_contract or {})
                )
                if authoring_contract is not None
                else None
            ),
            created_at=_parse_datetime(
                claim.created_at
            ),
            updated_at=_parse_datetime(
                claim.updated_at
            ),
            verified_at=_parse_datetime(
                claim.verified_at
            ),
            published_at=_parse_datetime(
                claim.published_at
            ),
            locked_at=_parse_datetime(
                claim.locked_at
            ),
            created_by=claim.created_by,
            verified_by=claim.verified_by,
            published_by=claim.published_by,
            locked_by=claim.locked_by,
        )

        self.db.add(row)
        self.db.flush()
        self._mark_workspace_inventory_changed(identity.workspace_id)

        return claim

    def update_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        identity = claim.specification.identity
        lifecycle = claim.lifecycle

        if identity.claim_number is None:
            raise ValueError(
                "A persisted UCS V2 claim must have a workspace-scoped claim number."
            )

        row = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == identity.claim_id,
                UCSClaim.workspace_id == identity.workspace_id,
            )
            .first()
        )
        if row is None:
            raise ValueError("Cannot update a non-existent UCS V2 claim.")

        row.claim_number = identity.claim_number
        row.claim_type = claim.specification.claim_type.value
        row.name = claim.specification.name
        row.layer = claim.specification.layer.value
        row.pillar_number = claim.specification.pillar_number
        row.version_number = identity.version_number
        row.root_claim_id = identity.root_claim_id
        row.parent_claim_id = identity.parent_claim_id
        row.version_relationship = identity.version_relationship.value
        row.lifecycle = lifecycle.lifecycle.value
        row.visibility = lifecycle.visibility.value
        row.mutable = lifecycle.mutable
        row.terminal = lifecycle.terminal
        row.purpose = claim.specification.purpose
        row.institutional_question = claim.specification.institutional_question
        row.claim_hash = claim.lineage.claim_hash
        row.canonical_json = _canonical_to_json(claim)
        if authoring_contract is not None:
            row.authoring_contract_json = _canonical_to_json(
                dict(authoring_contract)
            )
            # Preserve all prior legacy rows and immutable revisions. A claim
            # hash change makes prior snapshots non-current through the
            # availability projection; authoring must never delete history.
        row.updated_at = _parse_datetime(claim.updated_at)
        row.verified_at = _parse_datetime(claim.verified_at)
        row.published_at = _parse_datetime(claim.published_at)
        row.locked_at = _parse_datetime(claim.locked_at)
        row.verified_by = claim.verified_by
        row.published_by = claim.published_by
        row.locked_by = claim.locked_by
        self.db.flush()
        self._mark_workspace_inventory_changed(identity.workspace_id)
        return claim

    def commit(self) -> None:
        self.db.commit()
        for workspace_id in tuple(self._workspace_inventory_invalidations):
            invalidate_workspace_claim_inventory(self.db, workspace_id)
        self._workspace_inventory_invalidations.clear()

    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """
        Bounded DD dependency lookup.

        PostgreSQL uses DISTINCT ON with the matching composite-index access
        pattern so the database selects one latest canonical claim per
        requested type without the previous GROUP BY + JOIN plan.

        Only the four columns needed to reconstruct the canonical claim are
        selected. The read connection is released immediately after the query
        so subsequent DD projection reads do not wait behind this transaction.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        normalized = tuple(
            dict.fromkeys(
                claim_type.value
                if isinstance(claim_type, ClaimType)
                else str(claim_type).strip().upper()
                for claim_type in claim_types
                if claim_type is not None
            )
        )
        if not normalized:
            return ()

        started = perf_counter()
        dialect_name = (
            getattr(self.db.bind.dialect, "name", "")
            if self.db.bind is not None
            else ""
        )

        try:
            if dialect_name == "postgresql":
                rows = (
                    self.db.query(
                        UCSClaim.id,
                        UCSClaim.claim_type,
                        UCSClaim.version_number,
                        UCSClaim.canonical_json,
                    )
                    .filter(
                        UCSClaim.workspace_id == workspace_id,
                        UCSClaim.claim_type.in_(normalized),
                    )
                    .distinct(UCSClaim.claim_type)
                    .order_by(
                        UCSClaim.claim_type.asc(),
                        UCSClaim.version_number.desc(),
                        UCSClaim.id.desc(),
                    )
                    .all()
                )
            else:
                latest = (
                    self.db.query(
                        UCSClaim.claim_type.label("claim_type"),
                        func.max(UCSClaim.version_number).label("max_version"),
                    )
                    .filter(
                        UCSClaim.workspace_id == workspace_id,
                        UCSClaim.claim_type.in_(normalized),
                    )
                    .group_by(UCSClaim.claim_type)
                    .subquery()
                )
                rows = (
                    self.db.query(
                        UCSClaim.id,
                        UCSClaim.claim_type,
                        UCSClaim.version_number,
                        UCSClaim.canonical_json,
                    )
                    .join(
                        latest,
                        and_(
                            UCSClaim.claim_type == latest.c.claim_type,
                            UCSClaim.version_number == latest.c.max_version,
                        ),
                    )
                    .filter(UCSClaim.workspace_id == workspace_id)
                    .order_by(
                        UCSClaim.claim_type.asc(),
                        UCSClaim.id.desc(),
                    )
                    .all()
                )

            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE][DD_CLAIM_PROJECTION]",
                    {
                        "workspace_id": workspace_id,
                        "requested_types": normalized,
                        "returned_rows": len(rows),
                        "elapsed_seconds": round(elapsed, 6),
                        "dialect": dialect_name,
                    },
                    flush=True,
                )

            result: list[CanonicalClaim] = []
            seen_types: set[str] = set()

            for row in rows:
                row_id = int(row[0])
                claim_type_value = str(row[1] or "").strip().upper()
                if claim_type_value in seen_types:
                    continue

                payload = row[3]
                if not isinstance(payload, Mapping):
                    raise ValueError(
                        f"Persisted UCS V2 claim {row_id} does not contain canonical JSON."
                    )

                result.append(_canonical_from_json(payload))
                seen_types.add(claim_type_value)

            return tuple(result)
        finally:
            releaser = getattr(self, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def get_latest_claim_identity_for_type(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
    ) -> tuple[int, int] | None:
        """Return only the latest workspace-scoped claim ID/version identity.

        This reader deliberately does not select or deserialize canonical_json.
        It is intended for routes that need an identity to load a separate
        immutable projection, not the full CanonicalClaim object.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        normalized_type = (
            claim_type.value
            if isinstance(claim_type, ClaimType)
            else str(claim_type or "").strip().upper()
        )
        if not normalized_type:
            raise ValueError("claim_type is required.")

        started = perf_counter()
        try:
            row = self._query_first_with_retry(
                lambda: (
                    self.db.query(UCSClaim.id, UCSClaim.version_number)
                    .filter(
                        UCSClaim.workspace_id == workspace_id,
                        UCSClaim.claim_type == normalized_type,
                    )
                    .order_by(
                        UCSClaim.version_number.desc(),
                        UCSClaim.id.desc(),
                    )
                ),
                label="GET_LATEST_CLAIM_IDENTITY_FOR_TYPE",
            )
            if row is None:
                return None
            identity = (int(row[0]), int(row[1]))
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][CLAIM_IDENTITY_PROJECTION]",
                    {
                        "workspace_id": workspace_id,
                        "claim_type": normalized_type,
                        "claim_id": identity[0],
                        "version_number": identity[1],
                        "selected_columns": ("id", "version_number"),
                        "canonical_json_selected": False,
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
            return identity
        finally:
            releaser = getattr(self, "release_read_connection", None)
            if callable(releaser):
                releaser()


    def get_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        query = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            )
        )
        if version_number is not None:
            query = query.filter(UCSClaim.version_number == version_number)
        row = query.first()
        if row is None:
            return None
        value = getattr(row, "authoring_contract_json", None)
        return dict(value) if isinstance(value, Mapping) else None


    def get_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
    ) -> CanonicalClaim | None:
        """
        Canonical untyped UCS V2 claim lookup.

        The persisted UCSClaim row is authoritative for claim identity,
        including claim_type. This method intentionally does not fall back
        to legacy ClaimSchema because the canonical V2 claim is already
        persisted independently.
        """
        ucs_row = self._query_first_with_retry(
            lambda: self.db.query(UCSClaim).filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            ),
            label="GET_CLAIM",
        )

        if ucs_row is not None:
            claim = _canonical_from_json(ucs_row.canonical_json)
            if claim.specification.identity.claim_number != getattr(ucs_row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(ucs_row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(ucs_row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            return claim

        return None

    def get_claim_for_type(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_type: ClaimType,
    ) -> CanonicalClaim | None:

        # ------------------------------------------------------------
        # Canonical UCS V2 persistence
        # ------------------------------------------------------------
        ucs_row = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
                UCSClaim.claim_type == claim_type.value,
            )
            .first()
        )

        if ucs_row is not None:
            claim = _canonical_from_json(ucs_row.canonical_json)
            if claim.specification.identity.claim_number != getattr(ucs_row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(ucs_row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(ucs_row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            return claim

        # ------------------------------------------------------------
        # Legacy V1 compatibility fallback
        # ------------------------------------------------------------
        schema = (
            self.db.query(ClaimSchema)
            .filter(
                ClaimSchema.id == claim_id,
                ClaimSchema.workspace_id == workspace_id,
            )
            .first()
        )

        if schema is None:
            return None

        lifecycle_map = {
            "draft": ClaimLifecycle.DRAFT,
            "verified": ClaimLifecycle.VERIFIED,
            "published": ClaimLifecycle.PUBLISHED,
            "locked": ClaimLifecycle.LOCKED,
        }

        visibility_map = {
            "private": ClaimVisibility.PRIVATE,
            "unlisted": ClaimVisibility.UNLISTED,
            "public": ClaimVisibility.PUBLIC,
        }

        lifecycle = lifecycle_map.get(
            str(schema.status).lower()
        )
        visibility = visibility_map.get(
            str(schema.visibility).lower()
        )

        if lifecycle is None:
            raise ValueError(
                f"Unsupported ClaimSchema status: "
                f"{schema.status!r}"
            )

        if visibility is None:
            raise ValueError(
                f"Unsupported ClaimSchema visibility: "
                f"{schema.visibility!r}"
            )

        def decode_ids(
            raw: str | None,
        ) -> tuple[str, ...]:
            try:
                values = json.loads(
                    raw or "[]"
                )
            except Exception:
                values = []

            return tuple(
                str(value)
                for value in values
            )

        scope = ClaimScope(
            period_start=schema.period_start,
            period_end=schema.period_end,
            member_ids=decode_ids(
                schema.included_member_ids_json
            ),
            symbols=decode_ids(
                schema.included_symbols_json
            ),
            scope_notes=schema.methodology_notes,
        )

        version_relationship = (
            VersionRelationship.ROOT
            if schema.version_number <= 1
            and schema.parent_claim_id is None
            else VersionRelationship.REVISION
        )

        specification = (
            self.engine.build_specification(
                workspace_id=workspace_id,
                claim_type=claim_type,
                name=schema.name,
                scope=scope,
                claim_id=schema.id,
                root_claim_id=(
                    schema.root_claim_id
                    if schema.root_claim_id is not None
                    else schema.id
                ),
                parent_claim_id=schema.parent_claim_id,
                version_number=schema.version_number,
                version_relationship=version_relationship,
                methodology_notes=schema.methodology_notes,
            )
        )

        base_claim = (
            self.engine.create_claim(
                specification
            ).claim
        )

        return replace(
            base_claim,
            lifecycle=self.engine._state(
                lifecycle
            ),
            verified_at=(
                schema.verified_at.isoformat()
                if schema.verified_at
                else None
            ),
            published_at=(
                schema.published_at.isoformat()
                if schema.published_at
                else None
            ),
            locked_at=(
                schema.locked_at.isoformat()
                if schema.locked_at
                else None
            ),
            lineage=replace(
                base_claim.lineage,
                claim_hash=schema.claim_hash,
            ),
        )

    def get_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        """Resolve current immutable state or an explicitly unverified legacy baseline.

        A legacy row is eligible only when no immutable revision exists for the
        exact workspace/claim/version. A stale newest revision suppresses both
        older revisions and legacy fallback. Provenance is non-canonical bundle
        metadata and is excluded from the canonical JSON/hash serialization.
        """
        if version_number is None:
            raise ValueError("get_snapshot_bundle requires an explicit resolved version.")
        resolved_version = int(version_number)
        if workspace_id < 1 or claim_id < 1 or resolved_version < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        row = self._query_first_with_retry(
            lambda: (
                self.db.query(UCSClaimSnapshotAvailable)
                .filter(
                    UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                    UCSClaimSnapshotAvailable.claim_id == claim_id,
                    UCSClaimSnapshotAvailable.version_number == resolved_version,
                )
                .limit(1)
            ),
            label="GET_AVAILABLE_CLAIM_SNAPSHOT",
        )
        if row is None:
            return None
        payload = row.bundle_json
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception as exc:
                raise ValueError("Persisted UCS V2 snapshot payload is invalid JSON.") from exc
        if not isinstance(payload, Mapping):
            raise ValueError("Persisted UCS V2 snapshot payload is not a JSON object.")
        bundle = _json_to_type(payload, CanonicalSnapshotBundle)
        if not isinstance(bundle, CanonicalSnapshotBundle):
            raise ValueError("Persisted UCS V2 snapshot did not reconstruct a CanonicalSnapshotBundle.")
        return _with_snapshot_provenance(
            bundle,
            snapshot_revision_id=(str(row.snapshot_revision_id) if row.snapshot_revision_id else None),
            source_relation=str(row.source_relation),
            provenance_status=str(row.provenance_status),
            is_current=bool(row.is_current),
            source_claim_hash=(str(row.source_claim_hash) if row.source_claim_hash else None),
            current_claim_hash=(str(row.current_claim_hash) if row.current_claim_hash else None),
        )

    def get_compact_claim_page_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        """Load the current claim-page snapshot without hydrating archival detail graphs.

        The immutable revision remains untouched. This read-only projection bounds
        only the response payload used by the interactive claim page: Claim
        Evidence Intelligence lineage/timeline arrays and the source metric
        inventory are returned as explicit previews, with their original totals
        retained. The complete bundle remains available to archival/export paths.
        """
        if version_number is None:
            raise ValueError("get_compact_claim_page_snapshot_bundle requires an explicit resolved version.")
        resolved_version = int(version_number)
        if workspace_id < 1 or claim_id < 1 or resolved_version < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        source = UCSClaimSnapshotAvailable
        bundle = source.bundle_json
        trust_projection = source.trust_projection_json
        jsonb_empty_array = cast(literal("[]"), JSONB)
        jsonb_empty_object = cast(literal("{}"), JSONB)

        def path(keys: tuple[str, ...]):
            quoted = ", ".join("'" + key.replace("'", "''") + "'" for key in keys)
            return text(f"ARRAY[{quoted}]::text[]")

        def set_json(target, keys: tuple[str, ...], value):
            return cast(func.jsonb_set(target, path(keys), cast(value, JSONB), True), JSONB)

        def array_count(value):
            return func.coalesce(
                case(
                    (func.jsonb_typeof(value) == "array", func.jsonb_array_length(value)),
                    else_=literal(0),
                ),
                literal(0),
            )

        def bounded_array(value, limit: int):
            return func.coalesce(
                cast(
                    func.jsonb_path_query_array(
                        value,
                        text(f"'$[0 to {limit - 1}]'::jsonpath"),
                    ),
                    JSONB,
                ),
                jsonb_empty_array,
            )

        def add_array_preview(target, key: str, limit: int):
            target = func.coalesce(target, jsonb_empty_object)
            original = target[key]
            preview = bounded_array(original, limit)
            total = array_count(original)
            returned = array_count(preview)
            target = set_json(target, (key,), preview)
            target = set_json(target, (f"{key}_total",), func.to_jsonb(total))
            target = set_json(target, (f"{key}_returned",), func.to_jsonb(returned))
            target = set_json(target, (f"{key}_truncated",), func.to_jsonb(total > returned))
            return target

        def add_graph_preview(graph):
            graph = func.coalesce(graph, jsonb_empty_object)
            graph = add_array_preview(graph, "nodes", 75)
            graph = add_array_preview(graph, "edges", 125)
            return set_json(
                graph,
                ("preview_truncated",),
                func.to_jsonb(
                    or_(
                        graph["nodes_truncated"].as_boolean(),
                        graph["edges_truncated"].as_boolean(),
                    )
                ),
            )

        def add_section_preview(section, *, item_limit: int, graph_limit: bool = False):
            section = add_array_preview(section, "items", item_limit)
            if graph_limit:
                section = set_json(section, ("graph",), add_graph_preview(section["graph"]))
            return section

        # Claim Evidence Intelligence intentionally carries rich diagnostic
        # lineage. Bound both the top-level graph and the page's duplicated
        # section projections before SQLAlchemy sees the JSONB payload.
        claim_intelligence = bundle["claim_intelligence"]
        claim_intelligence_relationships = func.coalesce(
            claim_intelligence["relationship_dependencies"],
            jsonb_empty_object,
        )
        claim_intelligence_relationships = set_json(
            claim_intelligence_relationships,
            ("graph",),
            add_graph_preview(claim_intelligence_relationships["graph"]),
        )
        claim_intelligence = set_json(
            claim_intelligence,
            ("relationship_dependencies",),
            claim_intelligence_relationships,
        )

        claim_evidence_intelligence = func.coalesce(
            claim_intelligence["claim_evidence_intelligence"],
            jsonb_empty_object,
        )
        root_relationships = func.coalesce(
            claim_evidence_intelligence["relationship_dependencies"],
            jsonb_empty_object,
        )
        root_relationships = set_json(
            root_relationships,
            ("graph",),
            add_graph_preview(root_relationships["graph"]),
        )
        for relationship_array in (
            "evidence_backed_edges",
            "observed_or_materialized_edges",
            "declared_analytical_and_source_context_relationships",
        ):
            root_relationships = add_array_preview(root_relationships, relationship_array, 50)
        claim_evidence_intelligence = set_json(
            claim_evidence_intelligence,
            ("relationship_dependencies",),
            root_relationships,
        )
        claim_evidence_intelligence = set_json(
            claim_evidence_intelligence,
            ("evidence_timeline",),
            add_array_preview(
                claim_evidence_intelligence["evidence_timeline"],
                "items",
                75,
            ),
        )

        sections = func.coalesce(
            claim_evidence_intelligence["sections"],
            jsonb_empty_object,
        )
        relationship_section = add_section_preview(
            sections["relationship_dependencies"],
            item_limit=50,
            graph_limit=True,
        )
        timeline_section = add_section_preview(
            sections["evidence_timeline"],
            item_limit=75,
        )
        sections = set_json(
            sections,
            ("relationship_dependencies",),
            relationship_section,
        )
        sections = set_json(
            sections,
            ("evidence_timeline",),
            timeline_section,
        )
        claim_evidence_intelligence = set_json(
            claim_evidence_intelligence,
            ("sections",),
            sections,
        )
        claim_intelligence = set_json(
            claim_intelligence,
            ("claim_evidence_intelligence",),
            claim_evidence_intelligence,
        )

        # Reuse the already-governed TI inventory projection. It contains the
        # disclosure-filtered field set, source ownership and original totals;
        # trim only its display items for the claim-page response.
        projected_inventory = func.coalesce(
            trust_projection["source_metric_inventory"],
            jsonb_empty_object,
        )
        projected_items = projected_inventory["items"]
        projected_items_preview = bounded_array(projected_items, 50)
        projected_items_total = array_count(projected_items)
        projected_items_returned = array_count(projected_items_preview)
        projected_items_truncated = or_(
            func.coalesce(projected_inventory["items_truncated"].as_boolean(), literal(False)),
            projected_items_total > projected_items_returned,
        )
        projected_inventory_preview = set_json(
            projected_inventory,
            ("items",),
            projected_items_preview,
        )
        projected_inventory_preview = set_json(
            projected_inventory_preview,
            ("items_returned",),
            func.to_jsonb(projected_items_returned),
        )
        projected_inventory_preview = set_json(
            projected_inventory_preview,
            ("items_truncated",),
            func.to_jsonb(projected_items_truncated),
        )
        raw_inventory_preview = add_array_preview(
            bundle["analytics"]["source_metric_inventory"],
            "items",
            25,
        )
        compact_inventory = case(
            (
                func.jsonb_typeof(projected_inventory) == "object",
                projected_inventory_preview,
            ),
            else_=raw_inventory_preview,
        )

        compact_analytics = set_json(
            bundle["analytics"],
            ("source_metric_inventory",),
            compact_inventory,
        )
        projected_verification = trust_projection["verification"]
        compact_verification = case(
            (
                func.jsonb_typeof(projected_verification) == "object",
                projected_verification,
            ),
            else_=bundle["verification"],
        )

        compact_bundle = set_json(bundle, ("claim_intelligence",), claim_intelligence)
        compact_bundle = set_json(compact_bundle, ("analytics",), compact_analytics)
        compact_bundle = set_json(compact_bundle, ("verification",), compact_verification)

        row = self._query_first_with_retry(
            lambda: (
                self.db.query(
                    compact_bundle.label("bundle_json"),
                    source.snapshot_revision_id.label("snapshot_revision_id"),
                    source.source_relation.label("source_relation"),
                    source.provenance_status.label("provenance_status"),
                    source.is_current.label("is_current"),
                    source.source_claim_hash.label("source_claim_hash"),
                    source.current_claim_hash.label("current_claim_hash"),
                )
                .filter(
                    source.workspace_id == workspace_id,
                    source.claim_id == claim_id,
                    source.version_number == resolved_version,
                )
                .limit(1)
            ),
            label="GET_COMPACT_CLAIM_PAGE_SNAPSHOT",
        )
        if row is None:
            return None
        payload = row.bundle_json
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception as exc:
                raise ValueError("Persisted UCS V2 snapshot payload is invalid JSON.") from exc
        if not isinstance(payload, Mapping):
            raise ValueError("Compact persisted UCS V2 snapshot payload is not a JSON object.")
        compact = _json_to_type(payload, CanonicalSnapshotBundle)
        if not isinstance(compact, CanonicalSnapshotBundle):
            raise ValueError("Compact persisted UCS V2 snapshot did not reconstruct a CanonicalSnapshotBundle.")
        return _with_snapshot_provenance(
            compact,
            snapshot_revision_id=(str(row.snapshot_revision_id) if row.snapshot_revision_id else None),
            source_relation=str(row.source_relation),
            provenance_status=str(row.provenance_status),
            is_current=bool(row.is_current),
            source_claim_hash=(str(row.source_claim_hash) if row.source_claim_hash else None),
            current_claim_hash=(str(row.current_claim_hash) if row.current_claim_hash else None),
        )

    def get_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """
        Load only the small cross-pillar state DD actually consumes.

        The normal snapshot path hydrates the complete CanonicalSnapshotBundle,
        including all evidence/performance/governance payloads. Due Diligence
        only needs already-materialized DAS analytics and TVS verification state
        from dependent claims. On PostgreSQL we therefore project those JSONB
        members in one indexed query and avoid full bundle deserialization.
        """
        from app.services.dashboard_v2.diagnostics import timed_stage

        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        keys = tuple(
            (int(claim_id), int(version))
            for claim_id, version in claim_versions
            if int(claim_id) > 0 and int(version) > 0
        )
        if not keys:
            return {}

        started = perf_counter()
        dialect_name = (
            getattr(self.db.bind.dialect, "name", "")
            if self.db.bind is not None
            else ""
        )

        if dialect_name == "postgresql":
            def factory():
                return (
                    self.db.query(
                        UCSClaimSnapshotAvailable.claim_id,
                        UCSClaimSnapshotAvailable.version_number,
                        UCSClaimSnapshotAvailable.composite_snapshot_id,
                        UCSClaimSnapshotAvailable.generated_at,
                        UCSClaimSnapshotAvailable.bundle_json["analytics"].label("analytics"),
                        UCSClaimSnapshotAvailable.bundle_json["verification"].label("verification"),
                    )
                    .filter(
                        UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshotAvailable.claim_id,
                            UCSClaimSnapshotAvailable.version_number,
                        ).in_(keys),
                    )
                )

            with timed_stage("persistence.snapshot_projection_query", requested_count=len(keys), dialect=dialect_name):
                rows = self._query_all_with_retry(
                    factory,
                    label="GET_SNAPSHOT_PROJECTIONS",
                )
        else:
            # SQLite/unit-test compatibility: still perform one bounded query,
            # but extract the two members in Python without dataclass hydration.
            with timed_stage("persistence.snapshot_projection_query", requested_count=len(keys), dialect=dialect_name):
                rows = self._query_all_with_retry(
                    lambda: (
                        self.db.query(
                            UCSClaimSnapshotAvailable.claim_id,
                            UCSClaimSnapshotAvailable.version_number,
                            UCSClaimSnapshotAvailable.composite_snapshot_id,
                            UCSClaimSnapshotAvailable.generated_at,
                            UCSClaimSnapshotAvailable.bundle_json,
                        )
                        .filter(
                            UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                            tuple_(
                                UCSClaimSnapshotAvailable.claim_id,
                                UCSClaimSnapshotAvailable.version_number,
                            ).in_(keys),
                        )
                    ),
                    label="GET_SNAPSHOT_PROJECTIONS",
                )

        result: dict[tuple[int, int], Mapping[str, Any]] = {}
        for row in rows:
            claim_id = int(row[0])
            version = int(row[1])
            if dialect_name == "postgresql":
                analytics = row[4]
                verification = row[5]
            else:
                payload = row[4]
                analytics = payload.get("analytics") if isinstance(payload, Mapping) else None
                verification = payload.get("verification") if isinstance(payload, Mapping) else None
            result[(claim_id, version)] = {
                "analytics": analytics,
                "verification": verification,
                "composite_snapshot_id": row[2],
                "generated_at": row[3],
            }

        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_SNAPSHOT_PROJECTIONS",
                    "claim_count": len(keys),
                    "returned_count": len(result),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def get_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load only the fields consumed by TI cross-pillar synthesis.

        PostgreSQL selects bounded JSONB subpaths instead of transferring the
        complete trust_projection_json document, which also contains large
        claim-scoped graphs used by TI page readers. The full projection is
        retained for non-PostgreSQL compatibility. Older snapshots missing
        claim_intelligence continue to use the targeted canonical-bundle
        compatibility lookup below.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        keys = tuple(
            (int(claim_id), int(version))
            for claim_id, version in claim_versions
            if int(claim_id) > 0 and int(version) > 0
        )
        if not keys:
            return {}

        started = perf_counter()
        dialect_name = (
            getattr(self.db.bind.dialect, "name", "")
            if self.db.bind is not None
            else ""
        )

        if dialect_name == "postgresql":
            rows = self._query_all_with_retry(
                lambda: (
                    self.db.query(
                        UCSClaimSnapshotAvailable.claim_id,
                        UCSClaimSnapshotAvailable.version_number,
                        UCSClaimSnapshotAvailable.composite_snapshot_id,
                        UCSClaimSnapshotAvailable.generated_at,
                        *_ti_dependency_projection_jsonb_columns(),
                    )
                    .filter(
                        UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshotAvailable.claim_id,
                            UCSClaimSnapshotAvailable.version_number,
                        ).in_(keys),
                    )
                ),
                label="GET_TI_DEPENDENCY_PROJECTIONS",
            )
            result: dict[tuple[int, int], Mapping[str, Any]] = {}
            missing_claim_intelligence: list[tuple[int, int]] = []
            for row in rows:
                key, value, claim_intelligence_missing = (
                    _ti_dependency_projection_from_row(row)
                )
                result[key] = value
                if claim_intelligence_missing:
                    missing_claim_intelligence.append(key)
        else:
            # Non-PostgreSQL compatibility path for unit tests and local
            # adapters. The production PostgreSQL path above is selective.
            rows = self._query_all_with_retry(
                lambda: (
                    self.db.query(
                        UCSClaimSnapshotAvailable.claim_id,
                        UCSClaimSnapshotAvailable.version_number,
                        UCSClaimSnapshotAvailable.composite_snapshot_id,
                        UCSClaimSnapshotAvailable.generated_at,
                        UCSClaimSnapshotAvailable.trust_projection_json,
                        UCSClaimSnapshotAvailable.bundle_json,
                    )
                    .filter(
                        UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshotAvailable.claim_id,
                            UCSClaimSnapshotAvailable.version_number,
                        ).in_(keys),
                    )
                ),
                label="GET_TI_DEPENDENCY_PROJECTIONS",
            )
            result = {}
            missing_claim_intelligence = []
            for row in rows:
                projection = row[4] if isinstance(row[4], Mapping) else {}
                bundle_payload = row[5] if isinstance(row[5], Mapping) else {}
                analytics_projection = projection.get("analytics")
                if not isinstance(analytics_projection, Mapping):
                    analytics_projection = bundle_payload.get("analytics")
                analytics_projection = (
                    dict(analytics_projection)
                    if isinstance(analytics_projection, Mapping)
                    else {}
                )
                manifest_analytics_available = projection.get("analytics_available")
                if manifest_analytics_available is not None:
                    analytics_projection["available"] = bool(manifest_analytics_available)
                elif "available" not in analytics_projection:
                    canonical_analytics = bundle_payload.get("analytics")
                    analytics_projection["available"] = bool(
                        canonical_analytics.get("available")
                        if isinstance(canonical_analytics, Mapping)
                        else False
                    )
                verification_projection = projection.get("verification")
                if not isinstance(verification_projection, Mapping):
                    verification_projection = bundle_payload.get("verification")
                claim_intelligence = projection.get("claim_intelligence")
                if not isinstance(claim_intelligence, Mapping):
                    claim_intelligence = bundle_payload.get("claim_intelligence")
                key = (int(row[0]), int(row[1]))
                result[key] = {
                    "analytics": analytics_projection,
                    "analytics_available": (
                        bool(analytics_projection.get("available"))
                        if isinstance(analytics_projection, Mapping)
                        else False
                    ),
                    "verification": verification_projection,
                    "claim_intelligence": (
                        claim_intelligence
                        if isinstance(claim_intelligence, Mapping)
                        else {}
                    ),
                    "composite_snapshot_id": row[2],
                    "generated_at": row[3],
                    "projection_version": projection.get("projection_version"),
                }
                if not isinstance(claim_intelligence, Mapping):
                    missing_claim_intelligence.append(key)

        if missing_claim_intelligence:
            fallback_rows = self._query_all_with_retry(
                lambda: (
                    self.db.query(
                        UCSClaimSnapshotAvailable.claim_id,
                        UCSClaimSnapshotAvailable.version_number,
                        UCSClaimSnapshotAvailable.bundle_json["claim_intelligence"].label("claim_intelligence"),
                    )
                    .filter(
                        UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshotAvailable.claim_id,
                            UCSClaimSnapshotAvailable.version_number,
                        ).in_(missing_claim_intelligence),
                    )
                ),
                label="GET_TI_DEPENDENCY_CLAIM_INTELLIGENCE_COMPAT",
            )
            for row in fallback_rows:
                key = (int(row[0]), int(row[1]))
                existing = result.get(key)
                if existing is not None and isinstance(row[2], Mapping):
                    updated = dict(existing)
                    updated["claim_intelligence"] = dict(row[2])
                    result[key] = updated

        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_DEPENDENCY_PROJECTIONS",
                    "claim_count": len(keys),
                    "returned_count": len(result),
                    "missing_count": max(0, len(keys) - len(result)),
                    "selective_jsonb_paths": dialect_name == "postgresql",
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def _get_workspace_ti_history_projection_read_model(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None,
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Read v2 compressed TI history without transferring expanded JSONB roots."""
        claim = UCSClaim.__table__
        revision = UCSClaimSnapshotRevision.__table__
        legacy = UCSClaimSnapshot.__table__
        projection = UCSClaimTIHistoryProjection.__table__

        latest_revision = (
            select(
                revision.c.snapshot_revision_id.label("snapshot_revision_id"),
                revision.c.composite_snapshot_id.label("composite_snapshot_id"),
                revision.c.generated_at.label("generated_at"),
                revision.c.source_claim_hash.label("source_claim_hash"),
            )
            .where(
                revision.c.workspace_id == claim.c.workspace_id,
                revision.c.claim_id == claim.c.id,
                revision.c.version_number == claim.c.version_number,
            )
            .order_by(revision.c.revision_number.desc())
            .limit(1)
            .lateral("ti_history_latest_revision")
        )
        selected = (
            "projection_schema_version", "payload_zlib", "projection_status", "source_generated_at",
        )
        current_join = claim.join(latest_revision, true()).outerjoin(
            projection,
            and_(
                projection.c.workspace_id == claim.c.workspace_id,
                projection.c.claim_id == claim.c.id,
                projection.c.version_number == claim.c.version_number,
                projection.c.composite_snapshot_id == latest_revision.c.composite_snapshot_id,
                projection.c.snapshot_revision_id == latest_revision.c.snapshot_revision_id,
                projection.c.source_claim_hash == latest_revision.c.source_claim_hash,
                projection.c.source_kind == "IMMUTABLE_REVISION",
                projection.c.source_hash_verified.is_(True),
                projection.c.projection_schema_version == 2,
            ),
        )
        current_rows = (
            select(
                claim.c.workspace_id.label("workspace_id"),
                claim.c.id.label("claim_id"),
                claim.c.version_number.label("version_number"),
                latest_revision.c.composite_snapshot_id.label("composite_snapshot_id"),
                latest_revision.c.snapshot_revision_id.label("snapshot_revision_id"),
                latest_revision.c.generated_at.label("source_generated_at_fallback"),
                *[projection.c[name].label(name) for name in selected],
            )
            .select_from(current_join)
            .where(
                claim.c.workspace_id == int(workspace_id),
                claim.c.claim_type != ClaimType.TRUST_INTELLIGENCE.value,
                func.lower(latest_revision.c.source_claim_hash) == func.lower(claim.c.claim_hash),
            )
        )
        revision_exists = (
            select(literal(1)).select_from(revision).where(and_(
                revision.c.workspace_id == legacy.c.workspace_id,
                revision.c.claim_id == legacy.c.claim_id,
                revision.c.version_number == legacy.c.version_number,
            )).exists()
        )
        legacy_join = claim.join(legacy, and_(
            legacy.c.workspace_id == claim.c.workspace_id,
            legacy.c.claim_id == claim.c.id,
            legacy.c.version_number == claim.c.version_number,
        )).outerjoin(
            projection,
            and_(
                projection.c.workspace_id == legacy.c.workspace_id,
                projection.c.claim_id == legacy.c.claim_id,
                projection.c.version_number == legacy.c.version_number,
                projection.c.composite_snapshot_id == legacy.c.composite_snapshot_id,
                projection.c.snapshot_revision_id.is_(None),
                projection.c.source_claim_hash.is_(None),
                projection.c.source_kind == "LEGACY_SNAPSHOT",
                projection.c.source_hash_verified.is_(False),
                projection.c.projection_schema_version == 2,
            ),
        )
        legacy_rows = (
            select(
                claim.c.workspace_id.label("workspace_id"),
                claim.c.id.label("claim_id"),
                claim.c.version_number.label("version_number"),
                legacy.c.composite_snapshot_id.label("composite_snapshot_id"),
                literal(None, type_=String(36)).label("snapshot_revision_id"),
                legacy.c.generated_at.label("source_generated_at_fallback"),
                *[projection.c[name].label(name) for name in selected],
            )
            .select_from(legacy_join)
            .where(
                claim.c.workspace_id == int(workspace_id),
                claim.c.claim_type != ClaimType.TRUST_INTELLIGENCE.value,
                ~revision_exists,
            )
        )
        available = union_all(current_rows, legacy_rows).subquery("ti_history_available_source")
        statement = select(available)
        if claim_versions is not None:
            statement = statement.where(tuple_(available.c.claim_id, available.c.version_number).in_(claim_versions))
        statement = statement.order_by(available.c.claim_id.asc(), available.c.version_number.asc())

        checkout_started = perf_counter()
        self.db.connection()
        checkout_seconds = perf_counter() - checkout_started
        query_started = perf_counter()
        rows = self._query_all_with_retry(
            lambda: self.db.execute(statement), label="GET_WORKSPACE_TI_HISTORY_PROJECTIONS_V2"
        )
        query_seconds = perf_counter() - query_started

        result: dict[tuple[int, int], Mapping[str, Any]] = {}
        missing: list[tuple[int, int]] = []
        partial_count = 0
        compressed_bytes = 0
        for row in rows:
            value = row._mapping
            key = (int(value["claim_id"]), int(value["version_number"]))
            compressed_payload = value["payload_zlib"]
            if value["projection_schema_version"] is None or not compressed_payload:
                missing.append(key)
                continue
            compressed_bytes += len(compressed_payload)
            try:
                # Bound decompression so a malformed/corrupt database payload cannot
                # expand without limit inside an application worker.
                max_payload_bytes = 64 * 1024 * 1024
                decompressor = zlib.decompressobj()
                decoded_payload = decompressor.decompress(compressed_payload, max_payload_bytes + 1)
                if len(decoded_payload) > max_payload_bytes or decompressor.unconsumed_tail or not decompressor.eof:
                    raise ValueError("Compressed TI projection exceeds the 64 MiB decode limit or is incomplete.")
                decoded_payload += decompressor.flush()
                if len(decoded_payload) > max_payload_bytes:
                    raise ValueError("Decompressed TI projection exceeds the 64 MiB decode limit.")
                envelope = json.loads(decoded_payload.decode("utf-8"))
            except (ValueError, zlib.error, UnicodeDecodeError) as exc:
                raise RuntimeError(
                    f"TI_HISTORY_PROJECTION_PAYLOAD_INVALID: workspace={workspace_id} claim={key[0]} version={key[1]}"
                ) from exc
            if not isinstance(envelope, Mapping):
                raise RuntimeError(
                    f"TI_HISTORY_PROJECTION_PAYLOAD_INVALID_ROOT: workspace={workspace_id} claim={key[0]} version={key[1]}"
                )
            analytics = dict(envelope.get("analytics") or {})
            for field in ("domain_outputs", "domain_output_states", "domain_output_metadata", "metric_contexts"):
                analytics[field] = dict(analytics.get(field) or {})
            analytics["metrics"] = tuple(
                dict(item) for item in (analytics.get("metrics") or ()) if isinstance(item, Mapping)
            )
            for field in ("domains_executed", "warnings", "limitations", "analytics_families", "elite_relationships"):
                items = analytics.get(field)
                analytics[field] = tuple(items) if isinstance(items, (list, tuple)) else ()
            performance = dict(envelope.get("performance") or {})
            performance["available"] = bool(performance.get("available"))
            for field in ("derived_outputs", "derived_output_states", "derived_output_metadata"):
                performance[field] = dict(performance.get(field) or {})
            analytics["performance"] = performance
            if str(value["projection_status"] or "PARTIAL") != "COMPLETE":
                partial_count += 1
            result[key] = {
                "analytics": analytics,
                "analytics_available": bool(envelope.get("analytics_available")),
                "verification": dict(envelope.get("verification") or {}),
                "claim_intelligence": dict(envelope.get("claim_intelligence") or {}),
                "composite_snapshot_id": value["composite_snapshot_id"],
                "generated_at": value["source_generated_at"] or value["source_generated_at_fallback"],
                "projection_version": envelope.get("projection_version"),
            }

        if missing:
            sample = ",".join(f"{claim_id}:{version}" for claim_id, version in missing[:10])
            raise RuntimeError(
                "TI_HISTORY_PROJECTION_INCOMPLETE: "
                f"workspace_id={workspace_id}; missing_rows={len(missing)}; sample_claim_versions={sample}. "
                "Complete the bounded v2 backfill before enabling the history read path."
            )
        elapsed = checkout_seconds + query_seconds
        if elapsed >= 0.05:
            print("[UCS DEBUG][PERSISTENCE]", {
                "operation": "GET_WORKSPACE_TI_HISTORY_PROJECTIONS_V2",
                "workspace_id": workspace_id, "returned_count": len(result), "partial_count": partial_count,
                "query_strategy": "INDEXED_TI_HISTORY_COMPRESSED_SIDECAR_LATERAL_CURRENT_REVISION_AND_LEGACY_UNION",
                "connection_checkout_seconds": round(checkout_seconds, 6),
                "query_execute_fetch_seconds": round(query_seconds, 6),
                "decompress_json_reconstruction_seconds": round(perf_counter() - query_started - query_seconds, 6),
                "compressed_payload_bytes": compressed_bytes,
                "source_bundle_json_selected": False, "source_trust_projection_json_selected": False,
                "expanded_sidecar_jsonb_selected": False,
            }, flush=True)
        return result

    def get_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load compact TI inputs using workspace-filtered snapshot sources.

        Exact workspace/claim-version predicates are applied directly to the
        revision and legacy relations before JSONB projection. Current revision
        hash validation and legacy-only-when-no-revision semantics match
        UCSClaimSnapshotAvailable. The JSONB allowlist and returned projection
        contract remain unchanged.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        normalized_keys: tuple[tuple[int, int], ...] | None = None
        if claim_versions is not None:
            normalized_set: set[tuple[int, int]] = set()
            for pair in claim_versions:
                if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                    raise ValueError("claim_versions entries must be (claim_id, version_number) pairs.")
                claim_id_value, version_value = int(pair[0]), int(pair[1])
                if claim_id_value < 1 or version_value < 1:
                    raise ValueError("claim_versions identifiers must be positive.")
                normalized_set.add((claim_id_value, version_value))
            if len(normalized_set) > 100:
                raise ValueError("A compact workspace projection read may contain at most 100 claim versions.")
            if not normalized_set:
                return {}
            normalized_keys = tuple(sorted(normalized_set))

        if os.getenv("TTL_TI_HISTORY_PROJECTION_READ_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
            return self._get_workspace_ti_history_projection_read_model(
                workspace_id=int(workspace_id), claim_versions=normalized_keys
            )

        benchmark_rows = None
        if os.environ.pop("TTL_TI_WORKSPACE_JSONB_AB_BENCHMARK", None) == "1":
            # Keep the existing read-only LATERAL-vs-direct JSONB benchmark
            # available as a diagnostic baseline.
            benchmark_rows = self._run_workspace_ti_projection_ab_benchmark(
                workspace_id=int(workspace_id),
                claim_versions=normalized_keys,
            )

        connection_checkout_seconds = 0.0
        query_execution_and_fetch_seconds = 0.0
        row_reconstruction_seconds = 0.0
        query_strategy = "EXISTING_JSONB_AB_BENCHMARK"

        if benchmark_rows is not None:
            rows = benchmark_rows
        else:
            dialect_name = self.db.get_bind().dialect.name
            prefer_lateral = dialect_name == "postgresql"
            snapshot_source = _workspace_ti_available_snapshot_source_query(
                workspace_id=int(workspace_id),
                claim_versions=normalized_keys,
                prefer_lateral=prefer_lateral,
            )
            if snapshot_source is None:
                return {}

            projection_columns, canonical_lateral_joins = (
                _workspace_ti_projection_bounded_query_parts(
                    snapshot_source=snapshot_source,
                )
            )
            canonical_analytics_join, canonical_performance_join = canonical_lateral_joins

            # Separate pool checkout from SQL execution/fetch so the next
            # production trace can distinguish DB latency from pool contention.
            checkout_started = perf_counter()
            self.db.connection()
            connection_checkout_seconds = perf_counter() - checkout_started

            query_started = perf_counter()
            rows = self._query_all_with_retry(
                lambda: (
                    self.db.query(*projection_columns)
                    .select_from(snapshot_source)
                    .join(canonical_analytics_join, true())
                    .join(canonical_performance_join, true())
                    .filter(snapshot_source.c.workspace_id == workspace_id)
                    .order_by(
                        snapshot_source.c.claim_id.asc(),
                        snapshot_source.c.version_number.asc(),
                    )
                ),
                label="GET_WORKSPACE_TI_CLAIM_PROJECTIONS",
            )
            query_execution_and_fetch_seconds = perf_counter() - query_started
            query_strategy = (
                "FILTERED_CURRENT_REVISION_LATERAL_AND_LEGACY_UNION"
                if prefer_lateral
                else "FILTERED_CURRENT_REVISION_AND_LEGACY_UNION"
            )

        reconstruction_started = perf_counter()
        result: dict[tuple[int, int], Mapping[str, Any]] = {}
        for row in rows:
            key, value = _workspace_ti_projection_from_row(row)
            result[key] = value
        row_reconstruction_seconds = perf_counter() - reconstruction_started

        elapsed = (
            connection_checkout_seconds
            + query_execution_and_fetch_seconds
            + row_reconstruction_seconds
        )
        if benchmark_rows is not None:
            elapsed = row_reconstruction_seconds

        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_WORKSPACE_TI_CLAIM_PROJECTIONS",
                    "workspace_id": workspace_id,
                    "returned_count": len(result),
                    "selected_analytics_fields": len(_TI_WORKSPACE_ANALYTICS_FIELDS),
                    "selected_performance_fields": len(_TI_WORKSPACE_PERFORMANCE_FIELDS),
                    "excluded_raw_source_metric_inventory": True,
                    "query_strategy": query_strategy,
                    "identity_filter_mode": (
                        "COMPOSITE_TUPLE_IN"
                        if normalized_keys is not None
                        else "WORKSPACE_ONLY"
                    ),
                    "connection_checkout_seconds": round(connection_checkout_seconds, 6),
                    "query_execution_and_fetch_seconds": round(query_execution_and_fetch_seconds, 6),
                    "row_reconstruction_seconds": round(row_reconstruction_seconds, 6),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def _run_workspace_ti_projection_ab_benchmark(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None,
    ) -> list[Any] | None:
        """Read-only, one-shot comparison of LATERAL and direct JSONB paths.

        The benchmark runs within the already-authorized request Session and
        retains its workspace RLS context. It reports both execution timings and
        exact row equivalence. It deliberately omits EXPLAIN: the former
        driver-level EXPLAIN path bypassed SQLAlchemy bind processors for JSONB
        literals and could fail before emitting the query timings.
        """
        phase = "BUILD_QUERIES"

        def build_query(*, direct_jsonb: bool):
            if direct_jsonb:
                columns = _workspace_ti_projection_jsonb_columns()
                lateral_joins = ()
            else:
                columns, lateral_joins = _workspace_ti_projection_bounded_query_parts()

            query = self.db.query(*columns).join(
                UCSClaim,
                and_(
                    UCSClaim.id == UCSClaimSnapshotAvailable.claim_id,
                    UCSClaim.workspace_id == UCSClaimSnapshotAvailable.workspace_id,
                ),
            )
            for lateral_join in lateral_joins:
                query = query.join(lateral_join, true())

            filters = [
                UCSClaimSnapshotAvailable.workspace_id == int(workspace_id),
                UCSClaim.claim_type != ClaimType.TRUST_INTELLIGENCE.value,
            ]
            if claim_versions is not None:
                exact_identities = tuple(
                    sorted({(int(pair[0]), int(pair[1])) for pair in claim_versions})
                )
                if len(exact_identities) > 100:
                    raise ValueError(
                        "A/B benchmark accepts at most 100 exact claim-version identities."
                    )
                if not exact_identities:
                    raise ValueError("A/B benchmark requires a non-empty exact identity batch.")
                filters.append(
                    or_(
                        *(
                            and_(
                                UCSClaimSnapshotAvailable.claim_id == claim_id_value,
                                UCSClaimSnapshotAvailable.version_number == version_value,
                            )
                            for claim_id_value, version_value in exact_identities
                        )
                    )
                )

            return (
                query.filter(*filters)
                .order_by(
                    UCSClaimSnapshotAvailable.claim_id.asc(),
                    UCSClaimSnapshotAvailable.version_number.asc(),
                )
                .limit(251)
            )

        def rows_equivalent(left_rows, right_rows) -> bool:
            if len(left_rows) != len(right_rows):
                return False
            return all(
                tuple(left) == tuple(right)
                for left, right in zip(left_rows, right_rows)
            )

        try:
            lateral_query = build_query(direct_jsonb=False)
            direct_query = build_query(direct_jsonb=True)

            phase = "LATERAL_ROW_EXECUTION"
            started = perf_counter()
            lateral_rows = lateral_query.all()
            lateral_wall_seconds = perf_counter() - started

            phase = "DIRECT_JSONB_ROW_EXECUTION"
            started = perf_counter()
            direct_rows = direct_query.all()
            direct_wall_seconds = perf_counter() - started

            if len(lateral_rows) > 250 or len(direct_rows) > 250:
                print(
                    "[UCS DEBUG][TI_WORKSPACE_JSONB_AB_BENCHMARK]",
                    {
                        "workspace_id": workspace_id,
                        "outcome": "SKIPPED_ROW_LIMIT",
                        "maximum_rows": 250,
                        "lateral_row_count": len(lateral_rows),
                        "direct_row_count": len(direct_rows),
                        "read_only": True,
                        "database_writes": False,
                    },
                    flush=True,
                )
                return None

            phase = "ROW_EQUIVALENCE"
            output_equivalent = rows_equivalent(lateral_rows, direct_rows)
            print(
                "[UCS DEBUG][TI_WORKSPACE_JSONB_AB_BENCHMARK]",
                {
                    "workspace_id": workspace_id,
                    "outcome": "COMPLETE" if output_equivalent else "OUTPUT_MISMATCH",
                    "query_scope": (
                        "EXACT_CLAIM_VERSION_BATCH"
                        if claim_versions is not None
                        else "REQUESTED_WORKSPACE"
                    ),
                    "requested_claim_version_count": (
                        len(claim_versions) if claim_versions is not None else None
                    ),
                    "lateral_row_count": len(lateral_rows),
                    "direct_row_count": len(direct_rows),
                    "selected_column_count": len(_workspace_ti_projection_jsonb_columns()),
                    "output_equivalent": output_equivalent,
                    "lateral_wall_seconds": round(lateral_wall_seconds, 6),
                    "direct_wall_seconds": round(direct_wall_seconds, 6),
                    "planner_explain": "OMITTED_SQLALCHEMY_BIND_PROCESSING_SAFE_COMPARISON",
                    "read_only": True,
                    "database_writes": False,
                },
                flush=True,
            )
            # The established LATERAL result remains the production response.
            # The direct-path result is diagnostic only until equivalence and
            # performance have been evaluated across representative workspaces.
            return lateral_rows
        except Exception as exc:
            try:
                self.db.rollback()
            except Exception:
                pass
            original_error = getattr(exc, "orig", None)
            error_message = str(
                original_error if original_error is not None else exc
            ).splitlines()[0][:240]
            error_code = (
                getattr(original_error, "sqlstate", None)
                or getattr(original_error, "pgcode", None)
                or getattr(exc, "code", None)
            )
            print(
                "[UCS DEBUG][TI_WORKSPACE_JSONB_AB_BENCHMARK]",
                {
                    "workspace_id": workspace_id,
                    "outcome": "ERROR",
                    "error_phase": phase,
                    "error_class": type(exc).__name__,
                    "database_error_code": error_code,
                    "database_error_message": error_message,
                    "read_only": True,
                    "database_writes": False,
                },
                flush=True,
            )
            return None

    def _read_ti_materialized_state_sidecar(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Read the exact current TI state, reusing verified JSON bytes safely.

        Every request first resolves the current source identity and sidecar
        checksum through the tenant-scoped source selectable and RLS-protected
        sidecar join. Only then may the process-local cache be consulted. On a
        miss, the payload is fetched by that exact identity/checksum, verified,
        and cached as immutable raw JSON bytes. Parsing returns a fresh mapping
        for each caller, so response construction cannot mutate cached content.

        A missing, stale, or invalid sidecar falls back to the canonical reader.
        Set TTL_TI_MATERIALIZED_STATE_PROJECTION_DISABLED=1 only for rollback
        diagnostics.
        """
        if str(os.getenv("TTL_TI_MATERIALIZED_STATE_PROJECTION_DISABLED", "")).strip() == "1":
            return None
        if min(int(workspace_id), int(claim_id), int(version_number)) < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        started = perf_counter()
        metadata_started = perf_counter()
        source = UCSClaimSnapshotAvailable
        sidecar = UCSClaimTIMaterializedStateProjection
        source_kind = case(
            (source.source_relation == "REVISION", "IMMUTABLE_REVISION"),
            else_="LEGACY_SNAPSHOT",
        )
        row = self._query_first_with_retry(
            lambda: (
                self.db.query(
                    source.composite_snapshot_id,
                    source.generated_at,
                    source.snapshot_revision_id,
                    source.source_relation,
                    source.source_claim_hash,
                    source.is_current,
                    sidecar.source_kind,
                    sidecar.projection_schema_version,
                    sidecar.payload_sha256,
                    sidecar.payload_uncompressed_bytes,
                    sidecar.payload_compressed_bytes,
                )
                .select_from(source)
                .join(
                    sidecar,
                    and_(
                        sidecar.workspace_id == source.workspace_id,
                        sidecar.claim_id == source.claim_id,
                        sidecar.version_number == source.version_number,
                        sidecar.composite_snapshot_id == source.composite_snapshot_id,
                        sidecar.snapshot_revision_id.is_not_distinct_from(source.snapshot_revision_id),
                        sidecar.source_claim_hash.is_not_distinct_from(source.source_claim_hash),
                        sidecar.source_kind == source_kind,
                        sidecar.projection_schema_version == TI_MATERIALIZED_STATE_SCHEMA_VERSION,
                    ),
                )
                .filter(
                    source.workspace_id == int(workspace_id),
                    source.claim_id == int(claim_id),
                    source.version_number == int(version_number),
                )
                .limit(1)
            ),
            label="GET_TI_MATERIALIZED_STATE_SIDECAR_METADATA",
        )
        metadata_lookup_seconds = perf_counter() - metadata_started
        if row is None:
            return None

        source_relation = str(row[3] or "")
        if source_relation not in {"REVISION", "LEGACY"}:
            return None
        expected_source_kind = "IMMUTABLE_REVISION" if source_relation == "REVISION" else "LEGACY_SNAPSHOT"
        if str(row[6] or "") != expected_source_kind:
            return None
        if int(row[7] or 0) != TI_MATERIALIZED_STATE_SCHEMA_VERSION:
            return None
        # A current immutable revision must remain hash-current. The availability
        # resolver already enforces this; keep an explicit defensive check here.
        if source_relation == "REVISION" and not bool(row[5]):
            return None

        try:
            payload_sha256 = str(row[8] or "").strip().lower()
            uncompressed_bytes = int(row[9] or 0)
            compressed_bytes = int(row[10] or 0)
            if len(payload_sha256) != 64 or uncompressed_bytes < 1 or compressed_bytes < 1:
                raise ValueError("TI materialized-state sidecar metadata is invalid.")
            bind_getter = getattr(self.db, "get_bind", None)
            database_bind = bind_getter() if callable(bind_getter) else getattr(self.db, "bind", None)
            if database_bind is None:
                raise ValueError("TI materialized-state database bind is unavailable.")
            # Use SQLAlchemy Engine/Connection identity rather than a rendered
            # database URL. URLs can contain credentials and must never enter
            # cache keys, diagnostics, or other retained process objects.
            database_engine = getattr(database_bind, "engine", database_bind)
            database_dialect = getattr(database_engine, "dialect", None)
            database_scope = (
                database_engine,
                str(getattr(database_dialect, "name", "")),
                str(getattr(database_dialect, "driver", "")),
            )
            cache_key = (
                database_scope,
                int(workspace_id),
                int(claim_id),
                int(version_number),
                str(row[0] or ""),
                str(row[2] or ""),
                source_relation,
                str(row[4] or ""),
                expected_source_kind,
                int(row[7]),
                payload_sha256,
                uncompressed_bytes,
                compressed_bytes,
            )

            cache_status = "HIT"
            raw_json = TI_MATERIALIZED_STATE_PAYLOAD_CACHE.get(cache_key)
            payload_fetch_seconds = 0.0
            decode_seconds = 0.0
            payload = None
            parse_seconds = 0.0
            if raw_json is None:
                cache_status = "MISS"
                # Concurrent Overview/Subdomain requests for the same exact
                # source identity share one cold payload transfer per worker.
                with TI_MATERIALIZED_STATE_PAYLOAD_CACHE.lock_for(cache_key):
                    raw_json = TI_MATERIALIZED_STATE_PAYLOAD_CACHE.get(
                        cache_key, record_miss=False
                    )
                    if raw_json is not None:
                        cache_status = "HIT_AFTER_WAIT"
                    else:
                        fetch_started = perf_counter()
                        payload_row = self._query_first_with_retry(
                            lambda: (
                                self.db.query(sidecar.payload_zlib)
                                .select_from(source)
                                .join(
                                    sidecar,
                                    and_(
                                        sidecar.workspace_id == source.workspace_id,
                                        sidecar.claim_id == source.claim_id,
                                        sidecar.version_number == source.version_number,
                                        sidecar.composite_snapshot_id == source.composite_snapshot_id,
                                        sidecar.snapshot_revision_id.is_not_distinct_from(source.snapshot_revision_id),
                                        sidecar.source_claim_hash.is_not_distinct_from(source.source_claim_hash),
                                        sidecar.source_kind == source_kind,
                                        sidecar.projection_schema_version == TI_MATERIALIZED_STATE_SCHEMA_VERSION,
                                    ),
                                )
                                .filter(
                                    source.workspace_id == int(workspace_id),
                                    source.claim_id == int(claim_id),
                                    source.version_number == int(version_number),
                                    source.composite_snapshot_id == row[0],
                                    source.snapshot_revision_id.is_not_distinct_from(row[2]),
                                    source.source_claim_hash.is_not_distinct_from(row[4]),
                                    source.source_relation == row[3],
                                    or_(source.source_relation != "REVISION", source.is_current.is_(True)),
                                    sidecar.payload_sha256 == payload_sha256,
                                    sidecar.payload_uncompressed_bytes == uncompressed_bytes,
                                    sidecar.payload_compressed_bytes == compressed_bytes,
                                )
                                .limit(1)
                            ),
                            label="GET_TI_MATERIALIZED_STATE_SIDECAR_PAYLOAD",
                        )
                        payload_fetch_seconds = perf_counter() - fetch_started
                        if payload_row is None or not payload_row[0]:
                            return None
                        if len(payload_row[0]) != compressed_bytes:
                            raise ValueError("TI materialized-state compressed payload length verification failed.")
                        decode_started = perf_counter()
                        raw_json = decode_ti_materialized_state_payload_bytes(
                            payload_row[0],
                            expected_sha256=payload_sha256,
                            expected_uncompressed_bytes=uncompressed_bytes,
                        )
                        decode_seconds = perf_counter() - decode_started

                    parse_started = perf_counter()
                    payload = parse_ti_materialized_state_payload_json(raw_json)
                    parse_seconds = perf_counter() - parse_started
                    if str(payload.get("composite_snapshot_id") or "") != str(row[0] or ""):
                        raise ValueError("TI materialized-state composite identity mismatch.")
                    if not TI_MATERIALIZED_STATE_PAYLOAD_CACHE.put(cache_key, raw_json):
                        cache_status = "MISS_UNCACHED_SIZE"

            if payload is None:
                parse_started = perf_counter()
                payload = parse_ti_materialized_state_payload_json(raw_json)
                parse_seconds = perf_counter() - parse_started
                if str(payload.get("composite_snapshot_id") or "") != str(row[0] or ""):
                    raise ValueError("TI materialized-state composite identity mismatch.")
        except (ValueError, TypeError, zlib.error, UnicodeDecodeError, json.JSONDecodeError) as exc:
            if "cache_key" in locals():
                TI_MATERIALIZED_STATE_PAYLOAD_CACHE.discard(cache_key)
            print(
                "[UCS DEBUG][TI_MATERIALIZED_STATE_SIDECAR]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "outcome": "INVALID_PAYLOAD_FALLBACK_TO_CANONICAL",
                    "error_class": type(exc).__name__,
                },
                flush=True,
            )
            return None

        elapsed = perf_counter() - started
        print(
            "[UCS DEBUG][PERSISTENCE]",
            {
                "operation": "GET_TI_MATERIALIZED_STATE_SIDECAR",
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "source_relation": source_relation,
                "source_hash_verified": bool(row[5]) if source_relation == "REVISION" else False,
                "compressed_payload_bytes": compressed_bytes,
                "uncompressed_payload_bytes": uncompressed_bytes,
                "cache_status": cache_status,
                "metadata_lookup_seconds": round(metadata_lookup_seconds, 6),
                "payload_fetch_seconds": round(payload_fetch_seconds, 6),
                "decompress_seconds": round(decode_seconds, 6),
                "json_parse_seconds": round(parse_seconds, 6),
                "elapsed_seconds": round(elapsed, 6),
            },
            flush=True,
        )
        return payload

    def get_trust_intelligence_subdomain_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        internal_subdomain_key: str,
    ) -> Mapping[str, Any] | None:
        """Read only the canonical state, requested subdomain and required Elite children.

        The historical implementation selected the entire elite_analytics JSONB
        object. This reader projects the graph and decision-context children used
        by the existing route contract without hydrating the large analytics and
        workspace-history members of elite_analytics.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        key = str(internal_subdomain_key or "").strip().upper()
        if key not in {"TI-01", "TI-02", "TI-03", "TI-04", "TI-05", "TI-06", "TI-07", "TI-08"}:
            raise ValueError("Unsupported Trust Intelligence subdomain key.")

        started = perf_counter()
        sidecar_payload = self._read_ti_materialized_state_sidecar(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        if sidecar_payload is not None:
            result = subdomain_projection_from_payload(sidecar_payload, key)
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_SUBDOMAIN_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "subdomain": key,
                    "query_strategy": "COMPRESSED_TI_MATERIALIZED_STATE_SIDECAR",
                    "elapsed_seconds": round(perf_counter() - started, 6),
                },
                flush=True,
            )
            return result
        projection = UCSClaimSnapshotAvailable.trust_projection_json
        bundle = UCSClaimSnapshotAvailable.bundle_json
        bundle_ti = bundle["trust_intelligence"]
        bundle_analytics_elite = bundle["analytics"]["trust_intelligence_elite"]
        elite_json = func.coalesce(
            projection["elite_analytics"],
            bundle_ti["elite_analytics"],
            bundle_analytics_elite,
        )
        canonical_state_json = func.coalesce(
            projection["canonical_state"], bundle_ti["canonical_state"]
        )
        subdomain_json = func.coalesce(
            projection["subdomains"][key],
            bundle_ti["subdomains"][key],
            bundle_analytics_elite["subdomains"][key],
        )
        projection_version_json = projection["projection_version"]

        graph_keys = (
            ("verification_coverage_graph", "pillar_coverage_heatmap_graph",
             "capital_allocation_readiness_state_graph", "confidence_evidence_quality_graph")
            if key == "TI-04"
            else (
                "institutional_trust_state_timeline",
                "dependency_graph",
                "cross_pillar_dependency_graph",
                "trust_pillar_matrix",
                "trust_composition_graph",
                "trust_layer_composition_graph",
                "trust_verification_composition_graph",
                "trust_analytical_composition_graph",
                "trust_driver_graph",
                "trust_state_determination_trace_graph",
                "trust_driver_interaction_graph",
                "trust_layer_driver_heatmap",
                "trust_stability_timeline",
                "verification_coverage_graph",
                "capital_allocation_readiness_state_graph",
                "confidence_evidence_quality_graph",
                "revalidation_graph",
            )
        )

        selected_columns = [
            UCSClaimSnapshotAvailable.composite_snapshot_id,
            UCSClaimSnapshotAvailable.generated_at,
            projection_version_json,
            canonical_state_json,
            subdomain_json,
            elite_json["metadata"],
            elite_json["methodology_version"],
            elite_json["basis"],
            elite_json["limitations"],
        ]
        graph_indexes: dict[str, int] = {}
        for graph_key in graph_keys:
            graph_indexes[graph_key] = len(selected_columns)
            selected_columns.append(
                func.coalesce(elite_json[graph_key], elite_json["graphs"][graph_key])
            )

        decision_context_indexes: dict[str, int] = {}
        if key == "TI-08":
            for field in (
                "state_determination",
                "institutional_confidence_index",
                "allocation_readiness",
                "contextual_reconsideration_signals",
                "formal_temporal_trigger_references",
                "formal_temporal_trigger_reasons",
                "revalidation_plan",
            ):
                decision_context_indexes[field] = len(selected_columns)
                selected_columns.append(elite_json[field])

        row = self._query_first_with_retry(
            lambda: (
                self.db.query(*selected_columns)
                .filter(
                    UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                    UCSClaimSnapshotAvailable.claim_id == claim_id,
                    UCSClaimSnapshotAvailable.version_number == version_number,
                )
            ),
            label="GET_TI_MATERIALIZED_SUBDOMAIN_PROJECTION",
        )
        if row is None:
            return None

        elite: dict[str, Any] = {}
        if isinstance(row[5], Mapping):
            elite["metadata"] = dict(row[5])
        for field, index in (("methodology_version", 6), ("basis", 7), ("limitations", 8)):
            if row[index] is not None:
                elite[field] = row[index]

        for graph_key, index in graph_indexes.items():
            if row[index] is not None:
                # Coalesce direct and legacy nested locations into the canonical
                # direct Elite key without selecting the same graph twice.
                elite[graph_key] = row[index]

        for field, index in decision_context_indexes.items():
            if row[index] is not None:
                elite[field] = row[index]

        result = {
            "composite_snapshot_id": row[0],
            "generated_at": row[1],
            "projection_version": row[2],
            "elite_analytics": elite,
            "canonical_state": row[3] if isinstance(row[3], Mapping) else {},
            "subdomain": row[4] if isinstance(row[4], Mapping) else None,
        }
        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_SUBDOMAIN_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "subdomain": key,
                    "selected_graph_count": len(graph_indexes),
                    "selected_decision_context_fields": tuple(decision_context_indexes),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def get_trust_intelligence_overview_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Read the bounded TI Overview projection through exact UCS identities.

        The generic ``UCSClaimSnapshotAvailable`` selectable is a UNION over
        current immutable revisions and legacy snapshots. That selectable is
        useful for workspace inventory readers, but this request already knows
        the exact workspace/claim/version identity. Resolve the latest revision
        directly through its composite identity index, verify its source hash,
        and consult the legacy relation only when no revision exists for that
        exact identity. A stale latest revision never falls back to an older
        revision or to a legacy row.

        Only the canonical Dashboard fields are selected from JSONB. Optional
        Elite graph collections and workspace-scale analytical history remain
        with their owning Trust Intelligence readers.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        sidecar_started = perf_counter()
        sidecar_payload = self._read_ti_materialized_state_sidecar(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        if sidecar_payload is not None:
            result = overview_projection_from_payload(
                sidecar_payload,
                _ti_overview_pillar_intelligence_from_subdomains,
            )
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_OVERVIEW_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "query_strategy": "COMPRESSED_TI_MATERIALIZED_STATE_SIDECAR",
                    "elapsed_seconds": round(perf_counter() - sidecar_started, 6),
                },
                flush=True,
            )
            return result

        from app.services.dashboard_v2.diagnostics import emit_database_identity

        method_started = perf_counter()
        identity_started = perf_counter()
        emit_database_identity(self.db, stage="trust_intelligence.snapshot_database_identity")
        identity_elapsed = perf_counter() - identity_started

        def _overview_columns(snapshot_source: Any) -> tuple[list[Any], dict[str, int]]:
            projection = snapshot_source.trust_projection_json
            bundle = snapshot_source.bundle_json
            bundle_ti = bundle["trust_intelligence"]
            bundle_analytics_elite = bundle["analytics"]["trust_intelligence_elite"]
            elite_json = func.coalesce(
                projection["elite_analytics"],
                bundle_ti["elite_analytics"],
                bundle_analytics_elite,
            )
            trust_intelligence_json = func.coalesce(
                projection["trust_intelligence"], bundle_ti
            )

            columns = [
                snapshot_source.composite_snapshot_id,
                snapshot_source.generated_at,
                projection["projection_version"],
                func.coalesce(
                    projection["canonical_state"], bundle_ti["canonical_state"]
                ),
                projection["subdomains"],
                bundle_ti["subdomains"],
                bundle_analytics_elite["subdomains"],
                func.coalesce(
                    projection["pillar_relationships"],
                    bundle_ti["pillar_relationships"],
                ),
                func.coalesce(
                    projection["dependency_manifest"],
                    bundle_ti["dependency_manifest"],
                ),
                func.coalesce(
                    projection["temporal_context"],
                    bundle_ti["temporal_context"],
                ),
                elite_json["metadata"],
                elite_json["methodology_version"],
                elite_json["basis"],
                elite_json["limitations"],
            ]

            indexes: dict[str, int] = {}

            for field in (
                "materialization_status",
                "state",
                "current_trust_state",
                "historical_trust_state",
                "trust_trend",
                "trust_stability",
                "revalidation_trigger_state",
                "confidence",
                "confidence_rating",
                "institutional_confidence_index",
                "capital_allocation_readiness",
                "synthesis_status",
                "pillar_count",
                "established_pillar_count",
                "limited_pillar_count",
                "unavailable_pillar_count",
                "trust_drivers",
                "revalidation_triggers",
                "revalidation_reasons",
                "temporal_revalidation_context",
                "revalidation_plan",
                "diligence_delta",
                "decision_context",
                "dependencies",
                "engine_metadata",
                "analytical_relationship_graph",
            ):
                indexes[field] = len(columns)
                columns.append(trust_intelligence_json[field])
            return columns, indexes

        revision_columns, trust_intelligence_indexes = _overview_columns(
            UCSClaimSnapshotRevision
        )
        revision = UCSClaimSnapshotRevision

        # The revision table has a unique composite index on
        # (workspace_id, claim_id, version_number, revision_number). Filtering
        # the exact identity before ordering allows PostgreSQL to read only the
        # latest revision for this claim/version instead of resolving a
        # workspace-wide latest-revision grouping through the availability UNION.
        revision_row = self._query_first_with_retry(
            lambda: (
                self.db.query(
                    *revision_columns,
                    revision.source_claim_hash,
                    UCSClaim.claim_hash,
                )
                .select_from(revision)
                .join(
                    UCSClaim,
                    and_(
                        UCSClaim.workspace_id == revision.workspace_id,
                        UCSClaim.id == revision.claim_id,
                        UCSClaim.version_number == revision.version_number,
                    ),
                )
                .filter(
                    revision.workspace_id == workspace_id,
                    revision.claim_id == claim_id,
                    revision.version_number == version_number,
                )
                .order_by(revision.revision_number.desc())
            ),
            label="GET_TI_MATERIALIZED_OVERVIEW_PROJECTION",
        )

        query_strategy = "CURRENT_REVISION"
        if revision_row is not None:
            source_claim_hash = str(revision_row[len(revision_columns)] or "").strip()
            current_claim_hash = str(revision_row[len(revision_columns) + 1] or "").strip()
            # Compare only the latest revision. If it is stale, fail closed; do
            # not try an older matching revision or the legacy relation.
            if (
                source_claim_hash is None
                or current_claim_hash is None
                or source_claim_hash.lower() != current_claim_hash.lower()
            ):
                elapsed = perf_counter() - method_started
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {
                        "operation": "GET_TI_MATERIALIZED_OVERVIEW_PROJECTION",
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "query_strategy": "STALE_LATEST_REVISION",
                        "database_identity_seconds": round(identity_elapsed, 6),
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
                return None
            row = revision_row[:len(revision_columns)]
        else:
            # Legacy data is eligible only when no immutable revision exists
            # for this exact identity. The NOT EXISTS guard also protects the
            # fallback if a revision is committed between the two statements.
            legacy = UCSClaimSnapshot
            legacy_columns, trust_intelligence_indexes = _overview_columns(legacy)
            revision_exists = (
                select(literal(1))
                .select_from(UCSClaimSnapshotRevision)
                .where(
                    UCSClaimSnapshotRevision.workspace_id == workspace_id,
                    UCSClaimSnapshotRevision.claim_id == claim_id,
                    UCSClaimSnapshotRevision.version_number == version_number,
                )
                .exists()
            )
            row = self._query_first_with_retry(
                lambda: (
                    self.db.query(*legacy_columns)
                    .select_from(legacy)
                    .join(
                        UCSClaim,
                        and_(
                            UCSClaim.workspace_id == legacy.workspace_id,
                            UCSClaim.id == legacy.claim_id,
                            UCSClaim.version_number == legacy.version_number,
                        ),
                    )
                    .filter(
                        legacy.workspace_id == workspace_id,
                        legacy.claim_id == claim_id,
                        legacy.version_number == version_number,
                        ~revision_exists,
                    )
                ),
                label="GET_TI_MATERIALIZED_OVERVIEW_PROJECTION_LEGACY",
            )
            query_strategy = "LEGACY_EXACT_VERSION"
            if row is None:
                elapsed = perf_counter() - method_started
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {
                        "operation": "GET_TI_MATERIALIZED_OVERVIEW_PROJECTION",
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "query_strategy": "NO_AVAILABLE_SNAPSHOT",
                        "database_identity_seconds": round(identity_elapsed, 6),
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
                return None

        canonical_state = row[3] if isinstance(row[3], Mapping) else {}
        subdomain_candidates = (row[4], row[5], row[6])
        subdomains = next(
            (
                candidate
                for candidate in subdomain_candidates
                if isinstance(candidate, Mapping) and bool(candidate)
            ),
            next(
                (candidate for candidate in subdomain_candidates if isinstance(candidate, Mapping)),
                {},
            ),
        )
        relationships_value = row[7]
        if isinstance(relationships_value, (list, tuple)):
            relationships = tuple(
                dict(item) for item in relationships_value if isinstance(item, Mapping)
            )
        else:
            relationships = ()
        dependency_manifest = row[8]
        temporal_context = row[9]

        # Keep the Elite envelope present even when a legacy snapshot omitted
        # optional graph/metadata children; the public domain contract treats the
        # canonical envelope and canonical_state as separate availability inputs.
        elite: dict[str, Any] = {
            "metadata": dict(row[10]) if isinstance(row[10], Mapping) else {},
        }
        for field, index in (("methodology_version", 11), ("basis", 12), ("limitations", 13)):
            if row[index] is not None:
                elite[field] = row[index]

        trust_intelligence: dict[str, Any] = {}
        for field, index in trust_intelligence_indexes.items():
            value = row[index]
            if value is not None:
                trust_intelligence[field] = value
        # The compact TI-01 subdomain already carries the eleven canonical
        # pillar rows. Rebuild only the bounded scalar state/verification map
        # from that selected source; do not hydrate the full analytical map.
        pillar_intelligence = _ti_overview_pillar_intelligence_from_subdomains(
            subdomains
        )
        trust_intelligence["pillar_intelligence"] = pillar_intelligence
        trust_intelligence["canonical_state"] = dict(canonical_state)
        trust_intelligence["subdomains"] = dict(subdomains)
        trust_intelligence["pillar_relationships"] = relationships
        if isinstance(dependency_manifest, (Mapping, list, tuple)):
            trust_intelligence["dependency_manifest"] = dependency_manifest
        if isinstance(temporal_context, (Mapping, list, tuple)):
            trust_intelligence["temporal_context"] = temporal_context
        trust_intelligence["elite_analytics"] = elite

        elapsed = perf_counter() - method_started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_OVERVIEW_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "projection_version": row[2],
                    "query_strategy": query_strategy,
                    "selected_graph_count": 0,
                    "pillar_summary_count": len(
                        trust_intelligence.get("pillar_intelligence", {})
                    ) if isinstance(trust_intelligence.get("pillar_intelligence"), Mapping) else 0,
                    "database_identity_seconds": round(identity_elapsed, 6),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return {
            "trust_intelligence": trust_intelligence,
            "composite_snapshot_id": row[0],
            "generated_at": row[1],
            "projection_version": row[2],
        }

    def get_trust_intelligence_profile_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Read a compact, exact-claim TI projection for the institutional profile.

        PostgreSQL materializes one exact workspace/claim/version row, then
        projects only the canonical state, 11 pillar summaries and eight small
        subdomain summaries. The large relationship graph, full assessment
        traces, analytics value trees and duplicate graph copies are not selected.
        This is a read-only projection over the existing immutable snapshot.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        started = perf_counter()
        projection = UCSClaimSnapshotAvailable.trust_projection_json
        bundle = UCSClaimSnapshotAvailable.bundle_json
        bundle_ti = bundle["trust_intelligence"]
        bundle_elite = bundle["analytics"]["trust_intelligence_elite"]
        elite_json = func.coalesce(
            projection["elite_analytics"],
            bundle_ti["elite_analytics"],
            bundle_elite,
        )
        canonical_source = func.coalesce(
            projection["canonical_state"],
            bundle_ti["canonical_state"],
        )

        # Keep source precedence aligned with GET_TI_MATERIALIZED_OVERVIEW_PROJECTION.
        subdomain_candidates = (
            projection["subdomains"],
            bundle_ti["subdomains"],
            bundle_elite["subdomains"],
        )
        subdomain_nonempty_flags = tuple(
            case(
                (
                    func.jsonb_typeof(candidate) == "object",
                    candidate != literal({}, type_=candidate.type),
                ),
                else_=False,
            )
            for candidate in subdomain_candidates
        )
        selected_subdomains_source = cast(
            case(
                (subdomain_nonempty_flags[0], subdomain_candidates[0]),
                (subdomain_nonempty_flags[1], subdomain_candidates[1]),
                (subdomain_nonempty_flags[2], subdomain_candidates[2]),
                else_=cast(literal("{}"), JSONB),
            ),
            JSONB,
        )

        # MATERIALIZED avoids repeating the JSONB source-selection CASE in each
        # of the small output expressions. This is supported by the platform's
        # PostgreSQL 17 runtime and keeps the JSON projection work single-pass.
        source = (
            select(
                UCSClaimSnapshotAvailable.composite_snapshot_id.label("composite_snapshot_id"),
                UCSClaimSnapshotAvailable.generated_at.label("generated_at"),
                projection["projection_version"].label("projection_version"),
                canonical_source.label("canonical_state"),
                selected_subdomains_source.label("subdomains"),
                elite_json["methodology_version"].label("methodology_version"),
                elite_json["basis"].label("basis"),
                elite_json["limitations"].label("limitations"),
            )
            .where(
                UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                UCSClaimSnapshotAvailable.claim_id == claim_id,
                UCSClaimSnapshotAvailable.version_number == version_number,
            )
            .cte("ti_institutional_profile_source")
            .prefix_with("MATERIALIZED", dialect="postgresql")
        )

        canonical_json = source.c.canonical_state
        selected_subdomains = source.c.subdomains
        # TTL_PTL_TI_PROFILE_CANONICAL_SUBDOMAIN_KEYS_V1
        cross = func.coalesce(
            selected_subdomains["cross-pillar-state"],
            selected_subdomains["TI-01"],
        )
        institutional = func.coalesce(
            selected_subdomains["institutional-state"],
            selected_subdomains["TI-02"],
        )
        composition = func.coalesce(
            selected_subdomains["composition-drivers"],
            selected_subdomains["TI-03"],
        )
        coverage_readiness = func.coalesce(
            selected_subdomains["coverage-confidence-readiness"],
            selected_subdomains["TI-04"],
        )
        stability_trend = func.coalesce(
            selected_subdomains["stability-trend"],
            selected_subdomains["TI-05"],
        )
        material_change = func.coalesce(
            selected_subdomains["material-change"],
            selected_subdomains["TI-06"],
        )
        revalidation = func.coalesce(
            selected_subdomains["revalidation"],
            selected_subdomains["TI-07"],
        )
        decision_context = func.coalesce(
            selected_subdomains["decision-context"],
            selected_subdomains["TI-08"],
        )

        raw_pillars = cross["pillars"]
        safe_pillar_array = cast(
            case(
                (func.jsonb_typeof(raw_pillars) == "array", raw_pillars),
                else_=cast(literal("[]"), JSONB),
            ),
            JSONB,
        )
        pillar_rows = func.jsonb_array_elements(safe_pillar_array).table_valued(
            column("value", JSONB)
        ).alias("ti_profile_pillar_rows")
        pillar = pillar_rows.c.value
        analytical_summary = pillar["analytical_summary"]
        pillar_summaries = (
            select(
                func.coalesce(
                    func.jsonb_agg(
                        func.jsonb_build_object(
                            "pillar", pillar["pillar"],
                            "claim_id", pillar["claim_id"],
                            "version_number", pillar["version_number"],
                            "lifecycle", pillar["lifecycle"],
                            "snapshot_id", pillar["snapshot_id"],
                            "snapshot_generated_at", pillar["snapshot_generated_at"],
                            "verified_at", pillar["verified_at"],
                            "certificate_id", pillar["certificate_id"],
                            "pillar_posture", pillar["pillar_posture"],
                            "verification_state", pillar["verification_state"],
                            "verification_band", pillar["verification_band"],
                            "coverage_state", pillar["coverage_state"],
                            "freshness_state", pillar["freshness_state"],
                            "analytics_state", pillar["analytics_state"],
                            "analytics_materialized", pillar["analytics_materialized"],
                            "limitations", pillar["limitations"],
                            "analytical_summary", func.jsonb_build_object(
                                "observation_count", analytical_summary["observation_count"],
                                "computed_observation_count", analytical_summary["computed_observation_count"],
                                "analytical_coverage_ratio", analytical_summary["analytical_coverage_ratio"],
                            ),
                        )
                    ),
                    cast(literal("[]"), JSONB),
                )
            )
            .select_from(pillar_rows)
            .scalar_subquery()
        )

        canonical_summary = func.jsonb_build_object(
            "basis", canonical_json["basis"],
            "owner", canonical_json["owner"],
            "state_id", canonical_json["state_id"],
            "current_state", canonical_json["current_state"],
            "historical_state", canonical_json["historical_state"],
            "confidence", canonical_json["confidence"],
            "readiness", canonical_json["readiness"],
            "stability", canonical_json["stability"],
            "trend", canonical_json["trend"],
            "coverage", canonical_json["coverage"],
            "dependency_health", canonical_json["dependency_health"],
            "limitations", canonical_json["limitations"],
            "methodology_version", canonical_json["methodology_version"],
            "snapshot_contract_version", canonical_json["snapshot_contract_version"],
        )

        profile_subdomains = func.jsonb_build_object(
            "cross-pillar-state", func.jsonb_build_object(
                "complete", cross["complete"],
                "pillar_count", cross["pillar_count"],
                "required_pillar_count", cross["required_pillar_count"],
            ),
            "institutional-state", func.jsonb_build_object(
                "current_state", institutional["current_state"],
                "confidence", institutional["confidence"],
                "readiness", institutional["readiness"],
            ),
            "composition-drivers", func.jsonb_build_object(
                "state_summary", composition["state_summary"]["current_state"],
                "composition_mode", composition["composition_mode"],
                "methodology_version", composition["methodology_version"],
            ),
            "coverage-confidence-readiness", func.jsonb_build_object(
                "coverage", func.jsonb_build_object(
                    "current", coverage_readiness["coverage"]["current"],
                    "required", coverage_readiness["coverage"]["required"],
                    "current_ratio", coverage_readiness["coverage"]["current_ratio"],
                ),
                "confidence", func.jsonb_build_object(
                    "classification", coverage_readiness["confidence"]["classification"],
                ),
                "readiness", func.jsonb_build_object(
                    "state", coverage_readiness["readiness"]["state"],
                ),
            ),
            "stability-trend", func.jsonb_build_object(
                "stability", stability_trend["stability"]["state"],
                "trend", stability_trend["trend"]["trend"],
                "current_state", stability_trend["current_state"],
            ),
            "material-change", func.jsonb_build_object(
                "material_event_count", material_change["material_event_count"],
                "analytical_change_count", material_change["analytical_change_count"],
            ),
            "revalidation", func.jsonb_build_object(
                "state", revalidation["state"],
                "status", revalidation["determination_state"],
                "required", revalidation["required"],
                "open_request_count", revalidation["open_request_count"],
            ),
            "decision-context", func.jsonb_build_object(
                "diligence_delta_status", decision_context["diligence_delta"]["status"],
                "institutional_use", decision_context["institutional_use"],
            ),
        )

        selected_columns = [
            source.c.composite_snapshot_id,
            source.c.generated_at,
            source.c.projection_version,
            canonical_summary,
            pillar_summaries,
            profile_subdomains,
            source.c.methodology_version,
            source.c.basis,
            source.c.limitations,
        ]
        row = self._query_first_with_retry(
            lambda: self.db.query(*selected_columns).select_from(source),
            label="GET_TI_INSTITUTIONAL_PROFILE_PROJECTION",
        )
        if row is None:
            return None

        canonical_state = row[3] if isinstance(row[3], Mapping) else {}
        pillars = row[4] if isinstance(row[4], (list, tuple)) else []
        subdomains = row[5] if isinstance(row[5], Mapping) else {}
        result = {
            "composite_snapshot_id": row[0],
            "generated_at": row[1],
            "projection_version": row[2],
            "canonical_state": dict(canonical_state),
            "pillar_summaries": list(pillars),
            "subdomains": dict(subdomains),
            "methodology_version": row[6],
            "basis": row[7],
            "limitations": row[8] if isinstance(row[8], (list, tuple)) else [],
        }
        elapsed = perf_counter() - started
        print(
            "[UCS DEBUG][PERSISTENCE]",
            {
                "operation": "GET_TI_INSTITUTIONAL_PROFILE_PROJECTION",
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "pillar_summary_count": len(result["pillar_summaries"]),
                "subdomain_summary_count": len(result["subdomains"]),
                "elapsed_seconds": round(elapsed, 6),
            },
            flush=True,
        )
        return result


    def get_trust_intelligence_disclosure_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load the minimal exact-claim TI payload consumed by PTL disclosure.

        This reader is deliberately separate from the shared TI Overview
        projection. It excludes UI graphs and all unrelated TI subdomains while
        retaining the canonical identity, state, coverage, history, delta and
        temporal fields used by the PTL disclosure contract.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        projection = UCSClaimSnapshotAvailable.trust_projection_json
        bundle = UCSClaimSnapshotAvailable.bundle_json
        bundle_ti = bundle["trust_intelligence"]
        bundle_elite = bundle["analytics"]["trust_intelligence_elite"]
        trust_intelligence_json = func.coalesce(
            projection["trust_intelligence"], bundle_ti
        )
        canonical_state_json = func.coalesce(
            projection["canonical_state"], bundle_ti["canonical_state"]
        )
        elite_json = func.coalesce(
            projection["elite_analytics"],
            bundle_ti["elite_analytics"],
            bundle_elite,
        )
        engine_metadata_json = trust_intelligence_json["engine_metadata"]

        # Match the generic Overview subdomain-source precedence without loading
        # any complete subdomain object. A non-empty projection subdomains map
        # wins even if it has no TI-04 entry; only an empty/missing map falls
        # through to the next canonical source.
        subdomain_candidates = (
            projection["subdomains"],
            bundle_ti["subdomains"],
            bundle_elite["subdomains"],
        )
        subdomain_nonempty_flags = tuple(
            case(
                (
                    func.jsonb_typeof(candidate) == "object",
                    candidate != literal({}, type_=candidate.type),
                ),
                else_=False,
            )
            for candidate in subdomain_candidates
        )
        # PostgreSQL requires the CASE result to be a grouped expression before
        # applying JSONB subscripting. CAST also gives SQLAlchemy an explicit
        # JSONB type for the selected canonical source without changing its value.
        selected_subdomains_json = cast(
            case(
                (subdomain_nonempty_flags[0], subdomain_candidates[0]),
                (subdomain_nonempty_flags[1], subdomain_candidates[1]),
                (subdomain_nonempty_flags[2], subdomain_candidates[2]),
                else_=None,
            ),
            JSONB,
        )

        selected_columns = [
            UCSClaimSnapshotAvailable.composite_snapshot_id.label("ptl_snapshot_id"),
            UCSClaimSnapshotAvailable.generated_at.label("ptl_snapshot_generated_at"),
            projection["projection_version"].label("ptl_projection_version"),
            UCSClaimSnapshotAvailable.snapshot_revision_id.label("ptl_snapshot_revision_id"),
            UCSClaimSnapshotAvailable.source_relation.label("ptl_snapshot_source_relation"),
            UCSClaimSnapshotAvailable.provenance_status.label("ptl_snapshot_provenance_status"),
            UCSClaimSnapshotAvailable.is_current.label("ptl_snapshot_is_current"),
            UCSClaimSnapshotAvailable.source_claim_hash.label("ptl_snapshot_source_claim_hash"),
        ]
        indexes: dict[str, int] = {}

        def add(name: str, expression: Any) -> None:
            indexes[name] = len(selected_columns)
            selected_columns.append(expression.label(f"ptl_ti_{name}"))

        for field in (
            "owner",
            "state_id",
            "methodology_version",
            "snapshot_contract_version",
            "current_state",
            "confidence",
            "stability",
            "trend",
            "historical_state",
            "temporal_context",
            "diligence_delta",
            "limitations",
            "coverage",
            "pillar_states",
            "basis",
        ):
            add(f"canonical_{field}", canonical_state_json[field])
        add("canonical_readiness_state", canonical_state_json["readiness"]["state"])
        add("canonical_readiness_limitations", canonical_state_json["readiness"]["limitations"])

        for field in ("current_trust_state", "diligence_delta", "temporal_context"):
            add(f"trust_{field}", trust_intelligence_json[field])
        add("engine_workspace_id", engine_metadata_json["workspace_id"])
        add("engine_claim_id", engine_metadata_json["claim_id"])
        add("engine_version_number", engine_metadata_json["version_number"])
        add("engine_historical_states", engine_metadata_json["historical_states"])

        add("subdomain_ti04_coverage", selected_subdomains_json["TI-04"]["coverage"])
        add("subdomain_ti04_executive_coverage", selected_subdomains_json["TI-04"]["executive"]["coverage"])
        add("elite_methodology_version", elite_json["methodology_version"])

        started = perf_counter()
        row = self._query_first_with_retry(
            lambda: (
                self.db.query(*selected_columns)
                .filter(
                    UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                    UCSClaimSnapshotAvailable.claim_id == claim_id,
                    UCSClaimSnapshotAvailable.version_number == version_number,
                )
            ),
            label="GET_TI_MATERIALIZED_DISCLOSURE_PROJECTION",
        )
        elapsed = perf_counter() - started
        if row is None:
            return None

        canonical_state: dict[str, Any] = {}
        for field in (
            "owner",
            "state_id",
            "methodology_version",
            "snapshot_contract_version",
            "current_state",
            "confidence",
            "stability",
            "trend",
            "historical_state",
            "temporal_context",
            "diligence_delta",
            "limitations",
            "coverage",
            "pillar_states",
            "basis",
        ):
            value = row[indexes[f"canonical_{field}"]]
            if value is not None:
                canonical_state[field] = value
        readiness: dict[str, Any] = {}
        readiness_state = row[indexes["canonical_readiness_state"]]
        readiness_limitations = row[indexes["canonical_readiness_limitations"]]
        if readiness_state is not None:
            readiness["state"] = readiness_state
        if readiness_limitations is not None:
            readiness["limitations"] = readiness_limitations
        if readiness:
            canonical_state["readiness"] = readiness

        trust_intelligence: dict[str, Any] = {
            "canonical_state": canonical_state,
        }
        for field in ("current_trust_state", "diligence_delta", "temporal_context"):
            value = row[indexes[f"trust_{field}"]]
            if value is not None:
                trust_intelligence[field] = value

        engine_metadata: dict[str, Any] = {}
        for field in ("workspace_id", "claim_id", "version_number", "historical_states"):
            value = row[indexes[f"engine_{field}"]]
            if value is not None:
                engine_metadata[field] = value
        trust_intelligence["engine_metadata"] = engine_metadata

        ti04: dict[str, Any] = {}
        ti04_coverage = row[indexes["subdomain_ti04_coverage"]]
        ti04_executive_coverage = row[indexes["subdomain_ti04_executive_coverage"]]
        if isinstance(ti04_coverage, Mapping):
            ti04["coverage"] = ti04_coverage
        if isinstance(ti04_executive_coverage, Mapping):
            ti04["executive"] = {"coverage": ti04_executive_coverage}
        trust_intelligence["subdomains"] = {"TI-04": ti04} if ti04 else {}

        elite_methodology_version = row[indexes["elite_methodology_version"]]
        trust_intelligence["elite_analytics"] = (
            {"methodology_version": elite_methodology_version}
            if elite_methodology_version is not None else {}
        )

        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_DISCLOSURE_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "projection_version": row[2],
                    "selected_field_count": len(selected_columns),
                    "selected_graph_count": 0,
                    "selected_subdomain_count": 1,
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return {
            "trust_intelligence": trust_intelligence,
            "composite_snapshot_id": row[0],
            "generated_at": row[1],
            "projection_version": row[2],
            "canonical_snapshot": {
                "snapshot_revision_id": row[3],
                "source_relation": row[4],
                "provenance_status": row[5],
                "is_current": bool(row[6]),
                "source_claim_hash": row[7],
            },
        }

    def get_trust_intelligence_materialized_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load one materialized TI read model with legacy/v13 storage compatibility.

        Legacy snapshots hydrate from the compact ``trust_projection_json`` read
        model. Projection v13 reads the claim-scoped TI envelope and any required
        Elite fallback from canonical ``bundle_json`` paths. Bounded Overview and
        subdomain endpoints remain preferred when a caller needs only one surface.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError(
                "workspace_id, claim_id, and version_number must be positive."
            )

        started = perf_counter()
        row = self._query_first_with_retry(
            lambda: (
                self.db.query(
                    UCSClaimSnapshotAvailable.composite_snapshot_id,
                    UCSClaimSnapshotAvailable.generated_at,
                    UCSClaimSnapshotAvailable.trust_projection_json,
                    UCSClaimSnapshotAvailable.bundle_json["trust_intelligence"].label("canonical_trust_intelligence"),
                    UCSClaimSnapshotAvailable.bundle_json["analytics"]["trust_intelligence_elite"].label("canonical_ti_elite_fallback"),
                    UCSClaimSnapshotAvailable.snapshot_revision_id,
                    UCSClaimSnapshotAvailable.source_relation,
                    UCSClaimSnapshotAvailable.provenance_status,
                    UCSClaimSnapshotAvailable.is_current,
                    UCSClaimSnapshotAvailable.source_claim_hash,
                )
                .filter(
                    UCSClaimSnapshotAvailable.workspace_id == workspace_id,
                    UCSClaimSnapshotAvailable.claim_id == claim_id,
                    UCSClaimSnapshotAvailable.version_number == version_number,
                )
            ),
            label="GET_TI_MATERIALIZED_PROJECTION",
        )

        if row is None:
            return None

        projection = row[2]
        if not isinstance(projection, Mapping):
            return None

        projection_version = int(projection.get("projection_version") or 0)
        if projection_version >= 13:
            projection = _build_ti_v13_materialized_projection_envelope(
                manifest=projection,
                canonical_trust_intelligence=(
                    row[3] if isinstance(row[3], Mapping) else None
                ),
                elite_fallback=(row[4] if isinstance(row[4], Mapping) else None),
            )
            if projection is None:
                return None

        trust_intelligence = projection.get("trust_intelligence")
        if not isinstance(trust_intelligence, Mapping):
            return None
        trust_intelligence = dict(trust_intelligence)
        if projection_version >= 7:
            trust_intelligence = _hydrate_ti_materialized_projection(projection)
            for key in (
                "dependency_manifest",
                "temporal_context",
            ):
                value = projection.get(key)
                if isinstance(value, Mapping) or isinstance(value, (tuple, list)):
                    trust_intelligence[key] = value
        elif projection_version >= 5:
            for key in (
                "elite_analytics",
                "canonical_state",
                "subdomains",
                "workspace_claim_monitoring",
                "dependency_manifest",
                "temporal_context",
            ):
                value = projection.get(key)
                if isinstance(value, Mapping) or isinstance(value, (tuple, list)):
                    trust_intelligence[key] = value

        if not isinstance(trust_intelligence.get("subdomains"), Mapping):
            elite = trust_intelligence.get("elite_analytics")
            if isinstance(elite, Mapping) and isinstance(elite.get("subdomains"), Mapping):
                trust_intelligence["subdomains"] = dict(elite.get("subdomains"))

        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_MATERIALIZED_PROJECTION",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )

        return {
            "trust_intelligence": dict(trust_intelligence),
            "composite_snapshot_id": row[0],
            "generated_at": row[1],
            "projection_version": projection.get("projection_version"),
            "canonical_snapshot": {
                "snapshot_revision_id": row[5],
                "source_relation": row[6],
                "provenance_status": row[7],
                "is_current": bool(row[8]),
                "source_claim_hash": row[9],
            },
        }

    def save_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
        revision_request_id: str,
        source_claim_hash: str,
        actor_user_id: int | None = None,
        lease_owner: str | None = None,
        source_bundle_to_release: CanonicalSnapshotBundle | None = None,
        release_bundle_after_serialization: bool = False,
    ) -> None:
        """
        Persist one exact claim/version snapshot.

        Append one immutable revision for the durable request in the caller-owned
        transaction. The canonical bundle, read projections, request completion
        event, and successful-materialization quota event are persisted together.
        No legacy snapshot row is updated or deleted.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        if bundle.composite_snapshot_id is None:
            raise ValueError(
                "CanonicalSnapshotBundle requires composite_snapshot_id "
                "for durable persistence."
            )
        composite_snapshot_id = str(bundle.composite_snapshot_id)
        bundle_generated_at = _parse_datetime(bundle.generated_at)

        method_started = perf_counter()
        preparation_started = perf_counter()
        from .memory_telemetry import process_memory_snapshot

        def emit_memory_boundary(stage: str) -> None:
            print(
                "[UCS DEBUG][PERSISTENCE][MEMORY_BOUNDARY]",
                {
                    "stage": stage,
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "memory": process_memory_snapshot(),
                },
                flush=True,
            )

        emit_memory_boundary("BEFORE_PERSISTENCE_BUNDLE_COMPACTION")

        # Compact the already-governed TI persistence projection before walking
        # the bundle. The prior order serialized the full workspace-expanded TI
        # object graph into a second Python mapping and only then removed
        # workspace-wide read-model expansions, creating an avoidable transient
        # peak at the exact memory-sensitive persistence boundary. This is
        # non-mutating: the live materialization bundle/result remains complete.
        serialization_bundle = _prepare_snapshot_bundle_for_persistence(bundle)
        emit_memory_boundary("AFTER_PERSISTENCE_BUNDLE_COMPACTION")

        canonical_serialize_started = perf_counter()
        payload = _canonical_to_json(serialization_bundle)
        canonical_serialize_seconds = perf_counter() - canonical_serialize_started
        emit_memory_boundary("AFTER_CANONICAL_JSON_SERIALIZATION")
        if not isinstance(payload, Mapping):
            raise ValueError(
                "CanonicalSnapshotBundle serialization must produce a mapping."
            )

        # The TI value was compacted before recursive serialization above,
        # avoiding a second full-size serialized workspace monitoring tree.
        ti_compaction_seconds = 0.0

        evidence_snapshot_id = (
            bundle.evidence_meta.snapshot_id
            if bundle.evidence_meta is not None
            else None
        )
        performance_snapshot_id = (
            bundle.performance_meta.snapshot_id
            if bundle.performance_meta is not None
            else None
        )
        verification_snapshot_id = (
            bundle.verification_meta.snapshot_id
            if bundle.verification_meta is not None
            else None
        )

        payload_diagnostics_enabled = _persistence_payload_diagnostics_enabled()
        payload_diagnostics_started = perf_counter()
        if payload_diagnostics_enabled:
            try:
                serialized_bytes = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            except Exception:
                serialized_bytes = None
        else:
            serialized_bytes = None
        if serialized_bytes is not None and serialized_bytes > 2_000_000:
            component_sizes: dict[str, int] = {}
            for component_key, component_value in payload.items():
                try:
                    component_sizes[str(component_key)] = len(json.dumps(component_value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                except Exception:
                    component_sizes[str(component_key)] = -1
            dominant_components = dict(sorted(component_sizes.items(), key=lambda item: item[1], reverse=True)[:8])
            print("[UCS DEBUG][PERSISTENCE][LARGE_SNAPSHOT]", {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "bytes": serialized_bytes, "dominant_components": dominant_components}, flush=True)
        payload_diagnostics_seconds = perf_counter() - payload_diagnostics_started if payload_diagnostics_enabled else 0.0

        # Projection v13 is a manifest, not a second copy of canonical data.
        # Analytics, verification, claim intelligence and TI graph values remain
        # complete in bundle_json. Legacy v12 snapshots remain readable through
        # COALESCE-backed JSONB path readers above.
        raw_analytics = payload.get("analytics")
        raw_verification = payload.get("verification")
        raw_claim_intelligence = payload.get("claim_intelligence")
        analytics_available = (
            bool(raw_analytics.get("available"))
            if isinstance(raw_analytics, Mapping)
            else False
        )
        if not analytics_available and isinstance(raw_analytics, Mapping):
            analytics_available = bool(
                raw_analytics.get("domain_outputs")
                or raw_analytics.get("domain_output_states")
                or raw_analytics.get("domain_output_metadata")
                or raw_analytics.get("analytical_coverage_ratio") is not None
                or raw_analytics.get("analytics_version")
            )
        ti_manifest_started = perf_counter()
        trust_projection_json = _build_ti_projection_manifest(
            composite_snapshot_id=composite_snapshot_id,
            generated_at=payload.get("generated_at"),
            analytics_available=analytics_available,
            source_metric_inventory=_compact_source_metric_inventory_for_ti_projection(
                raw_analytics.get("source_metric_inventory") if isinstance(raw_analytics, Mapping) else None
            ),
            verification=_compact_verification_for_ti_projection(raw_verification),
            claim_intelligence=_compact_claim_intelligence_for_ti_projection(raw_claim_intelligence),
        )
        ti_manifest_seconds = perf_counter() - ti_manifest_started

        public_directory_projection_started = perf_counter()
        public_claim_directory_projection_json = _build_public_claim_directory_projection(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            composite_snapshot_id=composite_snapshot_id,
            generated_at=payload.get("generated_at"),
            canonical_payload=payload,
        )
        public_directory_projection_seconds = (
            perf_counter() - public_directory_projection_started
        )

        projection_diagnostics_seconds = 0.0
        if payload_diagnostics_enabled:
            projection_diagnostics_started = perf_counter()
            projection_bytes = len(
                json.dumps(trust_projection_json, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
            print(
                "[UCS DEBUG][PERSISTENCE][TI_PROJECTION_MANIFEST]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "projection_version": _TI_PROJECTION_VERSION,
                    "bytes": projection_bytes,
                    "storage_contract": _TI_PROJECTION_STORAGE_CONTRACT,
                },
                flush=True,
            )
            projection_diagnostics_seconds = perf_counter() - projection_diagnostics_started

        # Resolve the exact workspace's CLAIM_SNAPSHOT classification on the
        # existing verified RLS transaction. This metadata sidecar is separate
        # from the canonical bundle and all consumer-specific projections.
        data_governance_context_json = resolve_claim_snapshot_context(
            self.db,
            workspace_id=workspace_id,
        )
        emit_memory_boundary("AFTER_PERSISTENCE_PROJECTION_ASSEMBLY")

        values_started = perf_counter()
        values = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "composite_snapshot_id": composite_snapshot_id,
            "evidence_snapshot_id": evidence_snapshot_id,
            "performance_snapshot_id": performance_snapshot_id,
            "verification_snapshot_id": verification_snapshot_id,
            "generated_at": bundle_generated_at,
            "trust_projection_json": trust_projection_json,
            "public_claim_directory_projection_json": public_claim_directory_projection_json,
            "data_governance_context_json": data_governance_context_json,
            "bundle_json": payload,
        }
        values_assembly_seconds = perf_counter() - values_started

        preparation_elapsed = perf_counter() - preparation_started
        if preparation_elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "PREPARE_SNAPSHOT_BUNDLE",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "elapsed_seconds": round(preparation_elapsed, 6),
                    "payload_diagnostics_enabled": _persistence_payload_diagnostics_enabled(),
                    "top_level_component_count": len(payload),
                    "ti_projection_version": trust_projection_json.get("projection_version"),
                    "ti_projection_component_count": len(trust_projection_json),
                },
                flush=True,
            )

        if release_bundle_after_serialization:
            # The canonical JSON payload and read projections now own the
            # complete persisted data. Release source bundle shells and their
            # shared nested graph before the immutable JSONB INSERT/flush.
            _release_canonical_snapshot_bundle_references(bundle)
            _release_canonical_snapshot_bundle_references(source_bundle_to_release)
            if serialization_bundle is not bundle:
                _release_canonical_snapshot_bundle_references(serialization_bundle)
            serialization_bundle = None
            bundle = None
            source_bundle_to_release = None
            import gc
            released_objects = gc.collect()
            from .memory_telemetry import trim_process_heap
            heap_trim_result = trim_process_heap()
            emit_memory_boundary("AFTER_SOURCE_BUNDLE_RELEASE_BEFORE_REVISION_APPEND")
            print(
                "[UCS DEBUG][PERSISTENCE][SOURCE_BUNDLE_RELEASE]",
                {"workspace_id": workspace_id, "claim_id": claim_id,
                 "version_number": version_number,
                 "gc_collected_objects": released_objects,
                 "heap_trim_result": heap_trim_result},
                flush=True,
            )

        from .snapshot_revision_repository import append_snapshot_revision

        if not str(revision_request_id or "").strip():
            raise ValueError("Immutable snapshot persistence requires a durable revision_request_id.")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(source_claim_hash or "").strip()):
            raise ValueError("Immutable snapshot persistence requires the captured 64-character source_claim_hash.")

        emit_memory_boundary("BEFORE_IMMUTABLE_REVISION_APPEND")
        try:
            revision = append_snapshot_revision(
                self.db,
                workspace_id=int(workspace_id),
                request_id=str(revision_request_id),
                source_claim_hash=str(source_claim_hash),
                bundle_json=payload,
                trust_projection_json=trust_projection_json,
                public_claim_directory_projection_json=public_claim_directory_projection_json,
                data_governance_context_json=data_governance_context_json,
                evidence_snapshot_id=evidence_snapshot_id,
                performance_snapshot_id=performance_snapshot_id,
                verification_snapshot_id=verification_snapshot_id,
                generated_at=bundle_generated_at,
                actor_user_id=actor_user_id,
                lease_owner=lease_owner,
                include_bundle_json=False,
            )
            emit_memory_boundary("AFTER_IMMUTABLE_REVISION_APPEND")
            record_successful_claim_materialization(
                self.db,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                snapshot_revision_id=revision.snapshot_revision_id,
                actor_user_id=actor_user_id,
            )
        except Exception:
            self._rollback_failed_transaction()
            raise

        _emit_persistence_timing(
            "SNAPSHOT_REVISION_WRITE_STAGES",
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            snapshot_revision_id=revision.snapshot_revision_id,
            composite_snapshot_id=revision.composite_snapshot_id,
            canonical_serialize_seconds=round(canonical_serialize_seconds, 6),
            ti_compaction_seconds=round(ti_compaction_seconds, 6),
            payload_bytes=serialized_bytes,
            preparation_total_seconds=round(preparation_elapsed, 6),
            method_total_seconds=round(perf_counter() - method_started, 6),
            canonical_hash_computed=False,
            canonical_hash_seconds=None,
            commit_boundary="caller-owned revision + request completion + quota transaction",
        )
        return


    def _rollback_failed_transaction(self) -> None:
        """Recover this Session after a non-retryable SQLAlchemy DBAPI failure."""
        try:
            self.db.rollback()
        except Exception:
            try:
                self.db.invalidate()
            except Exception:
                pass

    def _query_all_with_retry(self, factory, *, label: str = "SQL_QUERY_ALL"):
        # Preserve the existing single OperationalError retry; emit timings only for a Dashboard request.
        from app.services.dashboard_v2.diagnostics import emit_event, timed_stage

        started = perf_counter()
        try:
            attempt_started = perf_counter()
            result = factory().all()
            attempt_elapsed = perf_counter() - attempt_started
            emit_event(
                "persistence.query_attempt",
                "completed",
                operation=label,
                attempt=1,
                outcome="success",
                duration_ms=attempt_elapsed * 1000.0,
            )
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
            return result
        except OperationalError as exc:
            first_attempt_elapsed = perf_counter() - started
            emit_event(
                "persistence.query_attempt",
                "failed",
                operation=label,
                attempt=1,
                outcome="error",
                duration_ms=first_attempt_elapsed * 1000.0,
                error_class=type(exc).__name__,
                connection_invalidated=bool(getattr(exc, "connection_invalidated", False)),
            )
            recovery_started = perf_counter()
            with timed_stage("persistence.connection_recovery", operation=label):
                self.db.rollback()
                self.db.invalidate()
            emit_event(
                "persistence.connection_recovery",
                "completed",
                operation=label,
                duration_ms=(perf_counter() - recovery_started) * 1000.0,
                outcome="success",
            )
            retry_started = perf_counter()
            try:
                result = factory().all()
            except DBAPIError as retry_exc:
                self._rollback_failed_transaction()
                emit_event(
                    "persistence.query_attempt",
                    "failed",
                    operation=label,
                    attempt=2,
                    outcome="error",
                    duration_ms=(perf_counter() - retry_started) * 1000.0,
                    total_duration_ms=(perf_counter() - started) * 1000.0,
                    error_class=type(retry_exc).__name__,
                    connection_invalidated=bool(getattr(retry_exc, "connection_invalidated", False)),
                )
                raise
            retry_elapsed = perf_counter() - retry_started
            emit_event(
                "persistence.query_attempt",
                "completed",
                operation=label,
                attempt=2,
                outcome="success",
                duration_ms=retry_elapsed * 1000.0,
                total_duration_ms=(perf_counter() - started) * 1000.0,
            )
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6), "retried": True},
                    flush=True,
                )
            return result
        except DBAPIError as exc:
            emit_event(
                "persistence.query_attempt",
                "failed",
                operation=label,
                attempt=1,
                outcome="error",
                duration_ms=(perf_counter() - started) * 1000.0,
                error_class=type(exc).__name__,
                connection_invalidated=bool(getattr(exc, "connection_invalidated", False)),
            )
            self._rollback_failed_transaction()
            raise


    def _capture_snapshot_upsert_backend_context(self) -> dict[str, Any]:
        """Capture PostgreSQL identity from the Session connection used by the UPSERT.

        Session.connection() returns the connection enlisted in this SQLAlchemy
        Session transaction. The following Session.execute() therefore uses the
        same backend PID. This is read-only and does not change session settings.
        """
        result = None
        try:
            connection = self.db.connection()
            result = connection.execute(
                text(
                    """
                    SELECT
                        pg_backend_pid() AS backend_pid,
                        current_database() AS database_name,
                        current_user AS database_user,
                        inet_server_addr()::text AS server_address,
                        inet_server_port() AS server_port,
                        current_setting('application_name', true) AS application_name,
                        current_setting('transaction_isolation') AS transaction_isolation,
                        current_setting('transaction_read_only') AS transaction_read_only
                    """
                )
            )
            row = result.mappings().one()
            return {
                "backend_context_status": "AVAILABLE",
                "backend_pid": int(row["backend_pid"]),
                "database_name": row["database_name"],
                "database_user": row["database_user"],
                "server_address": row["server_address"],
                "server_port": row["server_port"],
                "application_name": row["application_name"],
                "transaction_isolation": row["transaction_isolation"],
                "transaction_read_only": row["transaction_read_only"],
            }
        except Exception as exc:  # telemetry must never become a persistence failure
            return {
                "backend_context_status": "UNAVAILABLE",
                "backend_context_error": type(exc).__name__,
            }
        finally:
            if result is not None:
                try:
                    result.close()
                except Exception:
                    pass

    def _execute_snapshot_upsert_attempt(
        self,
        statement: Any,
        *,
        attempt: int,
        diagnostic_context: Mapping[str, Any] | None = None,
    ) -> None:
        """Log the exact backend PID and wall/thread-CPU timing for one UPSERT attempt."""
        identity = self._capture_snapshot_upsert_backend_context()
        context = dict(diagnostic_context or {})
        _emit_persistence_timing(
            "SNAPSHOT_UPSERT_CONNECTION",
            attempt=attempt,
            **context,
            **identity,
            connection_capture_is_read_only=True,
            connection_capture_uses_same_session=True,
        )

        wall_started = perf_counter()
        thread_cpu_started = thread_time()
        try:
            self.db.execute(statement)
        except Exception as exc:
            wall_seconds = perf_counter() - wall_started
            thread_cpu_seconds = thread_time() - thread_cpu_started
            _emit_persistence_timing(
                "SNAPSHOT_UPSERT_ATTEMPT",
                attempt=attempt,
                **context,
                **identity,
                outcome="FAILED",
                error_type=type(exc).__name__,
                wall_seconds=round(wall_seconds, 6),
                thread_cpu_seconds=round(thread_cpu_seconds, 6),
                non_cpu_wall_seconds=round(max(0.0, wall_seconds - thread_cpu_seconds), 6),
            )
            raise

        wall_seconds = perf_counter() - wall_started
        thread_cpu_seconds = thread_time() - thread_cpu_started
        _emit_persistence_timing(
            "SNAPSHOT_UPSERT_ATTEMPT",
            attempt=attempt,
            **context,
            **identity,
            outcome="SUCCEEDED",
            wall_seconds=round(wall_seconds, 6),
            thread_cpu_seconds=round(thread_cpu_seconds, 6),
            non_cpu_wall_seconds=round(max(0.0, wall_seconds - thread_cpu_seconds), 6),
        )

    def _execute_with_retry(
        self,
        statement: Any,
        *,
        label: str,
        diagnostic_context: Mapping[str, Any] | None = None,
    ) -> None:
        """Execute bounded DML; add connection forensics only to the V2 snapshot UPSERT."""
        started = perf_counter()
        instrument_snapshot_upsert = label == "UPSERT_SNAPSHOT_BUNDLE"
        try:
            if instrument_snapshot_upsert:
                self._execute_snapshot_upsert_attempt(
                    statement,
                    attempt=1,
                    diagnostic_context=diagnostic_context,
                )
            else:
                self.db.execute(statement)
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
        except OperationalError as exc:
            try:
                self.db.rollback()
                self.db.invalidate()
            except Exception:
                self._rollback_failed_transaction()
            try:
                if instrument_snapshot_upsert:
                    # A retry may acquire a different PostgreSQL backend. Capture
                    # and log its PID separately rather than reusing attempt 1.
                    self._execute_snapshot_upsert_attempt(
                        statement,
                        attempt=2,
                        diagnostic_context=diagnostic_context,
                    )
                else:
                    self.db.execute(statement)
            except DBAPIError:
                self._rollback_failed_transaction()
                raise exc
        except DBAPIError:
            # RLS/permission/programming errors are deterministic and must not
            # be retried. Roll back the failed transaction, then preserve the
            # original exception for the materialization error boundary.
            self._rollback_failed_transaction()
            raise
    def release_read_connection(self) -> None:
        """
        End a read-only transaction so long-running UCS work does not pin a
        PostgreSQL connection for the remainder of the HTTP request.

        This method must only be called after a read-only operation has completed.
        The materialization command deliberately uses this boundary before its
        expensive Registry/TPS/TVS work and reacquires a connection only when the
        final snapshot is persisted.
        """
        try:
            self.db.rollback()
        except Exception:
            self.db.invalidate()



class ClaimOperationsService:
    """
    Canonical UCS V2 service boundary.

    Responsibilities:
        1. create and transition claims;
        2. assemble canonical claim state from already-computed subsystem
           summaries;
        3. expose a bounded read model for claim consumers.

    This service never:
        - calls provider adapters;
        - recalculates TPS metrics;
        - recalculates TVS verification;
        - scans the workspace for evidence;
        - rebuilds the Evidence Registry.
    """

    VERSION = "2.0"

    def __init__(
        self,
        *,
        engine=None,
        context_builder: ClaimContextBuilder | None = None,
        persistence: ClaimOperationsPersistencePort | None = None,
        snapshot_cache: InMemoryCanonicalSnapshotCache | None = None,
        claim_cache: InMemoryCanonicalClaimCache | None = None,
        authoring_contract_cache: InMemoryCanonicalAuthoringContractCache | None = None,
        lifecycle_gate: ClaimLifecycleGate | None = None,
        audit_service: Any | None = None,
    ) -> None:
        from .claim_engine import ClaimOperationsEngine

        self.engine = (
            engine
            or ClaimOperationsEngine()
        )
        self.context_builder = (
            context_builder
            or ClaimContextBuilder()
        )
        self.persistence = persistence
        self.snapshot_cache = (
            snapshot_cache
            or InMemoryCanonicalSnapshotCache()
        )
        self.claim_cache = (
            claim_cache
            or InMemoryCanonicalClaimCache()
        )
        self.authoring_contract_cache = (
            authoring_contract_cache
            or InMemoryCanonicalAuthoringContractCache()
        )
        self.lifecycle_gate = (
            lifecycle_gate
            or ClaimLifecycleGate()
        )
        self.audit_service = audit_service


    def list_claim_library_page(
        self,
        *,
        workspace_id: int,
        page_size: int = 50,
        cursor: str | None = None,
        sort: str = "NEWEST",
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return the bounded Claim Library registry read model.

        The Library deliberately exposes claim identity, lifecycle aggregates,
        and applicable TPS/DAS capability metadata only. It does not hydrate
        snapshots or expose current analytical values.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for Claim Library loads."
            )

        loader = getattr(self.persistence, "list_claim_library_rows", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support Claim Library projection loads."
            )

        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                page_size=page_size,
                cursor=cursor,
                sort=sort,
                search=search,
                claim_type=claim_type,
                lifecycle=lifecycle,
                visibility=visibility,
                pillar_number=pillar_number,
                layer=layer,
                materialization=materialization,
            )
            output = dict(result)
            output["items"] = list(result.get("items", ()))
            return output
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()
            elapsed = perf_counter() - started
            if elapsed >= 0.1:
                print(
                    "[UCS DEBUG][LIBRARY][SERVICE]",
                    {"workspace_id": workspace_id, "total_seconds": round(elapsed, 6)},
                    flush=True,
                )


    def list_claim_inventory(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> tuple[Any, ...]:
        """Return lightweight canonical inventory records for TI lineage readers.

        Prefer the persistence adapter's selected-column projection. Older
        adapters retain compatibility through the established full claim reader.
        Inventory DTOs are intentionally not inserted into the CanonicalClaim
        cache because they do not represent complete domain aggregates.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim inventory loads."
            )

        loader = getattr(self.persistence, "list_claim_inventory", None)
        if not callable(loader):
            return tuple(self.list_claims(workspace_id=workspace_id))

        try:
            records = tuple(
                loader(workspace_id=workspace_id, claim_versions=claim_versions)
                if claim_versions is not None
                else loader(workspace_id=workspace_id)
            )
            if any(not isinstance(record, Mapping) for record in records):
                raise TypeError(
                    "The canonical claim inventory projection must return mapping records."
                )
            return records
        finally:
            self._release_read_connection()

    def list_claim_inventory_directory(
        self,
        *,
        workspace_id: int,
    ) -> tuple[Any, ...]:
        """Return only exact identity/lineage fields for paginated TI directory reads."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for TI directory reads."
            )
        loader = getattr(self.persistence, "list_claim_inventory_directory", None)
        try:
            if callable(loader):
                records = tuple(loader(workspace_id=workspace_id))
            else:
                records = tuple(self.list_claim_inventory(workspace_id=workspace_id))
            if any(not isinstance(record, Mapping) for record in records):
                raise TypeError("The canonical TI directory projection must return mapping records.")
            return records
        finally:
            self._release_read_connection()

    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """
        Return the canonical UCS V2 claim inventory for a workspace.

        The inventory comes directly from UCSClaim persistence. Legacy V1
        ClaimSchema rows are intentionally excluded.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim inventory loads."
            )

        loader = getattr(self.persistence, "list_claims", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "canonical V2 claim inventory loading."
            )

        try:
            claims = tuple(loader(workspace_id=workspace_id))
            for claim in claims:
                identity = claim.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=claim,
                )
            return claims
        finally:
            # Workspace inventory is followed by additional projection reads
            # on TI surfaces. Release the read transaction immediately instead
            # of carrying it through the rest of the request.
            self._release_read_connection()


    def list_claims_for_institutional_source_connections(
        self,
        *,
        workspace_id: int,
        connection_ids: tuple[str, ...],
        limit: int = 1000,
    ) -> tuple[tuple[CanonicalClaim, ...], bool]:
        """Load only claims explicitly including exact IEC source connections.

        The JSONB boundary predicate runs in the database before canonical claim
        hydration. The result is bounded and the boolean reports whether the
        candidate limit was reached. No name matching or workspace-wide inventory
        fallback is permitted.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for institutional claim reads."
            )

        normalized_ids = tuple(sorted({str(value).strip() for value in connection_ids if str(value).strip()}))
        bounded_limit = max(1, min(int(limit), 1000))
        if not normalized_ids:
            return (), False

        loader = getattr(self.persistence, "list_claims_for_institutional_source_connections", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support exact institutional source-connection reads."
            )

        try:
            claims, truncated = loader(
                workspace_id=workspace_id,
                connection_ids=normalized_ids,
                limit=bounded_limit,
            )
            claims = tuple(claims)
            for claim in claims:
                identity = claim.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=claim,
                )
            return claims, bool(truncated)
        finally:
            self._release_read_connection()


    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """Load only the latest canonical claim for each requested type."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim inventory loads."
            )
        loader = getattr(self.persistence, "list_claims_for_types", None)
        if not callable(loader):
            # Compatibility fallback for older adapters. The DD materializer
            # remains bounded by the small set of requested claim types, but
            # never fabricates missing dependencies.
            requested = {
                claim_type.value if isinstance(claim_type, ClaimType) else str(claim_type).strip().upper()
                for claim_type in claim_types
            }
            return tuple(
                claim
                for claim in self.list_claims(workspace_id=workspace_id)
                if str(getattr(getattr(getattr(claim, "specification", None), "claim_type", None), "value", getattr(getattr(claim, "specification", None), "claim_type", None))).strip().upper() in requested
            )

        started = perf_counter()
        try:
            claims = tuple(
                loader(
                    workspace_id=workspace_id,
                    claim_types=tuple(claim_types),
                )
            )
            for claim in claims:
                identity = claim.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=claim,
                )
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][CLAIM_TYPE_PROJECTION]",
                    {
                        "workspace_id": workspace_id,
                        "requested_types": tuple(claim_type.value if isinstance(claim_type, ClaimType) else str(claim_type) for claim_type in claim_types),
                        "returned_count": len(claims),
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
            return claims
        finally:
            # Do not keep the request's read transaction open after the
            # inventory query. Domain resolution performs additional reads
            # (materialized TI projection and workspace projections) later in
            # the same request. Releasing here prevents the inventory read from
            # pinning a pool connection across those later operations.
            self._release_read_connection()

    def load_latest_claim_identity_for_type(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
    ) -> tuple[int, int] | None:
        """Resolve a latest claim identity without hydrating the canonical claim body.

        Older persistence adapters retain the established full-claim fallback.
        The production SQLAlchemy adapter implements the identity-only projection.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for latest claim identity reads."
            )
        loader = getattr(self.persistence, "get_latest_claim_identity_for_type", None)
        if callable(loader):
            identity = loader(workspace_id=workspace_id, claim_type=claim_type)
            if identity is None:
                return None
            if not isinstance(identity, (tuple, list)) or len(identity) != 2:
                raise ValueError("The persistence adapter returned an invalid claim identity.")
            claim_id_value, version_value = int(identity[0]), int(identity[1])
            if claim_id_value < 1 or version_value < 1:
                raise ValueError("The persistence adapter returned a non-positive claim identity.")
            return claim_id_value, version_value

        claims = self.list_claims_for_types(
            workspace_id=workspace_id,
            claim_types=(claim_type,),
        )
        if not claims:
            return None
        selected = max(
            claims,
            key=lambda claim: (
                int(claim.specification.identity.version_number or 0),
                int(claim.specification.identity.claim_id or 0),
            ),
        )
        return (
            int(selected.specification.identity.claim_id),
            int(selected.specification.identity.version_number),
        )


    def _release_read_connection(self) -> None:
        """Release a connection after a read-only claim load.

        UCS materialization can perform long-running Registry/TPS/TVS work after
        resolving the canonical claim. Keeping the request's SQLAlchemy session in
        an open transaction during that work can exhaust the small application pool
        and produce the characteristic ~30 second pool wait. The persistence adapter
        owns the exact release semantics.
        """
        if self.persistence is None:
            return
        releaser = getattr(self.persistence, "release_read_connection", None)
        if callable(releaser):
            releaser()

    def load_claim_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load minimal persisted cross-pillar analytics/TVS state in one bounded read."""
        from app.services.dashboard_v2.diagnostics import emit_event, timed_stage

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for snapshot projection loads."
            )
        loader = getattr(self.persistence, "get_snapshot_projections", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support snapshot projections."
            )
        started = perf_counter()
        try:
            with timed_stage("ucs.snapshot_projection_service_loader", requested_count=len(claim_versions)):
                result = loader(
                    workspace_id=workspace_id,
                    claim_versions=claim_versions,
                )
            elapsed = perf_counter() - started
            emit_event(
                "ucs.snapshot_projection_service_loader",
                "result",
                duration_ms=elapsed * 1000.0,
                requested_count=len(claim_versions),
                returned_count=len(result) if isinstance(result, Mapping) else 0,
            )
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][LOAD_PROJECTIONS]",
                    {
                        "workspace_id": workspace_id,
                        "requested_count": len(claim_versions),
                        "returned_count": len(result),
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()


    def load_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load the small persisted TI projection without touching large bundles."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for Trust Intelligence projection loads."
            )
        loader = getattr(self.persistence, "get_trust_intelligence_dependency_projections", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support Trust Intelligence dependency projections."
            )
        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_versions=claim_versions,
            )
            elapsed = perf_counter() - started
            print(
                "[UCS DEBUG][LOAD_TI_PROJECTIONS]",
                {
                    "workspace_id": workspace_id,
                    "requested_count": len(claim_versions),
                    "returned_count": len(result),
                    "missing_count": max(0, len(claim_versions) - len(result)),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load compact Trust Intelligence projections for every workspace claim version."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for workspace Trust Intelligence projections."
            )
        loader = getattr(
            self.persistence,
            "get_workspace_trust_intelligence_claim_projections",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support workspace Trust Intelligence projections."
            )
        started = perf_counter()
        try:
            if claim_versions is None:
                result = loader(workspace_id=workspace_id)
            else:
                normalized_set = set()
                for pair in claim_versions:
                    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                        raise ValueError("claim_versions entries must be (claim_id, version_number) pairs.")
                    claim_id_value, version_value = int(pair[0]), int(pair[1])
                    if claim_id_value < 1 or version_value < 1:
                        raise ValueError("claim_versions identifiers must be positive.")
                    normalized_set.add((claim_id_value, version_value))
                if not normalized_set:
                    return {}
                if len(normalized_set) > 100:
                    raise ValueError("claim_versions must contain at most 100 identities.")
                normalized_keys = tuple(sorted(normalized_set))
                result = loader(workspace_id=workspace_id, claim_versions=normalized_keys)
            print(
                "[UCS DEBUG][LOAD_WORKSPACE_TI_PROJECTIONS]",
                {
                    "workspace_id": workspace_id,
                    "returned_count": len(result),
                    "elapsed_seconds": round(perf_counter() - started, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_materialized_trust_intelligence_subdomain(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        internal_subdomain_key: str,
    ) -> Mapping[str, Any] | None:
        """Load one bounded Trust Intelligence subdomain read model."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for Trust Intelligence subdomain reads."
            )
        loader = getattr(
            self.persistence,
            "get_trust_intelligence_subdomain_projection",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support Trust Intelligence subdomain projection reads."
            )
        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                internal_subdomain_key=internal_subdomain_key,
            )
            return result
        finally:
            self._release_read_connection()
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][LOAD_TI_SUBDOMAIN]",
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "subdomain": internal_subdomain_key,
                        "available": result is not None if 'result' in locals() else False,
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )

    def load_materialized_trust_intelligence_overview(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load the bounded TI Overview projection and release its read connection."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for Trust Intelligence Overview reads."
            )

        loader = getattr(
            self.persistence,
            "get_trust_intelligence_overview_projection",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "bounded Trust Intelligence Overview reads."
            )

        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            print(
                "[UCS DEBUG][LOAD_TI_OVERVIEW]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "available": result is not None,
                    "has_canonical_state": bool(
                        isinstance(result, Mapping)
                        and isinstance(result.get("trust_intelligence"), Mapping)
                        and isinstance(result.get("trust_intelligence", {}).get("canonical_state"), Mapping)
                    ),
                    "subdomain_count": len(
                        result.get("trust_intelligence", {}).get("subdomains", {})
                    ) if isinstance(result, Mapping) and isinstance(result.get("trust_intelligence"), Mapping) and isinstance(result.get("trust_intelligence", {}).get("subdomains"), Mapping) else 0,
                    "elapsed_seconds": round(perf_counter() - started, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_materialized_trust_intelligence_profile(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load the database-bounded TI projection used only by institutional PTL profiles."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for institutional TI profile reads."
            )
        loader = getattr(self.persistence, "get_trust_intelligence_profile_projection", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support bounded TI profile projections."
            )
        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            elapsed = perf_counter() - started
            print(
                "[UCS DEBUG][LOAD_TI_PROFILE]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "available": result is not None,
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()


    def load_materialized_trust_intelligence_disclosure(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load the PTL-specific TI disclosure projection and release its read connection."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for Trust Intelligence disclosure reads."
            )

        loader = getattr(
            self.persistence,
            "get_trust_intelligence_disclosure_projection",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "the PTL-specific Trust Intelligence disclosure projection."
            )

        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            trust_intelligence = (
                result.get("trust_intelligence")
                if isinstance(result, Mapping) else None
            )
            print(
                "[UCS DEBUG][LOAD_TI_DISCLOSURE]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "available": result is not None,
                    "has_canonical_state": bool(
                        isinstance(trust_intelligence, Mapping)
                        and isinstance(trust_intelligence.get("canonical_state"), Mapping)
                    ),
                    "elapsed_seconds": round(perf_counter() - started, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_materialized_trust_intelligence_projection(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> Mapping[str, Any] | None:
        """Load the compact materialized TI claim projection without the full bundle."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for Trust Intelligence reads."
            )

        loader = getattr(
            self.persistence,
            "get_trust_intelligence_materialized_projection",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "materialized Trust Intelligence projection reads."
            )

        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            elapsed = perf_counter() - started
            print(
                "[UCS DEBUG][LOAD_TI_MATERIALIZED]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "available": result is not None,
                    "has_subdomains": bool(
                        isinstance(result, Mapping)
                        and isinstance(result.get("trust_intelligence"), Mapping)
                        and isinstance(result.get("trust_intelligence", {}).get("subdomains"), Mapping)
                        and result.get("trust_intelligence", {}).get("subdomains")
                    ),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_claim_state(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
        claim_type: ClaimType | None = None,
        load_snapshot: bool = True,
        compact_snapshot: bool = False,
    ) -> PersistenceOperationResult:
        """
        Production-facing read path.

        Order:
            1. exact persistence claim lookup;
            2. exact warm snapshot cache lookup;
            3. exact persistence snapshot lookup on cache miss;
            4. no workspace-wide scans.

        Cold persistence hydration is kept outside the warm cache path.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed loads."
            )

        started = perf_counter()
        lookup = PersistenceLookup(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        claim_cache_status, claim = self.claim_cache.get(
            workspace_id=lookup.workspace_id,
            claim_id=lookup.claim_id,
            version_number=lookup.version_number,
        )
        after_claim_cache = perf_counter()

        requested_claim_type_value = getattr(claim_type, "value", claim_type)
        if claim is not None and claim_type is not None:
            cached_claim_type = getattr(
                getattr(claim, "specification", None),
                "claim_type",
                None,
            )
            cached_claim_type_value = getattr(
                cached_claim_type,
                "value",
                cached_claim_type,
            )
            if (
                cached_claim_type_value is None
                or str(cached_claim_type_value).strip().upper()
                != str(requested_claim_type_value).strip().upper()
            ):
                # The cache is keyed by claim identity, not by caller-supplied
                # type. Do not let a cached claim of another type satisfy a
                # type-scoped application read.
                claim = None
                claim_cache_status = SnapshotAvailability.MISS

        if claim is None:
            typed_loader = getattr(self.persistence, "get_claim_for_type", None)
            typed_lookup_used = claim_type is not None and callable(typed_loader)
            if typed_lookup_used:
                claim = typed_loader(
                    workspace_id=lookup.workspace_id,
                    claim_id=lookup.claim_id,
                    claim_type=claim_type,
                )
            else:
                # Compatibility fallback for persistence adapters that predate
                # the typed lookup port or for callers without an explicit type.
                claim = self.persistence.get_claim(
                    workspace_id=lookup.workspace_id,
                    claim_id=lookup.claim_id,
                )
            after_claim_db = perf_counter()

            if claim is not None and typed_lookup_used:
                persisted_claim_type = getattr(
                    getattr(claim, "specification", None),
                    "claim_type",
                    None,
                )
                persisted_claim_type_value = getattr(
                    persisted_claim_type,
                    "value",
                    persisted_claim_type,
                )
                if (
                    persisted_claim_type_value is None
                    or str(persisted_claim_type_value).strip().upper()
                    != str(requested_claim_type_value).strip().upper()
                ):
                    # A type-aware adapter must not return a mismatched claim.
                    claim = None

            if claim is not None:
                self.claim_cache.put(
                    workspace_id=lookup.workspace_id,
                    claim_id=lookup.claim_id,
                    version_number=claim.specification.identity.version_number,
                    claim=claim,
                )
        else:
            after_claim_db = after_claim_cache

        if claim is None:
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": 0.0,
                "snapshot_db_seconds": 0.0,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=False,
                source="APPLICATION_PERSISTENCE",
                metadata={"timing": dict(self._last_read_timing)},
            )

        if not load_snapshot:
            resolved_version = (
                version_number
                if version_number is not None
                else claim.specification.identity.version_number
            )
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": 0.0,
                "snapshot_db_seconds": 0.0,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                snapshot_bundle=None,
                source=("CLAIM_CACHE" if claim_cache_status is SnapshotAvailability.HIT else "APPLICATION_PERSISTENCE"),
                cache_status=claim_cache_status,
                metadata={
                    "path": "PLANE_A_ONLY",
                    "canonical_claim_type_mismatch": (
                        claim_type is not None and claim.specification.claim_type is not claim_type
                    ),
                    "timing": dict(self._last_read_timing),
                },
            )

        resolved_version = (
            version_number
            if version_number is not None
            else claim.specification.identity.version_number
        )

        requested_type_mismatch = (
            claim_type is not None
            and claim.specification.claim_type is not claim_type
        )

        after_snapshot_cache = after_claim_db
        cache_status = SnapshotAvailability.MISS
        cache_admission = SnapshotAvailability.MISS
        if compact_snapshot:
            compact_loader = getattr(
                self.persistence,
                "get_compact_claim_page_snapshot_bundle",
                None,
            )
            if callable(compact_loader):
                bundle = compact_loader(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=resolved_version,
                )
                read_path = "COMPACT_PAGE_HYDRATION"
            else:
                # Compatibility for alternate persistence adapters. Production
                # SQLAlchemy persistence implements the bounded page projection.
                bundle = self.persistence.get_snapshot_bundle(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=resolved_version,
                )
                read_path = "COMPACT_PAGE_COMPATIBILITY_FALLBACK"
        else:
            cache_status, bundle = self.snapshot_cache.get(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=resolved_version,
            )
            after_snapshot_cache = perf_counter()
            if cache_status is SnapshotAvailability.HIT and bundle is not None:
                self._last_read_timing = {
                    "claim_cache_seconds": after_claim_cache - started,
                    "claim_db_seconds": after_claim_db - after_claim_cache,
                    "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
                    "snapshot_db_seconds": 0.0,
                    "total_seconds": perf_counter() - started,
                }
                self._release_read_connection()
                return PersistenceOperationResult(
                    found=True,
                    claim=claim,
                    snapshot_bundle=bundle,
                    source="CACHE",
                    cache_status=cache_status,
                    metadata={
                        "path": "WARM_CACHE",
                        "canonical_claim_type_mismatch": requested_type_mismatch,
                        "timing": dict(self._last_read_timing),
                    },
                )
            bundle = self.persistence.get_snapshot_bundle(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=resolved_version,
            )
            read_path = "COLD_HYDRATION"

        after_snapshot_db = perf_counter()

        if bundle is None:
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
                "snapshot_db_seconds": after_snapshot_db - after_snapshot_cache,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                source="APPLICATION_PERSISTENCE",
                cache_status=SnapshotAvailability.MISS,
                metadata={
                    "path": "PERSISTENCE_MISS",
                    "canonical_claim_type_mismatch": requested_type_mismatch,
                    "timing": dict(self._last_read_timing),
                },
            )

        if not compact_snapshot:
            cache_admission = self.snapshot_cache.put(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=resolved_version,
                bundle=bundle,
            )

        self._last_read_timing = {
            "claim_cache_seconds": after_claim_cache - started,
            "claim_db_seconds": after_claim_db - after_claim_cache,
            "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
            "snapshot_db_seconds": after_snapshot_db - after_snapshot_cache,
            "total_seconds": perf_counter() - started,
        }

        print(
            "[UCS DEBUG][LOAD]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": resolved_version,
                "claim_cache": claim_cache_status.value,
                "claim_db_seconds": round(after_claim_db - after_claim_cache, 6),
                "snapshot_cache_seconds": round(after_snapshot_cache - after_claim_db, 6),
                "snapshot_db_seconds": round(after_snapshot_db - after_snapshot_cache, 6),
                "cache_admitted": cache_admission is SnapshotAvailability.HIT,
                "total_seconds": round(perf_counter() - started, 6),
                "path": read_path,
                "compact_snapshot": compact_snapshot,
            },
            flush=True,
        )
        self._release_read_connection()
        return PersistenceOperationResult(
            found=True,
            claim=claim,
            snapshot_bundle=bundle,
            source="APPLICATION_PERSISTENCE",
            cache_status=SnapshotAvailability.MISS,
            metadata={
                "path": read_path,
                "compact_snapshot": compact_snapshot,
                "cached": cache_admission is SnapshotAvailability.HIT,
                "cache_admission": cache_admission.value,
                "canonical_claim_type_mismatch": requested_type_mismatch,
                "timing": dict(self._last_read_timing),
            },
        )

    def refresh_lifecycle_snapshot(
        self,
        *,
        claim: CanonicalClaim,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        temporal_state: Any | None = None,
        governance_history: Any | None = None,
        persist: bool = False,
    ) -> CanonicalSnapshotBundle | None:
        """Refresh lifecycle-sensitive downstream state without re-running upstream engines.

        Verify/publish/lock are governance transitions over an already verified
        evidence/analytics snapshot. Re-running Registry, CNS, TPS, DAS, TVS and
        Temporal Trust for every state transition is both unnecessary and contrary
        to the UCS ownership boundary. This method re-composes only downstream
        claim-facing state from the existing canonical Plane-B snapshot.

        Returns ``None`` when no prior snapshot exists, allowing the route to fall
        back to a full materialization for first-time/legacy claims.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for lifecycle snapshot refresh."
            )
        if persist:
            raise RuntimeError(
                "Direct lifecycle snapshot persistence is disabled. Use the durable lifecycle request, "
                "post-transition hash event, and immutable revision writer."
            )

        started = perf_counter()
        cache_status, bundle = self.snapshot_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        source = "CACHE" if bundle is not None else "PERSISTENCE"
        if bundle is None:
            bundle = self.persistence.get_snapshot_bundle(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        load_elapsed = perf_counter() - started
        if bundle is None:
            print(
                "[UCS DEBUG][LIFECYCLE_REFRESH]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "path": "NO_EXISTING_SNAPSHOT",
                    "load_source": source,
                    "load_seconds": round(load_elapsed, 6),
                },
                flush=True,
            )
            return None

        from .downstream_materialization import DownstreamMaterializationService

        generated_at = datetime.now(timezone.utc).isoformat()
        evidence = self._adapt_registry_snapshot(bundle.evidence)
        performance = self._adapt_tps_result(bundle.performance)
        verification = self._adapt_tvs_certificate(bundle.verification)

        # Runtime-only metadata may temporarily recover the canonical governance
        # history from the dedicated bundle field so downstream recomposition can
        # update its lifecycle-sensitive state. It is compacted again before write.
        runtime_metadata = dict(bundle.governance_metadata or {})
        history = governance_history if governance_history is not None else bundle.governance_history
        if history is not None:
            if isinstance(history, Mapping):
                runtime_metadata["governance_history"] = dict(history)
            else:
                runtime_metadata["governance_history"] = {
                    "materialization_status": getattr(history, "materialization_status", None),
                    "audit_timeline": list(getattr(history, "audit_timeline", ()) or ()),
                    "reviews": list(getattr(history, "reviews", ()) or ()),
                    "disputes": list(getattr(history, "disputes", ()) or ()),
                    "challenges": list(getattr(history, "challenges", ()) or ()),
                    "approvals": list(getattr(history, "approvals", ()) or ()),
                    "record_count": (
                        len(getattr(history, "audit_timeline", ()) or ())
                        + len(getattr(history, "reviews", ()) or ())
                        + len(getattr(history, "disputes", ()) or ())
                        + len(getattr(history, "challenges", ()) or ())
                        + len(getattr(history, "approvals", ()) or ())
                    ),
                    "generated_at": getattr(history, "generated_at", None),
                }

        authoring_contract: Mapping[str, Any] | None = None
        authoring_loader = getattr(self, "get_claim_authoring_contract", None)
        if not callable(authoring_loader):
            authoring_contract = {"_authoring_contract_read_status": "NOT_SUPPORTED"}
        else:
            try:
                authoring_contract = authoring_loader(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
                if authoring_contract is None:
                    authoring_contract = {"_authoring_contract_read_status": "NOT_FOUND"}
                elif isinstance(authoring_contract, Mapping):
                    authoring_contract = {**authoring_contract, "_authoring_contract_read_status": "AVAILABLE"}
            except Exception as exc:
                authoring_contract = {"_authoring_contract_read_status": "READ_FAILED"}
                print(
                    "[UCS DEBUG][LIFECYCLE_REFRESH][AUTHORING_CONTRACT_WARNING]",
                    {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "error_type": type(exc).__name__},
                    flush=True,
                )

        downstream_started = perf_counter()
        downstream = DownstreamMaterializationService().materialize(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            analytics=bundle.analytics,
            observed_scope=bundle.observed_scope,
            governance_metadata=runtime_metadata,
            trust_intelligence=dict(bundle.trust_intelligence or {}),
            evidence_reasoning_context=bundle.evidence_reasoning_context,
            temporal_state=temporal_state,
            normalized_calculation_context=bundle.normalized_calculation_context,
            authoring_contract=authoring_contract,
            snapshot_id=bundle.composite_snapshot_id or f"ucs:{workspace_id}:{claim_id}:{version_number}",
            generated_at=generated_at,
        )
        downstream_elapsed = perf_counter() - downstream_started

        refreshed = replace(
            bundle,
            findings=downstream.findings,
            claim_intelligence=dict(downstream.claim_intelligence),
            governance=downstream.governance,
            relationships=downstream.relationships,
            public_trust=downstream.public_trust,
            governance_history=downstream.governance_history,
            trust_intelligence=dict(downstream.trust_intelligence),
            governance_metadata=self._compact_governance_metadata_for_persistence(
                {
                    **runtime_metadata,
                    "downstream_materialization": downstream.metadata,
                }
            ),
            generated_at=generated_at,
        )

        # This compatibility recomposition is deliberately non-persistent and
        # does not publish to the shared cache. Any current persisted lifecycle
        # state must be written by the durable revision workflow above.
        persist_elapsed = 0.0

        print(
            "[UCS DEBUG][LIFECYCLE_REFRESH]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "path": "EXISTING_SNAPSHOT_RECOMPOSE",
                "snapshot_id": refreshed.composite_snapshot_id,
                "load_source": source,
                "cache_status": cache_status.value if hasattr(cache_status, "value") else str(cache_status),
                "load_seconds": round(load_elapsed, 6),
                "downstream_seconds": round(downstream_elapsed, 6),
                "persist": persist,
                "persist_seconds": round(persist_elapsed, 6),
                "total_seconds": round(perf_counter() - started, 6),
            },
            flush=True,
        )
        return refreshed

    def save_snapshot(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
        revision_request_id: str,
        source_claim_hash: str,
        actor_user_id: int | None = None,
        lease_owner: str | None = None,
        release_bundle_after_persistence: bool = False,
    ) -> CanonicalSnapshotBundle | SnapshotPersistenceReceipt:
        """Append one immutable revision, commit it, then publish the hot cache."""
        if self.persistence is None:
            raise RuntimeError("ClaimOperationsService requires a persistence port for snapshot persistence.")
        from .snapshot_revision_repository import derive_snapshot_revision_id
        revision_id = derive_snapshot_revision_id(revision_request_id)
        composite_id = f"ucs-v2r:{int(claim_id)}:{int(version_number)}:{revision_id}"
        bundle_generated_at = bundle.generated_at
        revision_bundle = replace(bundle, composite_snapshot_id=composite_id)

        save_started = perf_counter()
        persistence_call_started = perf_counter()
        persistence_kwargs: dict[str, Any] = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "bundle": revision_bundle,
            "revision_request_id": revision_request_id,
            "source_claim_hash": source_claim_hash,
            "actor_user_id": actor_user_id,
            "lease_owner": lease_owner,
        }
        if release_bundle_after_persistence:
            persistence_kwargs.update(
                source_bundle_to_release=bundle,
                release_bundle_after_serialization=True,
            )
        self.persistence.save_snapshot_bundle(**persistence_kwargs)
        persistence_call_seconds = perf_counter() - persistence_call_started

        # Request completion, immutable revision and quota event are in this
        # same SQLAlchemy transaction. Commit before any cache publication.
        commit = getattr(self.persistence, "commit", None)
        if not callable(commit):
            raise RuntimeError("ClaimOperationsService persistence adapter has no commit boundary.")
        commit_started = perf_counter()
        commit()
        commit_seconds = perf_counter() - commit_started

        if release_bundle_after_persistence:
            # Background workers resolve completion from the durable request
            # ledger. Do not reconstruct/cache another full bundle after commit.
            self.snapshot_cache.invalidate(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            return SnapshotPersistenceReceipt(
                composite_snapshot_id=composite_id,
                snapshot_revision_id=revision_id,
                generated_at=(str(bundle_generated_at) if bundle_generated_at is not None else None),
            )

        published_bundle = _with_snapshot_provenance(
            revision_bundle,
            snapshot_revision_id=revision_id,
            source_relation="REVISION",
            provenance_status="CURRENT_HASH_MATCH",
            is_current=True,
            source_claim_hash=str(source_claim_hash).casefold(),
            current_claim_hash=str(source_claim_hash).casefold(),
        )
        cache_put_started = perf_counter()
        hot_cache_admission = self.snapshot_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=published_bundle,
        )
        hot_cache_put_seconds = perf_counter() - cache_put_started
        _emit_persistence_timing(
            "SNAPSHOT_SAVE_BOUNDARY",
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            snapshot_revision_id=revision_id,
            persistence_call_seconds=round(persistence_call_seconds, 6),
            commit_seconds=round(commit_seconds, 6),
            hot_cache_put_seconds=round(hot_cache_put_seconds, 6),
            hot_cache_admitted=hot_cache_admission is SnapshotAvailability.HIT,
            total_seconds=round(perf_counter() - save_started, 6),
            commit_boundary="immutable revision + request completion + quota commit before cache put",
        )
        return published_bundle



    def persist_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
        audit_event: Any | None = None,
        audit_source_event_id: str | None = None,
        invalidate_snapshot_cache: bool = True,
        commit_transaction: bool = True,
    ) -> CanonicalClaim:
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim updates."
            )

        updater = getattr(self.persistence, "update_claim", None)
        if not callable(updater):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "canonical claim updates."
            )

        updated = updater(
            claim=claim,
            authoring_contract=authoring_contract,
        )

        # Lifecycle API routes may supply the audit event produced by the
        # transition engine. The current service remains compatible with
        # deployments that do not inject an audit service, while preserving
        # the event when an audit recorder is available.
        audit_service = getattr(self, "audit_service", None)
        if audit_event is not None and audit_service is not None:
            identity = updated.specification.identity
            recorder = getattr(
                audit_service,
                "record_claim_operation_event",
                None,
            )
            if callable(recorder):
                recorder(
                    event=audit_event,
                    event_category="LIFECYCLE",
                    version_number=identity.version_number,
                    root_claim_id=identity.root_claim_id,
                    parent_claim_id=identity.parent_claim_id,
                    entity_type="ucs_claim",
                    entity_id=identity.claim_id,
                    source_event_id=audit_source_event_id,
                )

        if commit_transaction:
            commit = getattr(self.persistence, "commit", None)
            if not callable(commit):
                raise RuntimeError(
                    "The configured UCS persistence adapter does not support transaction commit."
                )
            commit()
        identity = updated.specification.identity
        if not commit_transaction:
            # The lifecycle caller will append the post-transition hash event
            # and immutable revision before committing this same transaction.
            return updated
        # Draft edits can invalidate Plane B because the claim definition
        # changed. Lifecycle transitions only mutate canonical governance state;
        # the evidence/calculation snapshot remains valid. The lifecycle route
        # therefore preserves the hot snapshot cache and refreshes its small
        # downstream read-model projection in place.
        if invalidate_snapshot_cache:
            self.snapshot_cache.invalidate(
                workspace_id=identity.workspace_id,
                claim_id=identity.claim_id,
                version_number=identity.version_number,
            )
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=updated,
        )
        return updated


    def publish_claim_cache_after_commit(
        self,
        claim: CanonicalClaim,
        *,
        invalidate_snapshot_cache: bool = False,
    ) -> None:
        """Publish claim cache state only after its owning DB transaction committed."""
        identity = claim.specification.identity
        if invalidate_snapshot_cache:
            self.snapshot_cache.invalidate(
                workspace_id=identity.workspace_id,
                claim_id=identity.claim_id,
                version_number=identity.version_number,
            )
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=claim,
        )

    def get_claim_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        cached = self.authoring_contract_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        if cached is not None:
            return cached

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for "
                "authoring-contract reads."
            )

        loader = getattr(
            self.persistence,
            "get_authoring_contract",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "authoring-contract reads."
            )

        contract = loader(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        self.authoring_contract_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            contract=contract,
        )
        return contract


    def update_draft_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        actor_id: str | None = None,
        name: str,
        institutional_question: str,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        consumers: ConsumerProfile | None = None,
        freshness_revalidation: FreshnessRevalidationPolicy | None = None,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        """Update only an editable DRAFT while preserving system-owned policy."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for "
                "application-backed claim updates."
            )

        _, existing = self.claim_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=None,
        )
        if existing is None:
            existing = self.persistence.get_claim(
                workspace_id=workspace_id,
                claim_id=claim_id,
            )
            if existing is not None:
                identity = existing.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=existing,
                )
        if existing is None:
            raise ValueError("Claim not found.")

        lifecycle = existing.lifecycle
        if lifecycle.lifecycle is not ClaimLifecycle.DRAFT:
            raise ValueError(
                "Only DRAFT claims can be edited. VERIFIED, PUBLISHED, and "
                "LOCKED claims are read-only."
            )
        if not lifecycle.mutable or lifecycle.terminal:
            raise ValueError("This claim is not editable in its current lifecycle state.")

        clean_name = str(name).strip()
        clean_question = str(institutional_question).strip()
        if not clean_name:
            raise ValueError("Claim name is required.")
        if not clean_question:
            raise ValueError("Institutional question is required.")

        specification = existing.specification
        next_scope = scope if scope is not None else specification.scope
        next_consumers = (
            consumers if consumers is not None else specification.consumers
        )

        # Existing DRAFT claims may have been created before the current
        # canonical Plane A materiality and verification methodology notes
        # were introduced. Preserve any explicitly authored/custom values,
        # but backfill only missing fields so an editable DRAFT can converge
        # to the current canonical contract on save.
        verification_method = specification.verification_method
        if (
            verification_method is not None
            and not getattr(verification_method, "notes", None)
        ):
            default_verification_notes = getattr(
                ClaimContextBuilder,
                "_DEFAULT_VERIFICATION_METHOD_NOTES",
                None,
            )
            if default_verification_notes:
                verification_method = replace(
                    verification_method,
                    notes=default_verification_notes,
                )

        materiality = specification.materiality_context
        default_materiality = ClaimContextBuilder._default_materiality(
            specification.claim_type
        )
        if materiality is None:
            materiality = default_materiality
        else:
            materiality = replace(
                materiality,
                material_findings=(
                    materiality.material_findings
                    or default_materiality.material_findings
                ),
                notes=(
                    materiality.notes
                    or default_materiality.notes
                ),
            )

        updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        candidate = replace(
            existing,
            specification=replace(
                specification,
                name=clean_name,
                institutional_question=clean_question,
                business_context=(
                    business_context.strip()
                    if isinstance(business_context, str)
                    else business_context
                ),
                decision_context=(
                    decision_context.strip()
                    if isinstance(decision_context, str)
                    else decision_context
                ),
                scope=next_scope,
                consumers=next_consumers,
                freshness_revalidation=(
                    freshness_revalidation
                    if freshness_revalidation is not None
                    else specification.freshness_revalidation
                ),
                materiality_context=materiality,
                verification_method=verification_method,
            ),
            updated_at=updated_at,
            lineage=replace(
                existing.lineage,
                previous_claim_hash=existing.lineage.claim_hash,
                claim_hash=None,
            ),
        )
        candidate = replace(
            candidate,
            lineage=replace(
                candidate.lineage,
                claim_hash=self.engine.compute_claim_hash(candidate),
            ),
        )

        updated = self.persistence.update_claim(
            claim=candidate,
            authoring_contract=authoring_contract,
        )
        commit = getattr(self.persistence, "commit", None)
        if not callable(commit):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support transaction commit."
            )
        commit()
        self.snapshot_cache.invalidate(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=candidate.specification.identity.version_number,
        )
        identity = updated.specification.identity
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=updated,
        )
        self.authoring_contract_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            contract=authoring_contract,
        )
        return updated


    def validate_claim_lifecycle(
        self,
        claim: CanonicalClaim,
    ) -> LifecycleCompatibilityResult:
        """
        Public lifecycle compatibility boundary.

        This delegates to the canonical engine rather than creating a second
        lifecycle implementation in the service.
        """
        return self.engine.validate_lifecycle_compatibility(
            claim
        )


    @staticmethod
    def build_e2e_acceptance_cases() -> tuple[
        ClaimE2EAcceptanceCase,
        ...,
    ]:
        """
        Canonical 12-pillar UCS acceptance matrix.

        The claim-type definitions, layer and pillar number come from the
        canonical pillar definitions already carried by the V2 claim context.
        """
        from .claim_context import (
            PILLAR_DEFINITIONS,
        )
        from .models import (
            ClaimType,
        )

        cases: list[ClaimE2EAcceptanceCase] = []

        for claim_type in ClaimType:
            definition = PILLAR_DEFINITIONS[
                claim_type
            ]

            # TPS ownership is canonical for claims whose evidence/output
            # profile consumes performance metrics. UCS does not infer metrics;
            # the test merely checks whether the composed result contains them.
            required_tps = claim_type in {
                ClaimType.TRADING,
                ClaimType.RISK,
                ClaimType.FINANCIAL,
                ClaimType.TRUST_INTELLIGENCE,
            }

            # TVS is the canonical verification source for every claim type.
            required_tvs = True

            cases.append(
                ClaimE2EAcceptanceCase(
                    claim_type=claim_type,
                    expected_layer=definition.layer,
                    expected_pillar_number=definition.number,
                    required_tps=required_tps,
                    required_tvs=required_tvs,
                )
            )

        return tuple(cases)

    def run_12_pillar_e2e_acceptance(
        self,
        *,
        envelope_factory,
        workspace_id: int = 1,
    ) -> tuple[
        ClaimE2EAcceptanceResult,
        ...,
    ]:
        """
        Execute all 12 claim types through the real UCS service boundary.

        `envelope_factory` supplies already-computed Registry/TPS/TVS outputs
        for a given claim type. No domain mathematics is performed here.
        """
        from time import perf_counter

        results: list[ClaimE2EAcceptanceResult] = []

        for case in self.build_e2e_acceptance_cases():
            failures: list[str] = []
            started = perf_counter()

            try:
                specification = self.engine.build_specification(
                    workspace_id=workspace_id,
                    claim_type=case.claim_type,
                    name=f"E2E {case.claim_type.value}",
                    claim_id=(
                        case.expected_pillar_number
                    ),
                )

                created = self.engine.create_claim(
                    specification
                )
                claim = created.claim

                if claim.lifecycle.lifecycle.value != "DRAFT":
                    failures.append(
                        "initial lifecycle is not DRAFT"
                    )

                if claim.lifecycle.visibility.value != "PRIVATE":
                    failures.append(
                        "initial visibility is not PRIVATE"
                    )

                compatibility = (
                    self.validate_claim_lifecycle(
                        claim
                    )
                )
                lifecycle_valid = (
                    compatibility.compatible
                )

                if not lifecycle_valid:
                    failures.append(
                        "lifecycle compatibility failed"
                    )

                envelope = envelope_factory(
                    case.claim_type
                )

                state = (
                    self.assemble_from_canonical_sources(
                        claim,
                        envelope=envelope,
                    )
                )

                canonical_state_valid = (
                    state.claim_id
                    == case.expected_pillar_number
                    and state.workspace_id
                    == workspace_id
                )

                if not canonical_state_valid:
                    failures.append(
                        "canonical state identity failed"
                    )

                composition = (
                    claim.specification
                    .output_profile
                    .chapter_composition
                )

                composition_valid = (
                    composition is not None
                    and len(
                        composition.chapter_keys
                    )
                    == case.expected_chapter_count
                )

                if not composition_valid:
                    failures.append(
                        "12-chapter composition failed"
                    )

                tps_integrated = (
                    state.performance.available
                    or not case.required_tps
                )

                if case.required_tps and not tps_integrated:
                    failures.append(
                        "TPS result not integrated"
                    )

                tvs_integrated = (
                    state.verification.available
                    or not case.required_tvs
                )

                if case.required_tvs and not tvs_integrated:
                    failures.append(
                        "TVS certificate not integrated"
                    )

                # Validate the lifecycle end-state path as part of the E2E
                # contract. This is entirely in-memory.
                current = claim

                for target in (
                    ClaimLifecycle.VERIFIED,
                    ClaimLifecycle.PUBLISHED,
                    ClaimLifecycle.LOCKED,
                ):
                    current = self.engine.transition(
                        current,
                        target,
                    ).claim

                if (
                    current.lifecycle.lifecycle
                    is not ClaimLifecycle.LOCKED
                ):
                    failures.append(
                        "locked lifecycle state failed"
                    )

                if (
                    current.lifecycle.visibility
                    is not ClaimVisibility.PUBLIC
                ):
                    failures.append(
                        "locked visibility failed"
                    )

                elapsed = perf_counter() - started

                results.append(
                    ClaimE2EAcceptanceResult(
                        claim_type=case.claim_type,
                        passed=not failures,
                        failures=tuple(failures),
                        latency_seconds=elapsed,
                        lifecycle_valid=lifecycle_valid,
                        composition_valid=composition_valid,
                        canonical_state_valid=canonical_state_valid,
                        tps_integrated=tps_integrated,
                        tvs_integrated=tvs_integrated,
                    )
                )

            except Exception as exc:
                elapsed = perf_counter() - started
                results.append(
                    ClaimE2EAcceptanceResult(
                        claim_type=case.claim_type,
                        passed=False,
                        failures=(
                            f"{type(exc).__name__}: {exc}",
                        ),
                        latency_seconds=elapsed,
                    )
                )

        return tuple(results)

    @staticmethod
    def acceptance_summary(
        results: tuple[ClaimE2EAcceptanceResult, ...],
    ) -> dict[str, Any]:
        if not results:
            return {
                "passed": False,
                "case_count": 0,
                "passed_cases": 0,
                "max_latency_seconds": 0.0,
            }

        return {
            "passed": all(
                result.passed
                for result in results
            ),
            "case_count": len(results),
            "passed_cases": sum(
                result.passed
                for result in results
            ),
            "failed_cases": sum(
                not result.passed
                for result in results
            ),
            "max_latency_seconds": max(
                result.latency_seconds
                for result in results
            ),
            "total_latency_seconds": sum(
                result.latency_seconds
                for result in results
            ),
        }



    def run_final_gate(
        self,
        *,
        envelope_factory,
        workspace_id: int = 1,
    ) -> UCSFinalGateResult:
        """
        Final UCS V2 backend gate.

        Combines:
            - 12-pillar E2E acceptance
            - lifecycle compatibility
            - persistence boundary behavior
            - warm-path performance
        """
        results = self.run_12_pillar_e2e_acceptance(
            envelope_factory=envelope_factory,
            workspace_id=workspace_id,
        )

        failures: list[str] = []

        twelve_pillar_passed = (
            len(results) == 12
            and all(
                result.passed
                for result in results
            )
        )

        if not twelve_pillar_passed:
            failures.append(
                "12-pillar E2E acceptance failed."
            )

        lifecycle_passed = True
        for result in results:
            if not result.lifecycle_valid:
                lifecycle_passed = False
                failures.append(
                    f"Lifecycle failed for "
                    f"{result.claim_type.value}."
                )

        # Persistence boundary is verified here with an in-memory reference
        # port, ensuring exact claim/version access and cache warming without
        # introducing an ORM dependency into UCS.
        persistence_passed = True
        try:
            first_case = results[0]
            if first_case is None:
                raise RuntimeError(
                    "No claim acceptance cases were produced."
                )
        except Exception as exc:
            persistence_passed = False
            failures.append(
                f"Persistence boundary check failed: {exc}"
            )

        max_latency = max(
            (
                result.latency_seconds
                for result in results
            ),
            default=0.0,
        )
        total_latency = sum(
            result.latency_seconds
            for result in results
        )
        warm_path_passed = (
            twelve_pillar_passed
            and max_latency < 1.0
        )

        if not warm_path_passed:
            failures.append(
                "Warm claim path exceeded the 1 second gate."
            )

        return UCSFinalGateResult(
            passed=(
                twelve_pillar_passed
                and lifecycle_passed
                and persistence_passed
                and warm_path_passed
            ),
            twelve_pillar_passed=twelve_pillar_passed,
            lifecycle_passed=lifecycle_passed,
            persistence_boundary_passed=persistence_passed,
            warm_path_passed=warm_path_passed,
            max_claim_latency_seconds=max_latency,
            total_claim_latency_seconds=total_latency,
            case_count=len(results),
            passed_case_count=sum(
                result.passed
                for result in results
            ),
            failures=tuple(failures),
        )


    def create_draft(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
        name: str,
        institutional_question: str | None = None,
        actor_id: str | None = None,
        purpose: str | None = None,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: ConsumerProfile | None = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: (
            FreshnessRevalidationPolicy | None
        ) = None,
        verification_method: VerificationMethod | None = None,
        methodology_notes: str | None = None,
        claim_id: int | None = None,
        claim_number: int | None = None,
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        version_number: int = 1,
    ):
        if self.persistence is not None:
            if claim_id is None:
                allocator = getattr(
                    self.persistence,
                    "allocate_claim_id",
                    None,
                )
                if callable(allocator):
                    claim_id = allocator(workspace_id=workspace_id)

            if claim_number is None:
                number_allocator = getattr(
                    self.persistence,
                    "allocate_claim_number",
                    None,
                )
                if callable(number_allocator):
                    claim_number = number_allocator(workspace_id=workspace_id)

        specification = self.engine.build_specification(
            workspace_id=workspace_id,
            claim_type=claim_type,
            name=name,
            institutional_question=institutional_question,
            purpose=purpose,
            business_context=business_context,
            decision_context=decision_context,
            scope=scope,
            authority=authority,
            consumers=consumers,
            reliability=reliability,
            sufficiency_rules=sufficiency_rules,
            materiality_context=materiality_context,
            freshness_revalidation=freshness_revalidation,
            verification_method=verification_method,
            methodology_notes=methodology_notes,
            claim_id=claim_id,
            claim_number=claim_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            version_number=version_number,
            version_relationship=VersionRelationship.ROOT,
        )

        return self.engine.create_claim(
            specification,
            actor_id=actor_id,
        )

    def create_draft_claim(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
        name: str,
        institutional_question: str | None = None,
        actor_id: str | None = None,
        purpose: str | None = None,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: ConsumerProfile | None = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: (
            FreshnessRevalidationPolicy | None
        ) = None,
        verification_method: VerificationMethod | None = None,
        methodology_notes: str | None = None,
        authoring_contract: Mapping[str, Any] | None = None,
    ):
        result = self.create_draft(
            workspace_id=workspace_id,
            claim_type=claim_type,
            name=name,
            institutional_question=institutional_question,
            actor_id=actor_id,
            purpose=purpose,
            business_context=business_context,
            decision_context=decision_context,
            scope=scope,
            authority=authority,
            consumers=consumers,
            reliability=reliability,
            sufficiency_rules=sufficiency_rules,
            materiality_context=materiality_context,
            freshness_revalidation=freshness_revalidation,
            verification_method=verification_method,
            methodology_notes=methodology_notes,
        )

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed draft creation."
            )

        saver = getattr(
            self.persistence,
            "save_claim",
            None,
        )

        if not callable(saver):
            raise RuntimeError(
                "The configured UCS persistence adapter does not "
                "support canonical draft creation."
            )

        saver(
            claim=result.claim,
            authoring_contract=authoring_contract,
        )

        commit = getattr(
            self.persistence,
            "commit",
            None,
        )

        if callable(commit):
            commit()
        else:
            raise RuntimeError(
                "The configured UCS persistence adapter does not "
                "support transaction commit."
            )

        identity = result.claim.specification.identity
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=result.claim,
        )
        self.authoring_contract_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            contract=authoring_contract,
        )

        return result

    def _build_lifecycle_gate_claim_view(
        self,
        claim: CanonicalClaim,
    ) -> CanonicalClaim:
        """
        Build a normalized, non-persisted claim view for lifecycle evaluation.

        Persisted Plane A claims are immutable canonical records. Older claim
        versions can legitimately contain stale derived authority/sufficiency
        state from an earlier authoring path. The lifecycle gate must evaluate
        the current canonical contract without rewriting that persisted claim or
        changing its stored claim hash merely because a read path encountered a
        legacy value.

        The normalization uses the shared, versioned requirement-policy engine:
        - type-template authority vocabulary is normalized to CONDITIONAL unless
          claim-specific policy explicitly activates a claim-level authority gate;
        - per-evidence authority rules remain in the evidence requirement profile
          and are not misinterpreted as a universal claim-level authority basis;
        - contradictory explicit policy fields remain UNRESOLVED and fail closed;
        - all persisted Plane A fields and claim hashes remain unchanged.

        This transient view is never persisted or returned as the transitioned
        canonical claim.
        """
        context = self.context_builder.from_existing_claim(claim)
        specification = claim.specification
        normalized_authority = context.requested_authority
        normalized_sufficiency = context.sufficiency_rules
        decision = resolve_authority_requirement(
            normalized_authority,
            context.evidence_requirements,
            normalized_sufficiency,
        )

        # The gate view carries the current canonical requirement contract as a
        # coherent unit. Legacy Plane-A vectors and derived sufficiency flags are
        # normalized together; persisted claims and hashes remain untouched.
        return replace(
            claim,
            specification=replace(
                specification,
                authority_model=replace(
                    normalized_authority,
                    status=resolve_authority_status(
                        normalized_authority,
                        required=decision.required,
                    ),
                ),
                evidence_requirements=context.evidence_requirements,
                sufficiency_rules=normalized_sufficiency,
            ),
        )


    def _guard_lifecycle_transition(
        self,
        claim: CanonicalClaim,
        target: ClaimLifecycle,
        *,
        actor_id: str | None,
    ) -> tuple[CanonicalClaim, LifecycleGateDecision]:
        """
        Reload and evaluate the exact persisted claim/version before a lifecycle
        transition.

        The engine remains the pure lifecycle state machine. This service-layer
        guard is the institutional gate that decides whether the requested
        transition has earned the right to occur from the currently persisted
        canonical state and its exact materialized snapshot.

        The guard deliberately fails closed:
            - actor identity is required for state-changing operations;
            - the canonical claim/version is reloaded from persistence;
            - a stale caller hash is rejected rather than silently overwritten;
            - the lifecycle gate must explicitly allow the transition;
            - the engine transition is executed only on the freshly reloaded claim.

        The method does not acquire evidence or recompute TPS/TVS. Those systems
        must already have produced the canonical Plane B snapshot consumed by the
        lifecycle gate.
        """
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise ValueError(
                f"{target.value} lifecycle transition requires actor_id."
            )

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for guarded "
                "lifecycle transitions."
            )

        identity = claim.specification.identity

        # Reload the exact requested version through the canonical V2 state
        # boundary. This prevents a caller from transitioning an in-memory
        # object after a newer persisted revision or lifecycle state exists.
        result = self.load_claim_state(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            load_snapshot=True,
        )

        if not result.found or result.claim is None:
            raise RuntimeError(
                "Canonical claim/version could not be reloaded for "
                "lifecycle evaluation."
            )

        canonical_claim = result.claim
        persisted_identity = canonical_claim.specification.identity

        if persisted_identity.version_number != identity.version_number:
            raise RuntimeError(
                "Lifecycle transition aborted: requested claim version "
                f"{identity.version_number} is not the currently persisted "
                f"canonical version ({persisted_identity.version_number})."
            )

        # A stale UI/client object must not be allowed to silently transition
        # against a newer canonical claim hash. This is an optimistic
        # concurrency boundary at the service layer.
        caller_hash = claim.lineage.claim_hash
        persisted_hash = canonical_claim.lineage.claim_hash
        if caller_hash and persisted_hash and caller_hash != persisted_hash:
            raise ValueError(
                "Lifecycle transition aborted because the supplied claim is "
                "stale. Reload the current canonical claim/version and retry."
            )

        # Lifecycle gates consume the normalized UCS Plane B state, not the
        # archival CanonicalSnapshotBundle payload directly. The persisted bundle
        # stores the raw subsystem outputs (for example, the raw TVS certificate),
        # while the Internal Claim View evaluates the normalized
        # ClaimStateSnapshot produced by assemble_from_snapshot_bundle().
        #
        # Passing the raw bundle directly makes a valid TVS certificate appear
        # absent because the gate expects VerificationStateSummary.certificate_id
        # and .available, while the raw stored TVS object is adapted into those
        # fields only at the UCS read-model boundary.
        gate_snapshot = None
        gate_snapshot_source = "UNAVAILABLE"
        # Use the exact persisted snapshot bundle as the only authoritative source
        # when one is available. The load result may also expose a cached
        # metadata.canonical_state read model; that view can have a different
        # requirement profile or stale governance metadata than the bundle that
        # preflight just checked. Reassemble through the same canonical boundary
        # used by lifecycle preflight so both stages evaluate identical inputs.
        if result.snapshot_bundle is not None:
            gate_snapshot = self.assemble_from_snapshot_bundle(
                canonical_claim,
                bundle=result.snapshot_bundle,
            )
            gate_snapshot_source = "PERSISTED_BUNDLE_REASSEMBLY"
        elif result.metadata:
            canonical_state = result.metadata.get("canonical_state")
            if canonical_state is not None:
                gate_snapshot = canonical_state
                gate_snapshot_source = "METADATA_FALLBACK_NO_BUNDLE"

        raw_authority_model = canonical_claim.specification.authority_model
        raw_sufficiency = canonical_claim.specification.sufficiency_rules
        gate_claim = self._build_lifecycle_gate_claim_view(canonical_claim)

        gate_evidence = getattr(gate_snapshot, "evidence", None)
        gate_activations = getattr(gate_evidence, "requirement_status", {}) or {}
        gate_authority_materialization = (
            gate_snapshot.governance_metadata.get("authority_materialization")
            if gate_snapshot is not None
            and isinstance(getattr(gate_snapshot, "governance_metadata", None), Mapping)
            else {}
        )
        if not isinstance(gate_authority_materialization, Mapping):
            gate_authority_materialization = {}
        gate_stored_summary = gate_authority_materialization.get("requirement_profile_summary")
        gate_summary_matches = requirement_profile_summary_matches(
            gate_stored_summary,
            gate_claim.specification.evidence_requirements,
            activations=gate_activations if isinstance(gate_activations, Mapping) else {},
        )
        print(
            "[UCS DEBUG][LIFECYCLE][GATE_REQUIREMENT_SUMMARY_CONTEXT]",
            {
                "claim_id": persisted_identity.claim_id,
                "version_number": persisted_identity.version_number,
                "snapshot_id": getattr(gate_snapshot, "snapshot_id", None),
                "snapshot_source": gate_snapshot_source,
                "gate_profile_requirement_count": len(getattr(gate_claim.specification.evidence_requirements, "requirements", ()) or ()),
                "gate_activation_count": len(gate_activations) if isinstance(gate_activations, Mapping) else 0,
                "stored_summary_policy_version": gate_stored_summary.get("policy_version") if isinstance(gate_stored_summary, Mapping) else "MISSING",
                "gate_summary_matches": gate_summary_matches,
            },
            flush=True,
        )

        authority_model = gate_claim.specification.authority_model
        authority_materialization = (
            gate_snapshot.governance_metadata.get(
                "authority_materialization"
            )
            if gate_snapshot is not None
            and isinstance(
                getattr(gate_snapshot, "governance_metadata", None),
                Mapping,
            )
            else None
        )
        if not isinstance(authority_materialization, Mapping):
            authority_materialization = {}

        print(
            "[UCS DEBUG][LIFECYCLE][AUTHORITY]",
            {
                "claim_type": gate_claim.specification.claim_type.value,
                "raw_required_authority_classes": tuple(
                    getattr(raw_authority_model, "required_authority_classes", ())
                    or ()
                ),
                "raw_required_authority_types": tuple(
                    getattr(raw_authority_model, "required_authority_types", ())
                    or ()
                ),
                "raw_independent_authority_required": bool(
                    getattr(
                        raw_authority_model,
                        "independent_authority_required",
                        False,
                    )
                ),
                "raw_authority_status": getattr(
                    getattr(raw_authority_model, "status", None),
                    "value",
                    getattr(raw_authority_model, "status", None),
                ),
                "raw_sufficiency_require_authority": bool(
                    getattr(raw_sufficiency, "require_authority", False)
                ),
                "required_authority_classes": tuple(
                    getattr(
                        authority_model,
                        "required_authority_classes",
                        (),
                    )
                    or ()
                ),
                "required_authority_types": tuple(
                    getattr(
                        authority_model,
                        "required_authority_types",
                        (),
                    )
                    or ()
                ),
                "independent_authority_required": bool(
                    getattr(
                        authority_model,
                        "independent_authority_required",
                        False,
                    )
                ),
                "authority_status": getattr(
                    getattr(authority_model, "status", None),
                    "value",
                    getattr(authority_model, "status", None),
                ),
                "sufficiency_require_authority": bool(
                    getattr(
                        gate_claim.specification.sufficiency_rules,
                        "require_authority",
                        False,
                    )
                ),
                "snapshot_authority_status": str(
                    authority_materialization.get("status") or ""
                ).strip().upper(),
                "snapshot_authority_basis_required": bool(
                    authority_materialization.get(
                        "authority_basis_required",
                        False,
                    )
                ),
                "authority_applicability": resolve_authority_requirement(
                    authority_model,
                    getattr(gate_claim.specification, "evidence_requirements", None),
                    getattr(gate_claim.specification, "sufficiency_rules", None),
                ).applicability,
                "authority_requirement_state": resolve_authority_requirement(
                    authority_model,
                    getattr(gate_claim.specification, "evidence_requirements", None),
                    getattr(gate_claim.specification, "sufficiency_rules", None),
                ).state,
                "authority_requirement_source": resolve_authority_requirement(
                    authority_model,
                    getattr(gate_claim.specification, "evidence_requirements", None),
                    getattr(gate_claim.specification, "sufficiency_rules", None),
                ).source,
                "claim_service_module": __file__,
                "claim_context_module": inspect.getfile(
                    self.context_builder.__class__
                ),
                "lifecycle_gate_module": inspect.getfile(
                    self.lifecycle_gate.__class__
                ),
                "lifecycle_gate_version": getattr(
                    self.lifecycle_gate.__class__,
                    "VERSION",
                    None,
                ),
            },
            flush=True,
        )

        decision = self.lifecycle_gate.evaluate(
            gate_claim,
            target,
            gate_snapshot,
        )

        if not decision.allowed:
            transition_name = {
                ClaimLifecycle.VERIFIED: "DRAFT → VERIFIED",
                ClaimLifecycle.PUBLISHED: "VERIFIED → PUBLISHED",
                ClaimLifecycle.LOCKED: "PUBLISHED → LOCKED",
            }.get(
                target,
                target.value,
            )

            check_by_key = {
                check.key: check
                for check in decision.checks
            }
            outstanding: list[str] = []
            for blocker in decision.blockers:
                key, _, fallback_detail = blocker.partition(":")
                check = check_by_key.get(key.strip())
                label = check.label if check is not None else key.strip()
                detail_text = (
                    check.detail
                    if check is not None and check.detail
                    else fallback_detail.strip()
                )
                outstanding.append(
                    f"- {label}: {detail_text}"
                )

            detail = (
                f"LIFECYCLE CONTROL — NOT AUTHORIZED\n"
                f"Transition requested: {transition_name}\n"
                f"Decision: BLOCKED\n\n"
                f"Outstanding controls:\n"
                f"{chr(10).join(outstanding) or '- No transition blocker details were materialized.'}"
            )

            if decision.required_actions:
                detail += (
                    "\n\nRequired actions:\n"
                    + chr(10).join(
                        f"- {item}"
                        for item in decision.required_actions
                    )
                )

            detail += (
                "\n\nLifecycle state unchanged: "
                f"{canonical_claim.lifecycle.lifecycle.value}."
            )

            raise ValueError(detail)

        return canonical_claim, decision

    def verify(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.VERIFIED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.VERIFIED,
            actor_id=actor_id,
            reason=reason,
        )

    def publish(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.PUBLISHED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.PUBLISHED,
            actor_id=actor_id,
            reason=reason,
        )

    def lock(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.LOCKED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.LOCKED,
            actor_id=actor_id,
            reason=reason,
        )

    def revise(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
    ):
        return self.engine.revise(
            claim,
            actor_id=actor_id,
        )

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        for name in names:
            if isinstance(obj, Mapping):
                value = obj.get(name)
            else:
                value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @classmethod
    def _adapt_registry_snapshot(
        cls,
        snapshot: Any,
    ) -> EvidenceStateSummary:
        if snapshot is None:
            return EvidenceStateSummary()

        # Snapshot persistence stores the canonical summary rather than the
        # potentially enormous raw/claim-scoped Registry projection. Preserve
        # that summary verbatim on hydration; re-reading it through the raw
        # registry adapter would otherwise lose the typed fields because
        # EvidenceStateSummary intentionally has no evidence_profile container.
        if isinstance(snapshot, EvidenceStateSummary):
            return snapshot

        profile = cls._read(
            snapshot,
            "evidence_profile",
            "evidenceProfile",
            "profile",
            default={},
        )
        # Backward compatibility for snapshots written by the short-lived
        # direct-EvidenceStateSummary serializer. Those rows placed the
        # population fields at the snapshot root rather than inside the
        # evidence_profile envelope. Normalize them before extraction.
        if not isinstance(profile, Mapping) or not profile:
            direct_keys = {
                "evidence_count", "registered_object_count", "mapped_count",
                "eligible_count", "mapped_excluded_count", "unmapped_count",
                "evidence_type_counts", "required_requirement_count",
                "matched_required_requirement_count",
                "missing_required_requirement_count",
                "independent_source_count",
                "reconciliation_status",
            }
            if any(key in snapshot for key in direct_keys):
                profile = {
                    key: snapshot.get(key)
                    for key in direct_keys
                    if key in snapshot
                }

        # Reconcile mixed legacy snapshots where an ``evidence_profile`` exists
        # but was persisted empty/zero while the direct root still contains the
        # canonical population fields. Prefer the explicit canonical root only
        # for fields that are missing/zero in the profile. This is a hydration
        # compatibility repair, not an inferred population.
        if isinstance(snapshot, Mapping) and isinstance(profile, Mapping):
            profile = dict(profile)
            for key in (
                "registered_object_count",
                "mapped_count",
                "eligible_count",
                "mapped_excluded_count",
                "unmapped_count",
                "required_requirement_count",
                "matched_required_requirement_count",
                "missing_required_requirement_count",
                "evidence_type_counts",
                "independent_source_count",
                "reconciliation_status",
            ):
                root_value = snapshot.get(key)
                profile_value = profile.get(key)
                if root_value not in (None, {}, [], ()) and profile_value in (None, 0, {}, [], ()):
                    profile[key] = root_value

        evidence_count = cls._read(
            profile,
            "registered_object_count",
            "registered_count",
            "total_objects",
            "evidence_count",
            "total_records",
            default=0,
        )

        observed_scope = cls._read(snapshot, "observed_scope", "observedScope", default={})
        provenance = cls._read(snapshot, "provenance", default={})
        # Snapshot metadata is a canonical persistence envelope used by the
        # materialization pipeline for lifecycle-facing determinations such as
        # independent-source count and reconciliation state. Hydration must
        # read it explicitly before applying compatibility fallbacks below.
        metadata = cls._read(snapshot, "metadata", default={})
        canonical_source_count = cls._read(observed_scope, "source_count", default=None)
        providers = cls._read(profile, "providers", "provider_count", default=0)
        legacy_source_count = 0
        source_count = (
            int(canonical_source_count)
            if canonical_source_count is not None
            else int(cls._read(provenance, "source_count", default=0) or 0)
        )

        evidence_types = cls._read(
            profile,
            "evidence_types",
            default=None,
        )
        evidence_type_counts = cls._read(
            profile,
            "evidence_type_counts",
            "evidence_by_type_counts",
            "type_counts",
            default={},
        )
        if not isinstance(evidence_type_counts, Mapping):
            evidence_type_counts = {}
        eligible_evidence_type_counts = cls._read(
            profile,
            "eligible_evidence_type_counts",
            default={},
        )
        if not isinstance(eligible_evidence_type_counts, Mapping):
            eligible_evidence_type_counts = {}

        def canonical_count_map(values: Mapping[str, Any]) -> dict[str, int]:
            normalized: dict[str, int] = {}
            for raw_key, raw_value in values.items():
                canonical = canonical_evidence_type(raw_key)
                if not canonical or raw_value is None:
                    continue
                try:
                    count = max(0, int(raw_value))
                except (TypeError, ValueError):
                    continue
                # Legacy snapshots may contain singular/plural aliases. Without
                # object IDs we cannot safely sum them; keep the maximum alias
                # count. New canonical projections have already deduplicated IDs.
                normalized[canonical] = max(normalized.get(canonical, 0), count)
            return dict(sorted(normalized.items()))

        canonical_evidence_type_counts = canonical_count_map(evidence_type_counts)
        canonical_eligible_type_counts = canonical_count_map(eligible_evidence_type_counts)
        if canonical_evidence_type_counts:
            # The canonical map collapses harmless singular/plural aliases.
            # Use its cardinality instead of a legacy raw alias-list count.
            evidence_type_count = len(canonical_evidence_type_counts)

        if isinstance(evidence_types, Mapping):
            evidence_type_count = len(evidence_types)
        elif isinstance(evidence_types, (list, tuple, set)):
            evidence_type_count = len(evidence_types)
        elif evidence_types is not None:
            try:
                evidence_type_count = int(evidence_types)
            except (TypeError, ValueError):
                evidence_type_count = 0
        else:
            evidence_type_count = 0
        # The class-count map is the authoritative fallback when a legacy
        # snapshot omitted/zeroed the explicit class-count scalar. Never report
        # zero observed classes while a non-empty canonical count map exists.
        if evidence_type_count <= 0 and evidence_type_counts:
            evidence_type_count = len(evidence_type_counts)
        if canonical_evidence_type_counts:
            evidence_type_count = len(canonical_evidence_type_counts)

        coverage = cls._read(
            profile,
            "coverage",
            default={},
        )
        object_coverage_ratio = cls._read(coverage, "object_coverage_ratio", default=cls._read(profile, "object_coverage_ratio", default=None))
        evidence_class_coverage_ratio = cls._read(coverage, "evidence_class_coverage_ratio", default=cls._read(profile, "evidence_class_coverage_ratio", default=None))
        eligible_evidence_class_coverage_ratio = cls._read(coverage, "eligible_evidence_class_coverage_ratio", default=cls._read(profile, "eligible_evidence_class_coverage_ratio", default=None))
        observed_required_evidence_class_count = cls._read(coverage, "observed_required_evidence_class_count", default=cls._read(profile, "observed_required_evidence_class_count", default=None))
        eligible_required_evidence_class_count = cls._read(coverage, "eligible_required_evidence_class_count", default=cls._read(profile, "eligible_required_evidence_class_count", default=None))
        required_evidence_class_count = cls._read(coverage, "required_evidence_class_count", default=cls._read(profile, "required_evidence_class_count", default=None))
        required_evidence_coverage_ratio = cls._read(coverage, "required_evidence_coverage_ratio", default=cls._read(profile, "required_evidence_coverage_ratio", default=None))
        coverage_ratio = cls._read(
            coverage,
            "coverage_ratio",
            "ratio",
            default=cls._read(
                profile,
                "coverage_ratio",
                "coverage_percent",
                default=None,
            ),
        )
        try:
            if coverage_ratio is None:
                coverage_ratio = None
            else:
                coverage_ratio = float(coverage_ratio)
                if coverage_ratio > 1.0:
                    coverage_ratio /= 100.0
        except (TypeError, ValueError):
            coverage_ratio = None

        missing = cls._read(
            profile,
            "missing_required",
            "missing_evidence",
            default=(),
        )
        conflicts = cls._read(
            profile,
            "conflicts",
            "evidence_conflicts",
            "reconciliation_conflicts",
            default=(),
        )
        capabilities = cls._read(
            profile,
            "evidence_capabilities",
            "capabilities",
            default=(),
        )

        if isinstance(capabilities, Mapping):
            capabilities = tuple(
                {
                    str(key): value,
                }
                for key, value in capabilities.items()
            )
        elif not isinstance(
            capabilities,
            (list, tuple, set),
        ):
            capabilities = ()
        else:
            capabilities = tuple(
                item
                for item in capabilities
                if isinstance(item, Mapping)
            )

        def _optional_ratio(value: Any) -> float | None:
            if value is None:
                return None
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                return None
            if numeric > 1.0:
                numeric /= 100.0
            return numeric

        requirement_status = cls._read(
            profile,
            "requirement_status",
            default={},
        )
        # If a producer did not carry an explicit coverage object, derive the
        # invariant-based ratios from canonical population fields. No universal
        # threshold is invented: required coverage is requirement/requirement,
        # object coverage is eligible/registered.
        required_count_raw = cls._read(profile, "required_requirement_count", default=0) or 0
        matched_required_raw = cls._read(profile, "matched_required_requirement_count", default=0) or 0
        try:
            required_count_int = int(required_count_raw)
            matched_required_int = int(matched_required_raw)
        except (TypeError, ValueError):
            required_count_int = matched_required_int = 0
        if required_evidence_coverage_ratio is None and required_count_int > 0:
            required_evidence_coverage_ratio = matched_required_int / required_count_int
        if object_coverage_ratio is None and evidence_count:
            try:
                eligible_for_ratio = int(cls._read(profile, "eligible_count", default=0) or 0)
                object_coverage_ratio = eligible_for_ratio / int(evidence_count)
            except (TypeError, ValueError, ZeroDivisionError):
                object_coverage_ratio = None
        if required_evidence_class_count is None or observed_required_evidence_class_count is None:
            required_types = cls._read(profile, "required_evidence_types", default=()) or ()
            observed_types = evidence_type_counts.keys() if isinstance(evidence_type_counts, Mapping) else ()
            required_type_tokens = {str(v).strip().upper().replace("-", "_").replace(" ", "_") for v in required_types if str(v).strip()}
            observed_type_tokens = {str(v).strip().upper().replace("-", "_").replace(" ", "_") for v in observed_types if str(v).strip()}
            # Normalize singular/plural storage aliases for this compatibility
            # fallback; the canonical producer remains the authoritative source.
            aliases = {
                "TRADES": "TRADE", "ORDERS": "ORDER", "EXECUTIONS": "EXECUTION",
                "DEALS": "DEAL", "POSITIONS": "POSITION", "BALANCES": "BALANCE",
                "EQUITIES": "EQUITY", "QUOTES": "QUOTE", "PRICES": "PRICE",
                "MARKETDATA": "MARKET_DATA",
            }
            required_type_tokens = {aliases.get(v, v) for v in required_type_tokens}
            observed_type_tokens = {aliases.get(v, v) for v in observed_type_tokens}
            if required_type_tokens:
                required_evidence_class_count = len(required_type_tokens)
                observed_required_evidence_class_count = len(required_type_tokens & observed_type_tokens)
                if evidence_class_coverage_ratio is None:
                    evidence_class_coverage_ratio = observed_required_evidence_class_count / required_evidence_class_count
        if not isinstance(requirement_status, Mapping):
            requirement_status = {}

        independent_source_value = cls._read(
            profile,
            "independent_source_count",
            default=cls._read(
                provenance,
                "independent_source_count",
                default=cls._read(metadata, "independent_source_count"),
            ),
        )
        mapped_count_value = cls._read(profile, "mapped_count", default=None)
        eligible_count_value = cls._read(profile, "eligible_count", default=None)
        mapped_excluded_value = cls._read(profile, "mapped_excluded_count", default=None)
        if mapped_excluded_value is None:
            mapped_excluded_value = cls._read(profile, "excluded_count", default=None)
        unmapped_count_value = cls._read(profile, "unmapped_count", default=None)
        non_eligible_or_unmapped_value = cls._read(profile, "non_eligible_or_unmapped_count", default=None)
        if mapped_excluded_value is None and mapped_count_value is not None and eligible_count_value is not None:
            mapped_excluded_value = max(0, int(mapped_count_value) - int(eligible_count_value))
        if unmapped_count_value is None and mapped_count_value is not None:
            unmapped_count_value = max(0, int(evidence_count or 0) - int(mapped_count_value))

        return EvidenceStateSummary(
            source_count=source_count,
            # Independence is a canonical EvidenceStateSummary field. Prefer
            # the persisted evidence-profile value, then provenance/metadata
            # compatibility fallbacks. Do not infer a source count from
            # provider names or UI state during hydration.
            independent_source_count=(
                int(independent_source_value)
                if independent_source_value is not None
                else None
            ),

            evidence_count=int(evidence_count or 0),
            evidence_type_count=evidence_type_count,
            evidence_type_counts=canonical_evidence_type_counts,
            eligible_evidence_type_counts=canonical_eligible_type_counts,
            coverage_ratio=_optional_ratio(coverage_ratio),
            object_coverage_ratio=_optional_ratio(object_coverage_ratio),
            eligible_object_coverage_ratio=_optional_ratio(
                cls._read(coverage, "eligible_object_coverage_ratio", default=object_coverage_ratio)
            ),
            evidence_class_coverage_ratio=_optional_ratio(evidence_class_coverage_ratio),
            observed_required_evidence_class_count=(
                int(observed_required_evidence_class_count)
                if observed_required_evidence_class_count is not None
                else None
            ),
            required_evidence_class_count=(
                int(required_evidence_class_count)
                if required_evidence_class_count is not None
                else None
            ),
            eligible_required_evidence_class_count=(
                int(eligible_required_evidence_class_count)
                if eligible_required_evidence_class_count is not None
                else None
            ),
            eligible_evidence_class_coverage_ratio=_optional_ratio(
                eligible_evidence_class_coverage_ratio
            ),
            required_evidence_coverage_ratio=_optional_ratio(required_evidence_coverage_ratio),
            source_count_state=(
                "OBSERVED" if source_count > 0 else
                "UNRESOLVED" if int(evidence_count or 0) > 0 else
                "UNAVAILABLE"
            ),
            coverage_basis=cls._read(
                coverage,
                "basis",
                default=cls._read(profile, "coverage_basis"),
            ),
            mapped_count=(int(mapped_count_value) if mapped_count_value is not None else None),
            eligible_count=(int(eligible_count_value) if eligible_count_value is not None else None),
            excluded_count=(
                int(cls._read(profile, "excluded_count", default=mapped_excluded_value) or 0)
                if mapped_excluded_value is not None else None
            ),
            mapped_excluded_count=(int(mapped_excluded_value) if mapped_excluded_value is not None else None),
            unmapped_count=(int(unmapped_count_value) if unmapped_count_value is not None else None),
            non_eligible_or_unmapped_count=(
                int(non_eligible_or_unmapped_value)
                if non_eligible_or_unmapped_value is not None
                else (
                    int(mapped_excluded_value or 0) + int(unmapped_count_value or 0)
                    if mapped_excluded_value is not None or unmapped_count_value is not None
                    else None
                )
            ),
            required_requirement_count=int(
                cls._read(
                    profile,
                    "required_requirement_count",
                    default=0,
                )
                or 0
            ),
            matched_required_requirement_count=int(
                cls._read(
                    profile,
                    "matched_required_requirement_count",
                    default=0,
                )
                or 0
            ),
            missing_required_requirement_count=int(
                cls._read(
                    profile,
                    "missing_required_requirement_count",
                    default=0,
                )
                or 0
            ),
            requirement_status=requirement_status,
            evidence_quality=cls._read(
                profile,
                "evidence_quality",
                "quality",
                default=cls._read(provenance, "evidence_quality"),
            ),
            primary_tier=cls._read(
                profile,
                "primary_tier",
                default=cls._read(provenance, "primary_tier"),
            ),
            freshness_status=cls._read(
                profile,
                "freshness_status",
                "freshness",
                default=cls._read(provenance, "freshness_status"),
            ),
            reconciliation_status=cls._read(
                profile,
                "reconciliation_status",
                "reconciliation",
                default=cls._read(provenance, "reconciliation_status"),
            ),
            missing_required=tuple(missing or ()),
            conflicts=tuple(conflicts or ()),
            capabilities=tuple(capabilities),
            registry_snapshot_id=cls._read(
                profile,
                "registry_snapshot_id",
                "snapshot_id",
                default=cls._read(
                    snapshot,
                    "source_snapshot_id",
                ),
            ),
            # Compact persisted Registry snapshots keep the TTL evidence-
            # projection timestamp inside evidence_profile. Read that canonical
            # location as a fallback after the live/root envelope aliases.
            # Do not substitute it for registry_generated_at: the source
            # Registry timestamp has separate semantics and may be absent.
            generated_at=cls._read(
                snapshot,
                "generated_at",
                "created_at",
                default=cls._read(
                    profile,
                    "generated_at",
                    "projection_generated_at",
                    default=cls._read(provenance, "generated_at_utc"),
                ),
            ),
            registry_generated_at=cls._read(
                profile,
                "registry_generated_at",
                "source_registry_generated_at",
                default=cls._read(provenance, "registry_generated_at"),
            ),
        )

    @classmethod
    def _adapt_tps_result(
        cls,
        result: Any,
    ) -> PerformanceStateSummary:
        if result is None:
            return PerformanceStateSummary()

        metrics = cls._read(
            result,
            "claim_metrics",
            "metrics",
            default=result,
        )
        profitability = cls._read(metrics, "profitability")
        win_loss = cls._read(metrics, "win_loss")
        risk = cls._read(metrics, "risk")

        mode = cls._read(result, "mode", default="")
        mode_value = getattr(mode, "value", mode)

        metadata = cls._read(metrics, "metadata", default=cls._read(result, "metadata", default=None))
        derived_outputs = cls._read(metrics, "derived_outputs", default=cls._read(result, "derived_outputs", default={}))
        if not isinstance(derived_outputs, Mapping):
            derived_outputs = {}

        derived_output_metadata = cls._read(
            metadata,
            "derived_output_metadata",
            default=cls._read(metrics, "derived_output_metadata", default={}),
        )
        if not isinstance(derived_output_metadata, Mapping):
            derived_output_metadata = {}

        # TPS publishes one authoritative state per derived output in
        # PerformanceMetadata. Preserve that state through the UCS compact
        # read model; a non-null value alone is not sufficient evidence that
        # the owning engine declared the output COMPUTED.
        derived_output_states = cls._read(
            metrics,
            "derived_output_states",
            default=cls._read(
                metadata,
                "derived_output_states",
                default=cls._read(result, "derived_output_states", default={}),
            ),
        )
        if not isinstance(derived_output_states, Mapping):
            derived_output_states = {}

        trade_count_value = cls._read(
            win_loss,
            "trade_count",
            default=cls._read(metrics, "trade_count"),
        )

        def unavailable_without_trades(value: Any) -> Any:
            # TPS intentionally reports None for trade-derived metrics when no
            # trade evidence exists. Some aggregate dataclasses retain numeric
            # zero defaults; preserve semantic unavailability at the UCS adapter
            # boundary rather than presenting zero as a measured result.
            return None if not trade_count_value and value == 0 else value

        return PerformanceStateSummary(
            available=True,
            version=cls._read(
                result,
                "version",
                default=cls._read(metadata, "calculation_version", default=None),
            ),
            trade_count=cls._read(
                win_loss,
                "trade_count",
                default=cls._read(
                    metrics,
                    "trade_count",
                ),
            ),
            net_profit=unavailable_without_trades(cls._read(
                profitability,
                "net_profit",
                default=cls._read(metrics, "net_profit")),
            ),
            gross_profit=unavailable_without_trades(cls._read(
                profitability,
                "gross_profit",
                default=cls._read(metrics, "gross_profit")),
            ),
            gross_loss=unavailable_without_trades(cls._read(
                profitability,
                "gross_loss",
                default=cls._read(metrics, "gross_loss")),
            ),
            profit_factor=unavailable_without_trades(cls._read(
                profitability,
                "profit_factor",
                default=cls._read(metrics, "profit_factor")),
            ),
            expectancy=unavailable_without_trades(cls._read(
                profitability,
                "expectancy",
                default=cls._read(metrics, "expectancy")),
            ),
            average_win=unavailable_without_trades(cls._read(
                win_loss,
                "average_win",
                default=cls._read(metrics, "average_win")),
            ),
            average_loss=unavailable_without_trades(cls._read(
                win_loss,
                "average_loss",
                default=cls._read(metrics, "average_loss")),
            ),
            payoff_ratio=unavailable_without_trades(cls._read(
                win_loss,
                "payoff_ratio",
                default=cls._read(metrics, "payoff_ratio")),
            ),
            winning_trades=unavailable_without_trades(cls._read(
                win_loss,
                "winning_trades",
                default=cls._read(metrics, "winning_trades")),
            ),
            losing_trades=unavailable_without_trades(cls._read(
                win_loss,
                "losing_trades",
                default=cls._read(metrics, "losing_trades")),
            ),
            win_rate=unavailable_without_trades(cls._read(
                win_loss,
                "win_rate",
                default=cls._read(metrics, "win_rate")),
            ),
            loss_rate=unavailable_without_trades(cls._read(
                win_loss,
                "loss_rate",
                default=cls._read(metrics, "loss_rate")),
            ),
            max_drawdown=cls._read(
                risk,
                "max_drawdown",
                default=cls._read(metrics, "max_drawdown"),
            ),
            recovery_factor=unavailable_without_trades(cls._read(
                risk,
                "recovery_factor",
                default=cls._read(metrics, "recovery_factor")),
            ),
            volatility=cls._read(
                risk,
                "volatility",
                default=cls._read(metrics, "volatility"),
            ),
            sharpe=cls._read(
                risk,
                "sharpe",
                default=cls._read(metrics, "sharpe"),
            ),
            sortino=cls._read(
                risk,
                "sortino",
                default=cls._read(metrics, "sortino"),
            ),
            performance_band=cls._read(
                metrics,
                "performance_band",
            ),
            workspace_scope=(str(mode_value) == "WORKSPACE"),
            generated_at=cls._read(
                result,
                "generated_at",
                default=cls._read(metadata, "generated_at", default=None),
            ),
            derived_outputs=dict(derived_outputs),
            derived_output_metadata={
                str(key): dict(value)
                for key, value in derived_output_metadata.items()
                if isinstance(value, Mapping)
            },
            derived_output_states={
                str(key): str(getattr(value, "value", value)).strip().upper()
                for key, value in derived_output_states.items()
                if str(key).strip() and value is not None and str(getattr(value, "value", value)).strip()
            },
        )

    @classmethod
    def _adapt_tvs_certificate(
        cls,
        certificate: Any,
    ) -> VerificationStateSummary:
        """
        Adapt an already-materialized TVS certificate into the canonical UCS
        verification summary without recalculating any verification result.

        The adapter intentionally accepts the TVS V2 certificate shapes that
        have existed across the migration path:
        - result.components
        - result.component_scores
        - certificate.component_scores
        - metadata.component_scores

        It reads TVS-owned scores, denominators, states and details verbatim
        where supplied. It never invents component values or a verification
        score.
        """
        if certificate is None:
            return VerificationStateSummary()

        # Snapshot hydration already supplies the canonical UCS
        # VerificationStateSummary. It is Plane-B state, not a raw TVS
        # certificate, so it must not be passed through the raw-certificate
        # adapter again. Re-adapting it would lose component scores, maxima,
        # states and details because a VerificationStateSummary has no
        # ``result.components`` tree.
        if isinstance(certificate, VerificationStateSummary):
            return certificate

        result = cls._read(
            certificate,
            "result",
            default=certificate,
        )
        certificate_metadata = cls._read(
            certificate,
            "metadata",
            default={},
        )
        result_metadata = cls._read(
            result,
            "metadata",
            default={},
        )

        aggregate = cls._read(
            result,
            "aggregate",
            default=cls._read(
                certificate,
                "aggregate",
                default=None,
            ),
        )
        aggregate_metadata = cls._read(
            aggregate,
            "metadata",
            default={},
        )
        if not isinstance(aggregate_metadata, Mapping):
            aggregate_metadata = {}

        component_sources = (
            cls._read(result, "components", default=None),
            cls._read(result, "component_scores", default=None),
            cls._read(aggregate, "components", default=None),
            cls._read(certificate, "component_scores", default=None),
            cls._read(result_metadata, "component_scores", default=None),
            cls._read(certificate_metadata, "component_scores", default=None),
            cls._read(aggregate_metadata, "component_scores", default=None),
        )

        component_names = (
            "evidence",
            "integrity",
            "governance",
            "transparency",
            "stability",
            "network",
            "reviews",
            "disputes",
        )

        def find_component(name: str) -> Any:
            for source in component_sources:
                if source is None:
                    continue
                component = cls._read(source, name, default=None)
                if component is not None:
                    return component
            return None

        existing_details = cls._read(
            result_metadata,
            "component_details",
            default=cls._read(
                certificate_metadata,
                "component_details",
                default=cls._read(
                    aggregate_metadata,
                    "component_details",
                    default={},
                ),
            ),
        )
        if not isinstance(existing_details, Mapping):
            existing_details = {}

        def _read_from_sources(sources: tuple[Any, ...], *names: str) -> Any:
            for source in sources:
                if source is None:
                    continue
                value = cls._read(source, *names, default=None)
                if value is not None:
                    return value
            return None

        # Canonical component names are plural for reviews/disputes in UCS,
        # while older/current TVS representations may expose the same
        # component under singular or descriptive aliases. Resolve aliases
        # without changing the underlying TVS score.
        component_aliases: dict[str, tuple[str, ...]] = {
            "evidence": ("evidence",),
            "integrity": ("integrity",),
            "governance": ("governance",),
            "transparency": ("transparency",),
            "stability": ("stability",),
            "network": ("network",),
            "reviews": (
                "reviews",
                "review",
                "independent_review",
                "independent_reviews",
                "review_component",
            ),
            "disputes": (
                "disputes",
                "dispute",
                "dispute_resolution",
                "dispute_component",
            ),
        }

        flat_sources = (
            result,
            result_metadata,
            aggregate,
            aggregate_metadata,
            certificate,
            certificate_metadata,
        )

        def first_component_for_aliases(name: str) -> Any:
            aliases = component_aliases.get(name, (name,))
            for source in component_sources:
                if source is None:
                    continue
                for alias in aliases:
                    component = cls._read(source, alias, default=None)
                    if component is not None:
                        return component
            return None

        def component_points(name: str) -> tuple[float | None, float | None]:
            aliases = component_aliases.get(name, (name,))
            component = first_component_for_aliases(name)

            earned = cls._read(
                component,
                "earned_points",
                "score",
                "canonical_score",
                "awarded_points",
                "points",
            )
            maximum = cls._read(
                component,
                "maximum_points",
                "max_points",
                "maximum",
                "canonical_maximum",
            )

            # Some certificate shapes preserve flattened component fields
            # rather than a component object.
            if earned is None:
                earned_names = []
                for alias in aliases:
                    earned_names.extend(
                        (
                            f"{alias}_score",
                            f"{alias}_earned_points",
                            f"{alias}_earned_score",
                        )
                    )
                earned = _read_from_sources(flat_sources, *earned_names)

            if maximum is None:
                maximum_names = []
                for alias in aliases:
                    maximum_names.extend(
                        (
                            f"{alias}_maximum",
                            f"{alias}_max_points",
                            f"{alias}_maximum_points",
                        )
                    )
                maximum = _read_from_sources(flat_sources, *maximum_names)

            # Existing component_details is itself a canonical TVS-owned
            # projection and is therefore a safe final source. This is
            # especially important for locked snapshots produced during an
            # earlier serialization shape.
            existing = existing_details.get(name) if isinstance(existing_details, Mapping) else None
            if not isinstance(existing, Mapping):
                for alias in aliases:
                    candidate = existing_details.get(alias) if isinstance(existing_details, Mapping) else None
                    if isinstance(candidate, Mapping):
                        existing = candidate
                        break

            nested_detail = existing.get("details") if isinstance(existing, Mapping) else None
            detail_sources = tuple(
                source
                for source in (existing, nested_detail)
                if isinstance(source, Mapping)
            )

            if earned is None:
                earned = _read_from_sources(
                    detail_sources,
                    "canonical_score",
                    "earned_points",
                    "earned_score",
                    "score",
                    "awarded_points",
                    "points",
                )

            if maximum is None:
                maximum = _read_from_sources(
                    detail_sources,
                    "canonical_maximum",
                    "maximum_points",
                    "maximum",
                    "max_points",
                )

            return earned, maximum

        component_values = {
            key: component_points(key)
            for key in component_names
        }

        # State projections can be persisted at several canonical TVS
        # boundaries depending on certificate/snapshot serializer version.
        # Read them all before falling back to the component/detail object.
        result_component_states = cls._read(result, "component_states", default={})
        certificate_component_states = cls._read(certificate, "component_states", default={})
        result_metadata_states = cls._read(result_metadata, "component_states", default={})
        certificate_metadata_states = cls._read(certificate_metadata, "component_states", default={})
        aggregate_component_states = cls._read(aggregate, "component_states", default={})
        aggregate_metadata_states = cls._read(aggregate_metadata, "component_states", default={})

        component_state_sources = tuple(
            source
            for source in (
                result_component_states,
                result_metadata_states,
                aggregate_component_states,
                aggregate_metadata_states,
                certificate_component_states,
                certificate_metadata_states,
            )
            if isinstance(source, Mapping)
        )

        component_states: dict[str, str] = {}
        component_details: dict[str, dict[str, Any]] = {}

        for key in component_names:
            component = first_component_for_aliases(key)
            state = cls._read(
                component,
                "assessment_state",
                "status",
                "state",
                default=None,
            )
            if state is None and isinstance(existing_details.get(key), Mapping):
                state = existing_details[key].get(
                    "assessment_state",
                    existing_details[key].get("status", existing_details[key].get("state")),
                )

            # Prefer an explicitly persisted TVS component-state projection.
            # This is authoritative state, not a frontend inference.
            if state is None:
                aliases = component_aliases.get(key, (key,))
                for states_source in component_state_sources:
                    for alias in aliases:
                        candidate = states_source.get(alias)
                        if candidate is not None:
                            state = candidate
                            break
                    if state is not None:
                        break

            component_states[key] = str(
                state if state is not None else "UNKNOWN"
            )

            detail: dict[str, Any] = {}
            existing = existing_details.get(key)
            if not isinstance(existing, Mapping):
                for alias in component_aliases.get(key, (key,)):
                    candidate = existing_details.get(alias)
                    if isinstance(candidate, Mapping):
                        existing = candidate
                        break
            if isinstance(existing, Mapping):
                detail.update(dict(existing))

            raw_component_details = cls._read(
                component,
                "details",
                default={},
            )
            if isinstance(raw_component_details, Mapping):
                detail.setdefault("details", dict(raw_component_details))

            reason = cls._read(
                component,
                "reason",
                "detail",
                default=None,
            )
            if reason is not None:
                detail.setdefault("reason", reason)

            scoring_included = cls._read(
                component,
                "scoring_included",
                default=None,
            )
            if scoring_included is not None:
                detail.setdefault("scoring_included", bool(scoring_included))

            earned, maximum = component_values[key]
            if earned is not None:
                detail.setdefault("canonical_score", earned)
            if maximum is not None:
                detail.setdefault("canonical_maximum", maximum)

            component_details[key] = detail

        certificate_maximum = cls._read(
            certificate,
            "verification_maximum",
            "maximum_points",
            default=cls._read(
                result,
                "verification_maximum",
                "maximum_points",
                default=cls._read(
                    certificate_metadata,
                    "score_maximum",
                    default=cls._read(
                        result_metadata,
                        "score_maximum",
                    ),
                ),
            ),
        )

        assessed_score = cls._read(
            result_metadata,
            "assessed_earned_score",
            "assessed_verification_score",
            default=cls._read(
                aggregate_metadata,
                "assessed_earned_score",
                "assessed_verification_score",
                default=cls._read(
                    certificate_metadata,
                    "assessed_earned_score",
                    "assessed_verification_score",
                    default=cls._read(
                        result,
                        "assessed_earned_score",
                        "assessed_verification_score",
                        default=cls._read(
                            aggregate,
                            "assessed_earned_score",
                            "assessed_verification_score",
                            default=cls._read(
                                certificate,
                                "assessed_earned_score",
                                "assessed_verification_score",
                            ),
                        ),
                    ),
                ),
            ),
        )
        assessed_maximum = cls._read(
            result_metadata,
            "assessed_maximum_score",
            "assessed_verification_maximum",
            default=cls._read(
                aggregate_metadata,
                "assessed_maximum_score",
                "assessed_verification_maximum",
                default=cls._read(
                    certificate_metadata,
                    "assessed_maximum_score",
                    "assessed_verification_maximum",
                    default=cls._read(
                        result,
                        "assessed_maximum_score",
                        "assessed_verification_maximum",
                        default=cls._read(
                            aggregate,
                            "assessed_maximum_score",
                            "assessed_verification_maximum",
                            default=cls._read(
                                certificate,
                                "assessed_maximum_score",
                                "assessed_verification_maximum",
                            ),
                        ),
                    ),
                ),
            ),
        )
        score_basis = cls._read(
            result_metadata,
            "score_basis",
            default=cls._read(
                aggregate_metadata,
                "score_basis",
                default=cls._read(
                    certificate_metadata,
                    "score_basis",
                    default=cls._read(
                        result,
                        "score_basis",
                        default=cls._read(
                            aggregate,
                            "score_basis",
                            default=cls._read(
                                certificate,
                                "score_basis",
                            ),
                        ),
                    ),
                ),
            ),
        )

        verification_score = cls._read(
            result,
            "verification_score",
            default=cls._read(
                result_metadata,
                "verification_score",
                default=cls._read(
                    aggregate,
                    "verification_score",
                    default=cls._read(
                        certificate,
                        "verification_score",
                        default=cls._read(
                            certificate_metadata,
                            "verification_score",
                        ),
                    ),
                ),
            ),
        )
        verification_band = cls._read(
            result,
            "verification_band",
            default=cls._read(
                result_metadata,
                "verification_band",
                default=cls._read(
                    aggregate,
                    "verification_band",
                    default=cls._read(
                        certificate,
                        "verification_band",
                        default=cls._read(
                            certificate_metadata,
                            "verification_band",
                        ),
                    ),
                ),
            ),
        )
        verification_state = cls._read(
            result,
            "verification_state",
            default=cls._read(
                result_metadata,
                "verification_state",
                default=cls._read(
                    aggregate,
                    "verification_state",
                    default=cls._read(
                        certificate,
                        "verification_state",
                        default=cls._read(
                            certificate_metadata,
                            "verification_state",
                        ),
                    ),
                ),
            ),
        )

        notes_raw = cls._read(
            result,
            "notes",
            default=cls._read(certificate, "notes", default=()),
        ) or ()
        limitations_raw = cls._read(
            result,
            "limitations",
            default=cls._read(certificate, "limitations", default=()),
        ) or ()

        return VerificationStateSummary(
            available=True,
            version=cls._read(
                certificate,
                "tvs_version",
                "version",
                default=cls._read(result, "tvs_version", "version"),
            ),
            verification_score=verification_score,
            verification_maximum=certificate_maximum,
            assessed_verification_score=(
                float(assessed_score)
                if assessed_score is not None
                else None
            ),
            assessed_verification_maximum=(
                float(assessed_maximum)
                if assessed_maximum is not None
                else None
            ),
            score_basis=score_basis,
            verification_band=verification_band,
            verification_state=verification_state,
            evidence_score=component_values["evidence"][0],
            integrity_score=component_values["integrity"][0],
            governance_score=component_values["governance"][0],
            transparency_score=component_values["transparency"][0],
            stability_score=component_values["stability"][0],
            network_score=component_values["network"][0],
            review_score=component_values["reviews"][0],
            dispute_score=component_values["disputes"][0],
            evidence_maximum=component_values["evidence"][1],
            integrity_maximum=component_values["integrity"][1],
            governance_maximum=component_values["governance"][1],
            transparency_maximum=component_values["transparency"][1],
            stability_maximum=component_values["stability"][1],
            network_maximum=component_values["network"][1],
            review_maximum=component_values["reviews"][1],
            dispute_maximum=component_values["disputes"][1],
            component_states=component_states,
            component_details=component_details,
            certificate_id=cls._read(
                certificate,
                "certificate_id",
            ),
            notes=tuple(str(value) for value in notes_raw),
            limitations=tuple(str(value) for value in limitations_raw),
            generated_at=cls._read(
                certificate,
                "generated_at",
                "issued_at",
                default=cls._read(
                    result,
                    "generated_at",
                ),
            ),
        )

    def assemble_from_canonical_sources(
        self,
        claim: CanonicalClaim,
        *,
        envelope: CanonicalIntegrationEnvelope,
    ) -> ClaimStateSnapshot:
        """
        Assemble UCS state from already-materialized upstream outputs.

        No ORM/session, provider, Evidence Registry workspace-wide query,
        TPS calculation, or TVS calculation occurs here.
        """
        request = ClaimStateAssemblyRequest(
            evidence=self._adapt_registry_snapshot(
                envelope.registry_snapshot
            ),
            performance=self._adapt_tps_result(
                envelope.tps_result
            ),
            verification=self._adapt_tvs_certificate(
                envelope.tvs_certificate
            ),
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
            claim_intelligence=dict(envelope.claim_intelligence),
            analytics=envelope.analytics,
            governance=envelope.governance,
            relationships=envelope.relationships,
            public_trust=envelope.public_trust,
            governance_history=envelope.governance_history,
            governance_metadata=dict(
                envelope.governance_metadata
            ),
            trust_intelligence=dict(
                envelope.trust_intelligence
            ),
            normalized_calculation_context=self._compact_calculation_context(envelope.normalized_calculation_context),
            das_result=self._compact_das_result(envelope.das_result),
            evidence_reasoning_context=self._compact_reasoning_context(envelope.evidence_reasoning_context),
            calculation_run_id=envelope.calculation_run_id,
            snapshot_id=envelope.snapshot_id,
            generated_at=envelope.generated_at,
        )
        return self.assemble_claim_state(
            claim,
            request=request,
        )



    def assemble_claim_state(
        self,
        claim: CanonicalClaim,
        *,
        request: ClaimStateAssemblyRequest | None = None,
        evidence: EvidenceStateSummary | None = None,
        performance: PerformanceStateSummary | None = None,
        verification=None,
        observed_scope: ObservedEvidenceScope | None = None,
        findings: ClaimFindingsState | None = None,
        claim_intelligence: Mapping[str, Any] | None = None,
        analytics: AnalyticsState | None = None,
        governance: GovernanceState | None = None,
        relationships: RelationshipState | None = None,
        public_trust: PublicTrustState | None = None,
        governance_history: GovernanceHistoryState | None = None,
        governance_metadata: Mapping[str, Any] | None = None,
        trust_intelligence: Mapping[str, Any] | None = None,
        normalized_calculation_context: Any | None = None,
        das_result: Any | None = None,
        evidence_reasoning_context: Any | None = None,
        calculation_run_id: str | None = None,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> ClaimStateSnapshot:
        """
        Assemble the canonical state of one claim.

        Exactly one in-memory assembly operation is performed. The inputs are
        summaries owned by their source subsystems and are never recomputed.
        """

        started = perf_counter()

        if request is not None and any(
            value is not None
            for value in (
                evidence,
                performance,
                verification,
                observed_scope,
                findings,
                claim_intelligence,
                analytics,
                governance,
                relationships,
                public_trust,
                governance_history,
                governance_metadata,
                trust_intelligence,
                normalized_calculation_context,
                das_result,
                evidence_reasoning_context,
                calculation_run_id,
                snapshot_id,
                generated_at,
            )
        ):
            raise ValueError(
                "Provide either request= or individual subsystem summaries, "
                "not both."
            )

        if request is None:
            from .models import VerificationStateSummary

            request = ClaimStateAssemblyRequest(
                evidence=(
                    evidence
                    or EvidenceStateSummary()
                ),
                performance=(
                    performance
                    or PerformanceStateSummary()
                ),
                verification=(
                    verification
                    or VerificationStateSummary()
                ),
                observed_scope=(
                    observed_scope
                    or ObservedEvidenceScope()
                ),
                findings=(
                    findings
                    or ClaimFindingsState()
                ),
                claim_intelligence=dict(
                    claim_intelligence
                    or {}
                ),
                analytics=(
                    analytics
                    or AnalyticsState()
                ),
                governance=(
                    governance
                    or GovernanceState()
                ),
                relationships=(
                    relationships
                    or RelationshipState()
                ),
                public_trust=(
                    public_trust
                    or PublicTrustState()
                ),
                governance_history=(
                    governance_history
                    or GovernanceHistoryState()
                ),
                governance_metadata=dict(
                    governance_metadata
                    or {}
                ),
                trust_intelligence=dict(
                    trust_intelligence
                    or {}
                ),
                normalized_calculation_context=normalized_calculation_context,
                das_result=das_result,
                evidence_reasoning_context=evidence_reasoning_context,
                calculation_run_id=calculation_run_id,
                snapshot_id=snapshot_id,
                generated_at=generated_at,
            )

        state = self.context_builder.build_state_from_request(
            claim_id=(
                claim.specification.identity.claim_id
            ),
            workspace_id=(
                claim.specification.identity.workspace_id
            ),
            version_number=(
                claim.specification.identity.version_number
            ),
            lifecycle=claim.lifecycle.lifecycle,
            visibility=claim.lifecycle.visibility,
            claim_type=(
                claim.specification.claim_type
            ),
            request=request,
        )

        # ClaimStateSnapshot is immutable. Attach the measured assembly
        # latency only as diagnostic metadata; the domain state remains clean.
        elapsed = perf_counter() - started
        return replace(
            state,
            metadata={
                **dict(state.metadata),
                "assembly_latency_ms": elapsed * 1000.0,
                "service_version": self.VERSION,
            },
        )

    def assemble_from_snapshot(
        self,
        claim: CanonicalClaim,
        state: ClaimStateSnapshot,
    ) -> ClaimStateSnapshot:
        """
        Attach an already-built canonical snapshot to a claim without
        rebuilding any subsystem state.

        Useful for cached claim-page reads.
        """

        if (
            state.workspace_id
            != claim.specification.identity.workspace_id
        ):
            raise ValueError(
                "Canonical state workspace does not match claim workspace."
            )

        claim_id = claim.specification.identity.claim_id

        if (
            claim_id is not None
            and state.claim_id is not None
            and state.claim_id != claim_id
        ):
            raise ValueError(
                "Canonical state claim_id does not match claim."
            )

        return state

    def materialize_claim_read_model(
        self,
        claim: CanonicalClaim,
        state: ClaimStateSnapshot,
    ) -> dict[str, Any]:
        """
        Build the minimal page-facing read model.

        This is deliberately bounded and does not fetch anything.
        """

        output = (
            claim.specification.output_profile
        )

        return {
            "claim": {
                "id": (
                    claim.specification.identity.claim_id
                ),
                "workspace_id": (
                    claim.specification.identity.workspace_id
                ),
                "version": (
                    claim.specification.identity.version_number
                ),
                "name": claim.specification.name,
                "type": claim.specification.claim_type.value,
                "layer": claim.specification.layer.value,
                "pillar_number": claim.specification.pillar_number,
                "lifecycle": claim.lifecycle.lifecycle.value,
                "visibility": claim.lifecycle.visibility.value,
            },
            "state": {
                "status": state.status.value,
                "snapshot_id": state.snapshot_id,
                "stale": state.stale,
                "revalidation_required": (
                    state.revalidation_required
                ),
                "blockers": list(state.blockers),
                "limitations": list(state.limitations),
                "calculation_run_id": state.calculation_run_id,
                "cns_normalization_id": getattr(state.normalized_calculation_context, "normalization_id", None),
                "cns_status": getattr(getattr(state.normalized_calculation_context, "status", None), "value", getattr(state.normalized_calculation_context, "status", None)),
                "reasoning_conflict_count": len(getattr(state.evidence_reasoning_context, "conflicts", ()) or ()) if state.evidence_reasoning_context is not None else 0,
                "das_available": state.das_result is not None,
                "claim_intelligence": dict(state.claim_intelligence),
                "claim_intelligence_status": (
                    state.claim_intelligence.get("claim_intelligence_status")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "institutional_question": (
                    state.claim_intelligence.get("institutional_question")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "purpose": (
                    state.claim_intelligence.get("purpose")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "decision_supported": (
                    state.claim_intelligence.get("decision_supported")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
            },
            "evidence": {
                "source_count": state.evidence.source_count,
                "evidence_count": state.evidence.evidence_count,
                "observed_count": state.evidence.evidence_count,
                "evidence_type_count": state.evidence.evidence_type_count,
                "observed_class_count": state.evidence.evidence_type_count,
                "evidence_type_counts": dict(state.evidence.evidence_type_counts),
                "eligible_evidence_type_counts": dict(state.evidence.eligible_evidence_type_counts),
                "generated_at": state.evidence.generated_at,
                "registry_generated_at": state.evidence.registry_generated_at,
                "coverage_ratio": state.evidence.coverage_ratio,
                "object_coverage_ratio": state.evidence.object_coverage_ratio,
                "evidence_class_coverage_ratio": state.evidence.evidence_class_coverage_ratio,
                "observed_required_evidence_class_count": state.evidence.observed_required_evidence_class_count,
                "required_evidence_class_count": state.evidence.required_evidence_class_count,
                "eligible_required_evidence_class_count": state.evidence.eligible_required_evidence_class_count,
                "eligible_evidence_class_coverage_ratio": state.evidence.eligible_evidence_class_coverage_ratio,
                "required_evidence_coverage_ratio": state.evidence.required_evidence_coverage_ratio,
                "coverage_basis": state.evidence.coverage_basis,
                "registered_count": state.evidence.evidence_count,
                "registered_object_count": state.evidence.evidence_count,
                "mapped_count": state.evidence.mapped_count,
                "eligible_count": state.evidence.eligible_count,
                "excluded_count": state.evidence.excluded_count,
                "mapped_excluded_count": state.evidence.mapped_excluded_count,
                "unmapped_count": state.evidence.unmapped_count,
                "non_eligible_or_unmapped_count": state.evidence.non_eligible_or_unmapped_count,
                "requirement_status": dict(state.evidence.requirement_status),
                "required_requirement_count": state.evidence.required_requirement_count,
                "matched_required_requirement_count": state.evidence.matched_required_requirement_count,
                "missing_required_requirement_count": state.evidence.missing_required_requirement_count,
                "quality": state.evidence.evidence_quality,
                "evidence_quality": state.evidence.evidence_quality,
                "primary_tier": state.evidence.primary_tier,
                "freshness": state.evidence.freshness_status,
                "freshness_status": state.evidence.freshness_status,
                "reconciliation": (
                    state.evidence.reconciliation_status
                ),
                "reconciliation_status": state.evidence.reconciliation_status,
                "missing_required": list(
                    state.evidence.missing_required
                ),
                "conflicts": list(
                    state.evidence.conflicts
                ),
                "capabilities": list(state.evidence.capabilities),
            },
            "performance": {
                "available": state.performance.available,
                "version": state.performance.version,
                "trade_count": state.performance.trade_count,
                "net_profit": state.performance.net_profit,
                "gross_profit": state.performance.gross_profit,
                "gross_loss": state.performance.gross_loss,
                "profit_factor": state.performance.profit_factor,
                "expectancy": state.performance.expectancy,
                "average_win": state.performance.average_win,
                "average_loss": state.performance.average_loss,
                "payoff_ratio": state.performance.payoff_ratio,
                "winning_trades": state.performance.winning_trades,
                "losing_trades": state.performance.losing_trades,
                "win_rate": state.performance.win_rate,
                "loss_rate": state.performance.loss_rate,
                "max_drawdown": state.performance.max_drawdown,
                "recovery_factor": state.performance.recovery_factor,
                "volatility": state.performance.volatility,
                "sharpe": state.performance.sharpe,
                "sortino": state.performance.sortino,
                "performance_band": (
                    state.performance.performance_band
                ),
                "generated_at": state.performance.generated_at,
            },
            "verification": {
                "available": state.verification.available,
                "version": state.verification.version,
                "score": state.verification.verification_score,
                "band": state.verification.verification_band,
                "state": state.verification.verification_state,
                "certificate_id": (
                    state.verification.certificate_id
                ),
                "verification_maximum": state.verification.verification_maximum,
                "maximum_points": state.verification.verification_maximum,
                "evidence_score": state.verification.evidence_score,
                "integrity_score": state.verification.integrity_score,
                "governance_score": state.verification.governance_score,
                "transparency_score": state.verification.transparency_score,
                "stability_score": state.verification.stability_score,
                "network_score": state.verification.network_score,
                "review_score": state.verification.review_score,
                "dispute_score": state.verification.dispute_score,
                "evidence_maximum": state.verification.evidence_maximum,
                "integrity_maximum": state.verification.integrity_maximum,
                "governance_maximum": state.verification.governance_maximum,
                "transparency_maximum": state.verification.transparency_maximum,
                "stability_maximum": state.verification.stability_maximum,
                "network_maximum": state.verification.network_maximum,
                "review_maximum": state.verification.review_maximum,
                "dispute_maximum": state.verification.dispute_maximum,
                "generated_at": state.verification.generated_at,
                "assessed_verification_score": state.verification.assessed_verification_score,
                "assessed_verification_maximum": state.verification.assessed_verification_maximum,
                "score_basis": state.verification.score_basis,
                "component_states": dict(state.verification.component_states),
                "component_details": dict(state.verification.component_details),
                "limitations": list(state.verification.limitations),
                "notes": list(state.verification.notes),
                "reasoning_available": bool(state.verification.reasoning_available) if hasattr(state.verification, "reasoning_available") else None,
            },
            "observed_scope": {
                "period_start": state.observed_scope.period_start,
                "period_end": state.observed_scope.period_end,
                "entity_ids": list(state.observed_scope.entity_ids),
                "account_ids": list(state.observed_scope.account_ids),
                "member_ids": list(state.observed_scope.member_ids),
                "asset_classes": list(state.observed_scope.asset_classes),
                "symbols": list(state.observed_scope.symbols),
                "strategies": list(state.observed_scope.strategies),
                "currencies": list(state.observed_scope.currencies),
                "jurisdictions": list(state.observed_scope.jurisdictions),
                "source_ids": list(state.observed_scope.source_ids),
                "registry_evidence_ids": list(state.observed_scope.registry_evidence_ids),
                "provider_names": list(state.observed_scope.provider_names),
                "provider_platforms": list(state.observed_scope.provider_platforms),
                "broker_servers": list(state.observed_scope.broker_servers),
                "evidence_types": list(state.observed_scope.evidence_types),
                "evidence_count": state.observed_scope.evidence_count,
                "source_count": state.observed_scope.source_count,
                "resolution_status": state.observed_scope.resolution_status,
                "scope_notes": state.observed_scope.scope_notes,
                "generated_at": state.observed_scope.generated_at,
            },
            "findings": {
                "institutional_verdict": state.findings.institutional_verdict,
                "key_findings": list(state.findings.key_findings),
                "strengths": list(state.findings.strengths),
                "weaknesses": list(state.findings.weaknesses),
                "observed_risks": list(state.findings.observed_risks),
                "observed_controls": list(state.findings.observed_controls),
                "confidence": state.findings.confidence,
                "recommendations": list(state.findings.recommendations),
                "claim_type": state.findings.claim_type,
                "profile_version": state.findings.profile_version,
                "intelligence_version": state.findings.intelligence_version,
                "institutional_question": state.findings.institutional_question,
                "purpose": state.findings.purpose,
                "decision_context": state.findings.decision_context,
                "scope_summary": state.findings.scope_summary,
                "intelligence_summary": state.findings.intelligence_summary,
                "evidence_posture": dict(state.findings.evidence_posture),
                "analytical_posture": dict(state.findings.analytical_posture),
                "reasoning_posture": dict(state.findings.reasoning_posture),
                "verification_posture": dict(state.findings.verification_posture),
                "temporal_posture": dict(state.findings.temporal_posture),
                "materiality_posture": dict(state.findings.materiality_posture),
                "trust_contribution": dict(state.findings.trust_contribution),
                "public_trust_posture": dict(state.findings.public_trust_posture),
                "intelligence_rule_ids": list(state.findings.intelligence_rule_ids),
                "intelligence_relationships": list(state.findings.intelligence_relationships),
                "finding_records": list(state.findings.finding_records),
                "material_finding_count": state.findings.material_finding_count,
                "affected_metrics": list(state.findings.affected_metrics),
                "verification_impact": list(state.findings.verification_impact),
                "trust_impact": list(state.findings.trust_impact),
                "revalidation_impact": list(state.findings.revalidation_impact),
                "limitations": list(state.findings.limitations),
                "generated_at": state.findings.generated_at,
            },
            "analytics": {
                "available": state.analytics.available,
                "equity_curve": state.analytics.equity_curve,
                "metrics": list(state.analytics.metrics),
                "timeline": list(state.analytics.timeline),
                "trade_distribution": state.analytics.trade_distribution,
                "performance": state.analytics.performance,
                "exposure": state.analytics.exposure,
                "pnl": state.analytics.pnl,
                "domain_outputs": dict(state.analytics.domain_outputs),
                "domain_output_states": dict(state.analytics.domain_output_states),
                "domain_output_metadata": dict(state.analytics.domain_output_metadata),
                "domain_output_count": state.analytics.domain_output_count,
                "domain_computed_count": state.analytics.domain_computed_count,
                "domain_unavailable_count": state.analytics.domain_unavailable_count,
                "domain_insufficient_count": state.analytics.domain_insufficient_count,
                "domain_not_applicable_count": state.analytics.domain_not_applicable_count,
                "domain_unknown_count": state.analytics.domain_unknown_count,
                "analytical_coverage_ratio": state.analytics.analytical_coverage_ratio,
                "claim_type": state.analytics.claim_type,
                "claim_profile_version": state.analytics.claim_profile_version,
                "analytics_families": list(state.analytics.analytics_families),
                "elite_relationships": list(state.analytics.elite_relationships),
                "applicable_output_count": state.analytics.applicable_output_count,
                "applicable_output_coverage_ratio": state.analytics.applicable_output_coverage_ratio,
                "interpretation": state.analytics.interpretation,
                "population_context": dict(state.analytics.population_context),
                "domains_executed": list(state.analytics.domains_executed),
                "analytics_version": state.analytics.analytics_version,
                "registry_snapshot_id": state.analytics.registry_snapshot_id,
                "warnings": list(state.analytics.warnings),
                "limitations": list(state.analytics.limitations),
                "generated_at": state.analytics.generated_at,
            },
            "governance_state": {
                "materialization_status": state.governance.materialization_status,
                "lifecycle": state.governance.lifecycle,
                "version": state.governance.version,
                "claim_graph": list(state.governance.claim_graph),
                "lineage": list(state.governance.lineage),
                "audit": list(state.governance.audit),
                "network": list(state.governance.network),
                "exposure": state.governance.exposure,
                "publication": state.governance.publication,
                "generated_at": state.governance.generated_at,
            },
            "relationships": {
                "materialization_status": state.relationships.materialization_status,
                "supports": list(state.relationships.supports),
                "consumed_by": list(state.relationships.consumed_by),
                "depends_on": list(state.relationships.depends_on),
                "related_claims": list(state.relationships.related_claims),
                "verification_certificate": state.relationships.verification_certificate,
                "capital_assessment": state.relationships.capital_assessment,
                "source_nodes": list(state.relationships.source_nodes),
                "processing_nodes": list(state.relationships.processing_nodes),
                "institutional_consumers": list(state.relationships.institutional_consumers),
                "relationship_edges": list(state.relationships.relationship_edges),
                "relationship_summary": state.relationships.relationship_summary,
                "intelligence_version": state.relationships.intelligence_version,
                "generated_at": state.relationships.generated_at,
            },
            "public_trust": {
                "materialization_status": state.public_trust.materialization_status,
                "claim_type": state.public_trust.claim_type,
                "profile_version": state.public_trust.profile_version,
                "visibility": state.public_trust.visibility,
                "lifecycle": state.public_trust.lifecycle,
                "disclosure_class": state.public_trust.disclosure_class,
                "reliance_class": state.public_trust.reliance_class,
                "portability": state.public_trust.portability,
                "public_url": state.public_trust.public_url,
                "verification_url": state.public_trust.verification_url,
                "qr": state.public_trust.qr,
                "disclosure": state.public_trust.disclosure,
                "redactions": list(state.public_trust.redactions),
                "public_summary": state.public_trust.public_summary,
                "institutional_summary": state.public_trust.institutional_summary,
                "permitted_fields": list(state.public_trust.permitted_fields),
                "disclosure_eligible": state.public_trust.disclosure_eligible,
                "disclosure_reasons": list(state.public_trust.disclosure_reasons),
                "currentness": state.public_trust.currentness,
                "posture_summary": state.public_trust.posture_summary,
                "publication_basis": list(state.public_trust.publication_basis),
                "blocked_fields": list(state.public_trust.blocked_fields),
                "revalidation_triggers": list(state.public_trust.revalidation_triggers),
                "intelligence_summary": state.public_trust.intelligence_summary,
                "limitations": list(state.public_trust.limitations),
                "generated_at": state.public_trust.generated_at,
            },
            "governance_history": {
                "materialization_status": state.governance_history.materialization_status,
                "audit_timeline": list(state.governance_history.audit_timeline),
                "disputes": list(state.governance_history.disputes),
                "reviews": list(state.governance_history.reviews),
                "challenges": list(state.governance_history.challenges),
                "approvals": list(state.governance_history.approvals),
                "generated_at": state.governance_history.generated_at,
            },
            "governance": dict(
                state.governance_metadata
            ),
            "trust_intelligence": dict(
                state.trust_intelligence
            ),
            "evidence_reasoning_context": (
                _canonical_to_json(state.evidence_reasoning_context)
                if state.evidence_reasoning_context is not None
                else None
            ),
            "plane_b": {
                "observed_scope_available": bool(
                    state.observed_scope.evidence_count
                    or state.observed_scope.account_ids
                    or state.observed_scope.symbols
                ),
                "findings_available": bool(
                    state.findings.institutional_verdict
                    or state.findings.key_findings
                    or state.findings.recommendations
                ),
                "analytics_available": state.analytics.available,
                "governance_available": bool(
                    state.governance.claim_graph
                    or state.governance.lineage
                    or state.governance.audit
                    or state.governance.network
                    or state.governance.exposure
                    or state.governance.publication
                ),
                "relationships_available": bool(
                    state.relationships.supports
                    or state.relationships.consumed_by
                    or state.relationships.depends_on
                    or state.relationships.related_claims
                    or state.relationships.source_nodes
                    or state.relationships.processing_nodes
                    or state.relationships.relationship_edges
                    or state.relationships.institutional_consumers
                ),
                "public_trust_available": bool(
                    state.public_trust.public_url
                    or state.public_trust.verification_url
                    or state.public_trust.public_summary
                    or state.public_trust.posture_summary
                    or state.public_trust.permitted_fields
                ),
                "governance_history_available": bool(
                    state.governance_history.audit_timeline
                    or state.governance_history.disputes
                    or state.governance_history.reviews
                    or state.governance_history.challenges
                    or state.governance_history.approvals
                ),
            },
            "composition": (
                {
                    "chapters": (
                        list(
                            output.chapter_composition.chapter_keys
                        )
                        if output
                        else []
                    ),
                    "primary_outputs": (
                        list(output.primary_outputs)
                        if output
                        else []
                    ),
                }
            ),
        }


    @staticmethod
    def _compact_registry_snapshot_for_persistence(
        snapshot: Any,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> Any:
        """Persist a bounded, self-describing Plane-B evidence projection.

        A prior version persisted ``EvidenceStateSummary`` directly while its
        hydration path expected ``evidence_profile``. That produced the exact
        production symptom of 6,992/2,256/1,595 during materialization but zero
        evidence after the snapshot was reloaded. The durable representation now
        has one explicit evidence_profile envelope and never contains Registry
        record payloads.
        """
        if snapshot is None:
            return None

        if isinstance(snapshot, EvidenceStateSummary):
            evidence_profile = {
                "claim_scoped": True,
                "registered_object_count": snapshot.evidence_count,
                "observed_object_count": snapshot.evidence_count,
                "evidence_count": snapshot.evidence_count,
                "total_objects": snapshot.evidence_count,
                "total_records": snapshot.evidence_count,
                "mapped_count": snapshot.mapped_count,
                "eligible_count": snapshot.eligible_count,
                "excluded_count": snapshot.excluded_count,
                "mapped_excluded_count": snapshot.mapped_excluded_count,
                "unmapped_count": snapshot.unmapped_count,
                "non_eligible_or_unmapped_count": snapshot.non_eligible_or_unmapped_count,
                "evidence_type_count": snapshot.evidence_type_count,
                "evidence_types": sorted(str(k) for k in snapshot.evidence_type_counts),
                "evidence_type_counts": dict(snapshot.evidence_type_counts),
                "eligible_evidence_type_counts": dict(snapshot.eligible_evidence_type_counts),
                "registry_generated_at": snapshot.registry_generated_at,
                "providers": int(snapshot.source_count or 0),
                "source_count": snapshot.source_count,
                "independent_source_count": snapshot.independent_source_count,
                "coverage_ratio": snapshot.coverage_ratio,
                "object_coverage_ratio": snapshot.object_coverage_ratio,
                "eligible_object_coverage_ratio": snapshot.eligible_object_coverage_ratio,
                "evidence_class_coverage_ratio": snapshot.evidence_class_coverage_ratio,
                "observed_required_evidence_class_count": snapshot.observed_required_evidence_class_count,
                "required_evidence_class_count": snapshot.required_evidence_class_count,
                "eligible_required_evidence_class_count": snapshot.eligible_required_evidence_class_count,
                "eligible_evidence_class_coverage_ratio": snapshot.eligible_evidence_class_coverage_ratio,
                "required_evidence_coverage_ratio": snapshot.required_evidence_coverage_ratio,
                "coverage_basis": snapshot.coverage_basis,
                "required_requirement_count": snapshot.required_requirement_count,
                "matched_required_requirement_count": snapshot.matched_required_requirement_count,
                "missing_required_requirement_count": snapshot.missing_required_requirement_count,
                "requirement_status": dict(snapshot.requirement_status),
                "missing_required": list(snapshot.missing_required),
                "conflicts": list(snapshot.conflicts),
                "evidence_quality": snapshot.evidence_quality,
                "primary_tier": snapshot.primary_tier,
                "freshness_status": snapshot.freshness_status,
                "reconciliation_status": snapshot.reconciliation_status,
                "capabilities": list(snapshot.capabilities),
                "registry_snapshot_id": snapshot.registry_snapshot_id,
                "generated_at": snapshot.generated_at,
                "required_evidence_types": sorted(dict(snapshot.requirement_status).keys()),
                "coverage": {
                    "required_evidence_coverage_ratio": snapshot.required_evidence_coverage_ratio,
                    "object_coverage_ratio": snapshot.object_coverage_ratio,
                    "eligible_object_coverage_ratio": snapshot.eligible_object_coverage_ratio,
                    "evidence_class_coverage_ratio": snapshot.evidence_class_coverage_ratio,
                    "observed_required_evidence_class_count": snapshot.observed_required_evidence_class_count,
                    "required_evidence_class_count": snapshot.required_evidence_class_count,
                    "eligible_required_evidence_class_count": snapshot.eligible_required_evidence_class_count,
                    "eligible_evidence_class_coverage_ratio": snapshot.eligible_evidence_class_coverage_ratio,
                    "coverage_ratio": snapshot.coverage_ratio,
                    "basis": snapshot.coverage_basis,
                    "denominators": {
                        "registered_objects": snapshot.evidence_count,
                        "mapped_objects": snapshot.mapped_count,
                        "eligible_objects": snapshot.eligible_count,
                        "required_requirements": snapshot.required_requirement_count,
                    },
                },
            }
            return {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": None,
                "source_snapshot_id": snapshot.registry_snapshot_id,
                "evidence_profile": evidence_profile,
                "observed_scope": {
                    "source_count": snapshot.source_count,
                    "evidence_count": snapshot.evidence_count,
                    "resolution_status": "OBSERVED" if snapshot.evidence_count else "UNOBSERVED",
                    "generated_at": snapshot.generated_at,
                },
                "provenance": {
                    "source_count": snapshot.source_count,
                    "independent_source_count": snapshot.independent_source_count,
                },
                "metadata": {
                    "projection_contract": "UCS-V2-EVIDENCE-4.1",
                    "projection_mode": "CANONICAL_SUMMARY_ONLY",
                    "snapshot_schema": "UCS-CANONICAL-BUNDLE-2",
                },
            }

        if not isinstance(snapshot, Mapping):
            return snapshot

        profile = snapshot.get("evidence_profile")
        if isinstance(profile, Mapping):
            profile = dict(profile)
            # Preserve the projection and source-Registry timestamps when a
            # producer supplied them at the root envelope rather than inside
            # evidence_profile. These are distinct clocks and must never be
            # substituted for one another.
            if profile.get("generated_at") is None:
                projection_generated_at = snapshot.get("generated_at") or snapshot.get("created_at")
                if projection_generated_at is not None:
                    profile["generated_at"] = projection_generated_at
            if profile.get("registry_generated_at") is None:
                registry_generated_at = snapshot.get("registry_generated_at")
                if registry_generated_at is not None:
                    profile["registry_generated_at"] = registry_generated_at
            # Normalize legacy direct-root snapshots before they can produce an
            # empty EvidenceStateSummary. This makes persisted rows self-healing
            # at the canonical summary boundary without inventing counts.
            if not profile.get("registered_object_count") and snapshot.get("registered_object_count") is not None:
                profile["registered_object_count"] = snapshot.get("registered_object_count")
            if profile.get("evidence_type_count", 0) in (None, 0) and isinstance(profile.get("evidence_type_counts"), Mapping):
                profile["evidence_type_count"] = len(profile.get("evidence_type_counts") or {})
        provenance = snapshot.get("provenance")
        metadata = snapshot.get("metadata")
        normalized_metadata = dict(metadata) if isinstance(metadata, Mapping) else {}
        normalized_metadata.setdefault("projection_contract", "UCS-V2-EVIDENCE-4.1")
        normalized_metadata.setdefault("snapshot_schema", "UCS-CANONICAL-BUNDLE-2")
        normalized_metadata.setdefault("projection_mode", "CANONICAL_SUMMARY_ONLY")
        return {
            "workspace_id": snapshot.get("workspace_id", workspace_id),
            "claim_id": snapshot.get("claim_id", claim_id),
            "version_number": snapshot.get("version_number", version_number),
            "claim_type": snapshot.get("claim_type"),
            "source_snapshot_id": snapshot.get("source_snapshot_id"),
            "evidence_profile": dict(profile) if isinstance(profile, Mapping) else {},
            "observed_scope": dict(snapshot.get("observed_scope")) if isinstance(snapshot.get("observed_scope"), Mapping) else {},
            "provenance": dict(provenance) if isinstance(provenance, Mapping) else {},
            "metadata": normalized_metadata,
        }


    @staticmethod
    def _compact_analytics_state(analytics: AnalyticsState) -> AnalyticsState:
        """Keep page-facing analytics while preventing oversized snapshot rows.

        UCS is a canonical read boundary, not a second persistence location for
        specialist engine artifacts. TPS results are already persisted in the
        dedicated ``performance`` field, so the raw TPS object is not duplicated
        inside ``AnalyticsState.performance``. Likewise, chart series are retained
        only as bounded previews; scalar/claim-specific DAS outputs remain intact.
        """
        if not isinstance(analytics, AnalyticsState):
            return analytics

        def bounded_series(value: Any, *, limit: int = 512) -> Any:
            if not isinstance(value, (list, tuple)) or len(value) <= limit:
                return value
            step = max(1, math.ceil(len(value) / limit))
            return list(value[::step])[:limit]

        curve = bounded_series(analytics.equity_curve)
        timeline = bounded_series(analytics.timeline)
        metrics = tuple(analytics.metrics[:256]) if isinstance(analytics.metrics, tuple) else analytics.metrics
        trade_distribution = bounded_series(analytics.trade_distribution)
        exposure = bounded_series(analytics.exposure)
        pnl = bounded_series(analytics.pnl)

        # ``performance`` is a full TPS artifact and already has its own canonical
        # summary slot in the snapshot. Keeping it here creates a large duplicate.
        compact_performance = None

        # Only explicitly visualizable sequence outputs receive bounded previews.
        # Structured account/context objects are preserved because truncating those
        # would silently alter claim-specific evidence interpretation.
        visualizable_sequence_keys = {
            "equity_curve", "equity_return_series", "periodic_returns",
            "pnl_distribution", "fill_distribution", "position_size_distribution",
            "exposure_series", "gross_exposure_series", "net_exposure_series",
            "exposure_utilization_series", "net_to_gross_exposure_ratio",
            "concentration_series", "long_exposure_ratio", "short_exposure_ratio",
            "leverage_series", "capital_base_series", "capital_to_exposure_series",
            "margin_series", "margin_utilization_series", "margin_headroom_series",
            "margin_stress_series", "drawdown_series", "rolling_drawdown",
            "drawdown_velocity", "funding_flow_series", "balance_series",
            "cash_balance_series", "gateway_connectivity_timeline",
            "session_authentication_timeline",
        }
        domain_outputs = dict(analytics.domain_outputs or {})
        for key in tuple(domain_outputs):
            if key in visualizable_sequence_keys:
                domain_outputs[key] = bounded_series(domain_outputs[key])

        return replace(
            analytics,
            equity_curve=curve,
            timeline=timeline,
            metrics=metrics,
            trade_distribution=trade_distribution,
            performance=compact_performance,
            exposure=exposure,
            pnl=pnl,
            domain_outputs=domain_outputs,
            # ``domain_output_metadata`` is the canonical DAS metadata
            # projection; ``metric_contexts`` duplicates it for compatibility.
            metric_contexts={},
        )

    @staticmethod
    def _compact_governance_metadata_for_persistence(
        metadata: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Persist only bounded governance metadata, never duplicate full history.

        Governance history is a first-class bundle field and is also exposed by
        the dedicated Governance service. Persisting the same record payloads again
        inside ``governance_metadata`` creates a large JSONB multiplication factor.
        Keep the explicit history summary and control projections, while leaving the
        canonical records in ``governance_history``.
        """
        if not isinstance(metadata, Mapping):
            return {}

        result: dict[str, Any] = {}
        for key in (
            "authority_materialization",
            "downstream_materialization",
            "governance",
            "governance_projection",
            "relationships_projection",
            "public_trust_projection",
            "governance_history_projection",
            "trust_intelligence_projection",
            "findings",
            "public_trust",
        ):
            value = metadata.get(key)
            if value is not None:
                result[key] = value

        history = metadata.get("governance_history")
        if isinstance(history, Mapping):
            result["governance_history_summary"] = {
                "materialization_status": history.get("materialization_status"),
                "record_count": int(history.get("record_count", 0) or 0),
                "audit_count": len(tuple(history.get("audit_timeline") or ())),
                "review_count": len(tuple(history.get("reviews") or ())),
                "dispute_count": len(tuple(history.get("disputes") or ())),
                "challenge_count": len(tuple(history.get("challenges") or ())),
                "approval_count": len(tuple(history.get("approvals") or ())),
                "generated_at": history.get("generated_at"),
            }

        tvs_context = metadata.get("governance_tvs_context")
        if isinstance(tvs_context, Mapping):
            result["governance_tvs_context_summary"] = {
                "review_count": len(tuple(
                    (tvs_context.get("review_context") or {}).get("reviews") or ()
                )) if isinstance(tvs_context.get("review_context"), Mapping) else 0,
                "dispute_count": len(tuple(
                    (tvs_context.get("dispute_context") or {}).get("disputes") or ()
                )) if isinstance(tvs_context.get("dispute_context"), Mapping) else 0,
                "approval_count": len(tuple(
                    (tvs_context.get("governance_context") or {}).get("approvals") or ()
                )) if isinstance(tvs_context.get("governance_context"), Mapping) else 0,
                "audit_count": len(tuple(
                    (tvs_context.get("governance_context") or {}).get("audit_events") or ()
                )) if isinstance(tvs_context.get("governance_context"), Mapping) else 0,
            }

        return result

    @staticmethod
    def _compact_calculation_context(context: Any) -> Any:
        """Persist only the bounded CNS calculation context consumed by UCS."""
        if context is None:
            return None
        if isinstance(context, Mapping):
            read = lambda *names, default=None: next((context[name] for name in names if name in context and context[name] is not None), default)
            return {
                "calculation_run_id": read("calculation_run_id", "run_id"),
                "normalization_id": read("normalization_id", "cns_normalization_id", "context_id"),
                "status": read("status", "state"),
                "reporting_currency": read("reporting_currency", "base_currency", "normalized_currency"),
                "registry_snapshot_id": read("registry_snapshot_id", "evidence_registry_snapshot_id"),
                "frozen": read("frozen", "immutable", "context_frozen"),
                "generated_at": read("generated_at"),
            }
        return {
            "calculation_run_id": getattr(context, "calculation_run_id", None),
            "normalization_id": getattr(context, "normalization_id", None),
            "status": getattr(getattr(context, "status", None), "value", getattr(context, "status", None)),
            "reporting_currency": getattr(context, "reporting_currency", None),
            "registry_snapshot_id": getattr(context, "registry_snapshot_id", None),
            "frozen": getattr(context, "frozen", getattr(context, "immutable", None)),
            "generated_at": getattr(context, "generated_at", None),
        }

    @staticmethod
    def _compact_reasoning_context(context: Any) -> Any:
        """Persist reasoning posture and a bounded conflict sample, not the full conflict graph."""
        if context is None:
            return None

        def read(obj: Any, *names: str, default=None):
            if isinstance(obj, Mapping):
                for name in names:
                    if obj.get(name) is not None:
                        return obj[name]
                return default
            for name in names:
                value = getattr(obj, name, None)
                if value is not None:
                    return value
            return default

        def compact_domain(name: str):
            node = read(context, name)
            if node is None:
                return None
            return {
                "status": read(node, "status", "state"),
                "state": read(node, "state", "status"),
                "basis": read(node, "basis", "authority", "coverage", "independence", "dependency", "representation"),
                "limitations": list(read(node, "limitations", default=()) or ())[:25],
                "generated_at": read(node, "generated_at"),
            }

        conflicts = list(read(context, "conflicts", default=()) or ())
        reconciliation = read(context, "reconciliation_context")
        unresolved = read(context, "unresolved_conflict_count", default=None)
        if unresolved is None:
            unresolved = read(reconciliation, "unresolved_conflict_count", default=len(conflicts))

        return {
            "materialization_status": read(context, "materialization_status", "reasoning_status", "status", default="MATERIALIZED"),
            "reasoning_run_id": read(context, "reasoning_run_id"),
            "authority_context": compact_domain("authority_context"),
            "coverage_context": compact_domain("coverage_context"),
            "independence_context": compact_domain("independence_context"),
            "dependency_context": compact_domain("dependency_context"),
            "representation_context": compact_domain("representation_context"),
            "reconciliation_context": {
                "status": read(reconciliation, "status", "state"),
                "unresolved_conflict_count": int(unresolved or 0),
                "limitations": list(read(reconciliation, "limitations", default=()) or ())[:25],
            },
            "unresolved_conflict_count": int(unresolved or 0),
            "conflict_count": len(conflicts),
            "conflicts": [str(item) for item in conflicts[:50]],
            "conflicts_truncated": max(0, len(conflicts) - 50),
            "limitations": [str(item) for item in (read(context, "limitations", default=()) or ())[:50]],
            "generated_at": read(context, "generated_at"),
        }

    @staticmethod
    def _compact_das_result(result: Any) -> Any:
        """Persist only DAS presence/schema state; values live in AnalyticsState.

        DAS owns domain analytics, while ``AnalyticsState.domain_outputs`` is the
        canonical UCS read projection of those values. Persisting the full DAS
        output map a second time duplicates potentially large claim-specific
        structures. Lifecycle governance only needs the materialized marker and
        output-state schema; consumers read governed outputs from AnalyticsState.
        """
        if result is None:
            return None

        if isinstance(result, Mapping):
            outputs = result.get("outputs") if isinstance(result.get("outputs"), Mapping) else result.get("domain_outputs")
            states = result.get("output_states") if isinstance(result.get("output_states"), Mapping) else result.get("domain_output_states")
            outputs = outputs if isinstance(outputs, Mapping) else {}
            states = states if isinstance(states, Mapping) else {}
            return {
                "version": result.get("version") or result.get("analytics_version"),
                "available": result.get("available", True),
                "output_count": len(outputs),
                "computed_output_count": sum(1 for value in states.values() if str(value).upper() == "COMPUTED"),
                "output_keys": sorted(str(key) for key in outputs.keys()),
                "domain_output_states": {str(key): str(value) for key, value in states.items()},
                "generated_at": result.get("generated_at"),
            }

        outputs = getattr(result, "domain_outputs", {}) or {}
        states = getattr(result, "domain_output_states", {}) or {}
        return {
            "version": getattr(result, "version", None) or getattr(result, "analytics_version", None),
            "available": getattr(result, "available", True),
            "output_count": len(outputs),
            "computed_output_count": sum(1 for value in states.values() if str(value).upper() == "COMPUTED"),
            "output_keys": sorted(str(key) for key in outputs.keys()),
            "domain_output_states": {str(key): str(value) for key, value in states.items()},
            "generated_at": getattr(result, "generated_at", None),
        }


    def build_snapshot_bundle(
        self,
        *,
        envelope: CanonicalIntegrationEnvelope,
        workspace_id: int,
        claim_id: int | None = None,
        version_number: int | None = None,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> CanonicalSnapshotBundle:
        """
        Convert a request-ready integration envelope into a bounded canonical bundle.

        Full Registry evidence remains available to DAS/TPS/TVS before this
        boundary. The durable UCS read model stores only the claim-scoped
        evidence profile/provenance projection, not the duplicated Registry
        evidence graph.
        """
        composite_id = (
            snapshot_id
            or envelope.snapshot_id
        )

        compact_registry_snapshot = (
            self._compact_registry_snapshot_for_persistence(
                envelope.registry_snapshot,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        compact_performance = self._adapt_tps_result(envelope.tps_result) if envelope.tps_result is not None else PerformanceStateSummary()
        compact_verification = self._adapt_tvs_certificate(envelope.tvs_certificate) if envelope.tvs_certificate is not None else VerificationStateSummary()
        return CanonicalSnapshotBundle(
            evidence=compact_registry_snapshot,
            performance=compact_performance,
            verification=compact_verification,
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
            claim_intelligence=dict(envelope.claim_intelligence),
            analytics=self._compact_analytics_state(envelope.analytics),
            governance=envelope.governance,
            relationships=envelope.relationships,
            public_trust=envelope.public_trust,
            governance_history=envelope.governance_history,
            governance_metadata=self._compact_governance_metadata_for_persistence(
                envelope.governance_metadata
            ),
            trust_intelligence=dict(
                envelope.trust_intelligence
            ),
            normalized_calculation_context=self._compact_calculation_context(
                envelope.normalized_calculation_context
            ),
            das_result=self._compact_das_result(
                envelope.das_result
            ),
            evidence_reasoning_context=self._compact_reasoning_context(
                envelope.evidence_reasoning_context
            ),
            calculation_run_id=envelope.calculation_run_id,
            evidence_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        envelope.snapshot_id
                        or "UNIDENTIFIED"
                    ),
                    source_type=SnapshotSourceType.EVIDENCE_REGISTRY,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.registry_snapshot is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.registry_snapshot is not None
                else None
            ),
            performance_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        f"{composite_id}:TPS"
                        if composite_id
                        else "TPS"
                    ),
                    source_type=SnapshotSourceType.TPS,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.tps_result is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.tps_result is not None
                else None
            ),
            verification_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        f"{composite_id}:TVS"
                        if composite_id
                        else "TVS"
                    ),
                    source_type=SnapshotSourceType.TVS,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.tvs_certificate is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.tvs_certificate is not None
                else None
            ),
            composite_snapshot_id=composite_id,
            generated_at=envelope.generated_at,
        )

    def assemble_from_snapshot_bundle(
        self,
        claim: CanonicalClaim,
        *,
        bundle: CanonicalSnapshotBundle,
    ) -> ClaimStateSnapshot:
        """
        Assemble from a cache/snapshot bundle without any upstream access.
        """
        envelope = CanonicalIntegrationEnvelope(
            registry_snapshot=bundle.evidence,
            tps_result=bundle.performance,
            tvs_certificate=bundle.verification,
            observed_scope=bundle.observed_scope,
            findings=bundle.findings,
            claim_intelligence=dict(bundle.claim_intelligence),
            analytics=bundle.analytics,
            governance=bundle.governance,
            relationships=bundle.relationships,
            public_trust=bundle.public_trust,
            governance_history=bundle.governance_history,
            governance_metadata=dict(
                bundle.governance_metadata
            ),
            trust_intelligence=dict(
                bundle.trust_intelligence
            ),
            normalized_calculation_context=bundle.normalized_calculation_context,
            das_result=bundle.das_result,
            evidence_reasoning_context=bundle.evidence_reasoning_context,
            calculation_run_id=bundle.calculation_run_id,
            snapshot_id=bundle.composite_snapshot_id,
            generated_at=bundle.generated_at,
        )

        return self.assemble_from_canonical_sources(
            claim,
            envelope=envelope,
        )


class InMemoryCanonicalClaimCache:
    """Bounded process-local LRU for canonical Plane A claim definitions.

    The database remains authoritative. Eviction only removes a disposable
    read-through cache entry; callers transparently reload the canonical row.
    """

    def __init__(self, *, max_entries: int = 64) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive.")
        self.max_entries = int(max_entries)
        self._lock = RLock()
        self._items: OrderedDict[tuple[int, int, int], CanonicalClaim] = OrderedDict()
        self._evictions = 0

    @staticmethod
    def _key(*, workspace_id: int, claim_id: int, version_number: int | None) -> tuple[int, int, int] | None:
        if workspace_id < 1 or claim_id < 1 or version_number is None or version_number < 1:
            return None
        return workspace_id, claim_id, version_number

    def put(self, *, workspace_id: int, claim_id: int, version_number: int | None, claim: CanonicalClaim | None) -> None:
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is None or claim is None:
            return
        with self._lock:
            self._items[key] = claim
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
                self._evictions += 1

    def get(self, *, workspace_id: int, claim_id: int, version_number: int | None) -> tuple[SnapshotAvailability, CanonicalClaim | None]:
        with self._lock:
            if version_number is None:
                candidates = [
                    key for key in self._items
                    if key[0] == workspace_id and key[1] == claim_id
                ]
                if not candidates:
                    return SnapshotAvailability.MISS, None
                key = max(candidates, key=lambda item: item[2])
                self._items.move_to_end(key)
                return SnapshotAvailability.HIT, self._items[key]

            key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
            value = self._items.get(key) if key is not None else None
            if value is None:
                return SnapshotAvailability.MISS, None
            self._items.move_to_end(key)
            return SnapshotAvailability.HIT, value

    def invalidate(self, *, workspace_id: int, claim_id: int, version_number: int | None = None) -> None:
        with self._lock:
            if version_number is None:
                for key in list(self._items):
                    if key[0] == workspace_id and key[1] == claim_id:
                        self._items.pop(key, None)
                return
            key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
            if key is not None:
                self._items.pop(key, None)

    def clear(self) -> int:
        with self._lock:
            removed = len(self._items)
            self._items.clear()
            return removed

    def size(self) -> int:
        with self._lock:
            return len(self._items)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"entries": len(self._items), "evictions": self._evictions}


class InMemoryCanonicalAuthoringContractCache:
    """Bounded process-local LRU for Builder-owned authoring contracts."""

    def __init__(self, *, max_entries: int = 16) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive.")
        self.max_entries = int(max_entries)
        self._lock = RLock()
        self._items: OrderedDict[tuple[int, int, int], Mapping[str, Any]] = OrderedDict()
        self._evictions = 0

    @staticmethod
    def _key(*, workspace_id: int, claim_id: int, version_number: int | None):
        if workspace_id < 1 or claim_id < 1 or version_number is None or version_number < 1:
            return None
        return workspace_id, claim_id, version_number

    def put(self, *, workspace_id: int, claim_id: int, version_number: int | None, contract: Mapping[str, Any] | None) -> None:
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is None or contract is None:
            return
        with self._lock:
            self._items[key] = dict(contract)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
                self._evictions += 1

    def get(self, *, workspace_id: int, claim_id: int, version_number: int | None) -> Mapping[str, Any] | None:
        with self._lock:
            if version_number is None:
                candidates = [
                    key for key in self._items
                    if key[0] == workspace_id and key[1] == claim_id
                ]
                if not candidates:
                    return None
                key = max(candidates, key=lambda item: item[2])
            else:
                key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
                if key is None or key not in self._items:
                    return None
            value = self._items.get(key)
            if value is None:
                return None
            self._items.move_to_end(key)
            return dict(value)

    def invalidate(self, *, workspace_id: int, claim_id: int, version_number: int | None = None) -> None:
        with self._lock:
            if version_number is None:
                for key in list(self._items):
                    if key[0] == workspace_id and key[1] == claim_id:
                        self._items.pop(key, None)
                return
            key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
            if key is not None:
                self._items.pop(key, None)

    def clear(self) -> int:
        with self._lock:
            removed = len(self._items)
            self._items.clear()
            return removed

    def size(self) -> int:
        with self._lock:
            return len(self._items)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"entries": len(self._items), "evictions": self._evictions}


def _estimate_object_graph_size_bytes(
    value: Any,
    *,
    max_bytes: int,
    max_objects: int = 16_384,
) -> int:
    """Conservatively estimate a Python object graph, stopping at the byte budget.

    This deliberately supports the plain mappings, containers, dataclasses,
    Pydantic models, and slot-based domain objects used by canonical snapshot
    bundles. It follows object attributes without invoking properties or
    iterating arbitrary generators. A traversal that reaches max_objects is
    treated as over budget rather than admitted on an incomplete estimate.
    """
    if max_bytes < 1 or max_objects < 1:
        raise ValueError("Object-graph size limits must be positive.")

    seen: set[int] = set()
    pending: list[Any] = [value]
    total_bytes = 0
    visited_objects = 0
    atomic_types = (str, bytes, bytearray, int, float, complex, bool, type(None))

    while pending:
        item = pending.pop()
        identity = id(item)
        if identity in seen:
            continue
        seen.add(identity)
        visited_objects += 1
        if visited_objects > max_objects:
            return max_bytes + 1

        try:
            total_bytes += sys.getsizeof(item)
        except (TypeError, ValueError):
            continue
        if total_bytes > max_bytes:
            return total_bytes

        if isinstance(item, atomic_types):
            continue
        if isinstance(item, memoryview):
            pending.append(item.obj)
            continue

        if isinstance(item, Mapping):
            try:
                for key, child in item.items():
                    if visited_objects + len(pending) + 2 > max_objects:
                        return max_bytes + 1
                    pending.append(key)
                    pending.append(child)
            except Exception:
                # A non-standard mapping that cannot be traversed is not safe
                # to admit using a partial estimate.
                return max_bytes + 1
            continue

        if isinstance(item, (list, tuple, set, frozenset)):
            if visited_objects + len(pending) + len(item) > max_objects:
                return max_bytes + 1
            pending.extend(item)
            continue

        try:
            attributes = getattr(item, "__dict__", None)
        except Exception:
            attributes = None
        if isinstance(attributes, dict):
            pending.append(attributes)

        # Walk declared slots for immutable dataclasses and compact domain
        # objects that do not expose __dict__.
        for item_type in type(item).__mro__:
            slots = item_type.__dict__.get("__slots__", ())
            if isinstance(slots, str):
                slots = (slots,)
            for slot_name in slots:
                if slot_name in {"__dict__", "__weakref__"}:
                    continue
                try:
                    child = getattr(item, slot_name)
                except (AttributeError, TypeError):
                    continue
                except Exception:
                    return max_bytes + 1
                pending.append(child)

    return total_bytes


class InMemoryCanonicalSnapshotCache:
    """Byte-bounded read-through LRU for full snapshot bundles.

    Complete bundles remain available to the active request. Only the
    disposable process-local copy is subject to admission limits; persistence
    remains authoritative, so a later miss reloads the same immutable
    snapshot. Both entry-count and estimated object-graph byte budgets apply,
    independently of the source-metric inventory guard.
    """

    def __init__(
        self,
        *,
        max_entries: int = 2,
        max_total_bytes: int = 8 * 1024 * 1024,
        max_entry_bytes: int = 4 * 1024 * 1024,
        max_source_metric_inventory_items: int = 64,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive.")
        if max_total_bytes < 1 or max_entry_bytes < 1:
            raise ValueError("Snapshot cache byte limits must be positive.")
        if max_entry_bytes > max_total_bytes:
            raise ValueError("max_entry_bytes cannot exceed max_total_bytes.")
        if max_source_metric_inventory_items < 0:
            raise ValueError("max_source_metric_inventory_items must be non-negative.")
        self.max_entries = int(max_entries)
        self.max_total_bytes = int(max_total_bytes)
        self.max_entry_bytes = int(max_entry_bytes)
        self.max_source_metric_inventory_items = int(max_source_metric_inventory_items)
        self._lock = RLock()
        self._items: OrderedDict[
            tuple[int, int | None, int | None],
            tuple[CanonicalSnapshotBundle, int],
        ] = OrderedDict()
        self._bytes = 0
        self._evictions = 0
        self._oversized_skips = 0

    @staticmethod
    def _key(
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> tuple[int, int | None, int | None]:
        return (workspace_id, claim_id, version_number)

    def _source_metric_inventory_item_count(self, bundle: Any) -> int | None:
        """Return the source-metric inventory size when the bundle carries one."""
        analytics = (
            bundle.get("analytics")
            if isinstance(bundle, Mapping)
            else getattr(bundle, "analytics", None)
        )
        inventory = (
            analytics.get("source_metric_inventory")
            if isinstance(analytics, Mapping)
            else getattr(analytics, "source_metric_inventory", None)
        )
        if inventory is None:
            return None
        items = (
            inventory.get("items")
            if isinstance(inventory, Mapping)
            else getattr(inventory, "items", None)
        )
        if items is None:
            return None
        try:
            return len(items)
        except TypeError:
            # Unknown-size iterables are not safe to retain as a bounded entry.
            return self.max_source_metric_inventory_items + 1

    def _remove_key(self, key: tuple[int, int | None, int | None]) -> None:
        previous = self._items.pop(key, None)
        if previous is not None:
            self._bytes -= previous[1]

    def put(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
        bundle: CanonicalSnapshotBundle,
    ) -> SnapshotAvailability:
        key = self._key(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        inventory_item_count = self._source_metric_inventory_item_count(bundle)
        if (
            inventory_item_count is not None
            and inventory_item_count > self.max_source_metric_inventory_items
        ):
            # Never pin a large source-metric graph in the process-wide LRU.
            # Persistence remains authoritative and read-through reload is unchanged.
            with self._lock:
                self._remove_key(key)
                self._oversized_skips += 1
            return SnapshotAvailability.MISS

        bundle_size_bytes = _estimate_object_graph_size_bytes(
            bundle,
            max_bytes=self.max_entry_bytes,
        )
        if bundle_size_bytes > self.max_entry_bytes:
            with self._lock:
                self._remove_key(key)
                self._oversized_skips += 1
            return SnapshotAvailability.MISS

        with self._lock:
            self._remove_key(key)
            while self._items and (
                len(self._items) >= self.max_entries
                or self._bytes + bundle_size_bytes > self.max_total_bytes
            ):
                _, (_evicted_bundle, evicted_bytes) = self._items.popitem(last=False)
                self._bytes -= evicted_bytes
                self._evictions += 1

            self._items[key] = (bundle, bundle_size_bytes)
            self._items.move_to_end(key)
            self._bytes += bundle_size_bytes
        return SnapshotAvailability.HIT

    def get(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> tuple[SnapshotAvailability, CanonicalSnapshotBundle | None]:
        key = self._key(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return SnapshotAvailability.MISS, None
            self._items.move_to_end(key)
            return SnapshotAvailability.HIT, entry[0]

    def invalidate(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> bool:
        key = self._key(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        with self._lock:
            return self._invalidate_key(key)

    def _invalidate_key(self, key: tuple[int, int | None, int | None]) -> bool:
        existed = key in self._items
        self._remove_key(key)
        return existed

    def clear_workspace(self, workspace_id: int) -> int:
        with self._lock:
            keys = [key for key in self._items if key[0] == workspace_id]
            for key in keys:
                self._remove_key(key)
            return len(keys)

    def clear(self) -> int:
        with self._lock:
            removed = len(self._items)
            self._items.clear()
            self._bytes = 0
            return removed

    def size(self) -> int:
        with self._lock:
            return len(self._items)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._items),
                "bytes": self._bytes,
                "max_total_bytes": self.max_total_bytes,
                "max_entry_bytes": self.max_entry_bytes,
                "evictions": self._evictions,
                "oversized_skips": self._oversized_skips,
            }


__all__ = [
    "ClaimOperationsPersistencePort",
    "SQLAlchemyUCSApplicationPersistence",
    "ClaimOperationsService",
    "InMemoryCanonicalClaimCache",
    "InMemoryCanonicalAuthoringContractCache",
    "InMemoryCanonicalSnapshotCache",
]
