from __future__ import annotations

from collections import Counter
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

from .models import CanonicalTrustIntelligenceState, TICanonicalSnapshot
from .profiles import TRUST_INTELLIGENCE_PILLARS
from .composition import DRIVER_CLASSES, LAYER_MAP, classify_driver_class, layer_for_pillar

def _record(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


class TIEliteGraphProjector:
    """Canonical graph projector for Elite Trust Intelligence.

    The projector is intentionally presentation-oriented but backend-owned. It
    never calculates a separate trust score, infers missing history, or
    reconstructs lower-pillar analytics. Every value comes from canonical TI
    state, retained TI history, or the existing Temporal Trust event context.
    """

    NAME = "TIEliteGraphProjector"
    GRAPH_CONTRACT_VERSION = "TI-ELITE-V2-GRAPHS-1.0"

    DISPLAY_LABELS: dict[str, str] = {
        "FOUNDATIONAL_TRUST": "Foundational Trust",
        "OPERATIONAL_TRUST": "Operational Trust",
        "VERIFICATION_TRUST": "Verification Trust",
        "MARKET_TRUST": "Market Trust",
        "CURRENT": "Current",
        "STALE": "Stale",
        "MISSING": "Missing",
        "PROJECTION_ERROR": "Projection error",
        "UNRESOLVED": "Unresolved",
        "NO_MATERIAL_TRIGGER_OBSERVED": "Revalidation not required",
        "REVALIDATION_REQUIRED": "Revalidation required",
    }

    @classmethod
    def _display_label(cls, value: Any, fallback: str = "Detail") -> str:
        raw = str(value or "").strip()
        if not raw:
            return fallback
        normalized = raw.upper().replace("-", "_").replace(" ", "_")
        if normalized in cls.DISPLAY_LABELS:
            return cls.DISPLAY_LABELS[normalized]
        return " ".join(part.capitalize() for part in normalized.split("_") if part)

    LAYER_MAP: dict[str, tuple[str, ...]] = {
        "FOUNDATIONAL_TRUST": ("IDENTITY", "INFRASTRUCTURE", "FINANCIAL"),
        "OPERATIONAL_TRUST": ("TRADING", "RISK", "GOVERNANCE"),
        "VERIFICATION_TRUST": ("DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY"),
        "MARKET_TRUST": ("COMPLIANCE", "REPUTATION"),
    }

    @classmethod
    def project(
        cls,
        *,
        state: CanonicalTrustIntelligenceState,
        snapshot: TICanonicalSnapshot,
        historical_states: Sequence[Mapping[str, Any]] = (),
        observations: Sequence[Mapping[str, Any]] = (),
        revalidation_plan: Mapping[str, Any] | None = None,
        workspace_claim_monitoring: Mapping[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        history = tuple(item for item in historical_states if isinstance(item, Mapping))
        events = tuple(item for item in observations if isinstance(item, Mapping))
        revalidation = revalidation_plan or {}

        institutional_timeline = cls._institutional_trust_state_timeline(
            state=state,
            snapshot=snapshot,
            history=history,
        )
        pillar_matrix = cls._pillar_matrix(state)
        composition = cls._composition_graph(state)
        layer_composition = cls._layer_composition_graph(state)
        verification_composition = cls._verification_composition_graph(state)
        analytical_composition = cls._analytical_composition_graph(state)
        driver_graph = cls._driver_graph(state)
        state_trace_graph = cls._state_determination_trace_graph(state)
        driver_interaction_graph = cls._driver_interaction_graph(state)
        layer_driver_heatmap = cls._layer_driver_heatmap_graph(state)
        stability = cls._stability_timeline(state=state, snapshot=snapshot, institutional_timeline=institutional_timeline, events=events)
        coverage = cls._verification_coverage_graph(state)
        pillar_coverage_heatmap = cls._pillar_coverage_heatmap_graph(state)
        readiness = cls._readiness_state_graph(state=state, snapshot=snapshot, history=history)
        confidence = cls._confidence_evidence_quality_graph(state)
        dependency = cls._dependency_graph(state)
        pillar_intelligence = cls._pillar_intelligence_relationship_graph(state)
        analytical_relationships = cls._analytical_owner_graph(state)
        workspace_claim_lineage = cls._workspace_claim_lineage_graph(workspace_claim_monitoring or {})
        pillar_state_evolution = cls._pillar_trust_state_evolution_graph(workspace_claim_monitoring or {})
        revalidation_graph = cls._revalidation_graph(
            state=state,
            snapshot=snapshot,
            events=events,
            revalidation_plan=revalidation,
        )

        return {
            "institutional_trust_state_timeline": institutional_timeline,
            "trust_pillar_matrix": pillar_matrix,
            "trust_composition_graph": composition,
            "trust_layer_composition_graph": layer_composition,
            "trust_verification_composition_graph": verification_composition,
            "trust_analytical_composition_graph": analytical_composition,
            "trust_driver_graph": driver_graph,
            "trust_state_determination_trace_graph": state_trace_graph,
            "trust_driver_interaction_graph": driver_interaction_graph,
            "trust_layer_driver_heatmap": layer_driver_heatmap,
            "trust_stability_timeline": stability,
            "verification_coverage_graph": coverage,
            "pillar_coverage_heatmap_graph": pillar_coverage_heatmap,
            "capital_allocation_readiness_state_graph": readiness,
            "confidence_evidence_quality_graph": confidence,
            "cross_pillar_dependency_graph": dependency,
            "pillar_intelligence_relationship_graph": pillar_intelligence,
            "analytical_relationship_graph": analytical_relationships,
            "workspace_claim_lineage_graph": workspace_claim_lineage,
            "pillar_trust_state_evolution_graph": pillar_state_evolution,
            "revalidation_graph": revalidation_graph,
        }

    @classmethod
    def _base(
        cls,
        *,
        graph_id: str,
        graph_type: str,
        basis: str,
        limitations: Sequence[str] = (),
        semantic: str = "CANONICAL_TI_STATE_VISUALIZATION",
        source_system: str = "TRUST_INTELLIGENCE",
        owner: str = "TRUST_INTELLIGENCE",
    ) -> dict[str, Any]:
        return {
            "graph_id": graph_id,
            "graph_type": graph_type,
            "semantic": semantic,
            "source_system": source_system,
            "owner": owner,
            "contract_version": cls.GRAPH_CONTRACT_VERSION,
            "methodology_version": "TI-ELITE-V2-STATE-1.0",
            "basis": basis,
            "limitations": tuple(str(item) for item in limitations if str(item).strip()),
        }

    @staticmethod
    def _canonical_state_timestamp(value: Any, basis: Any) -> tuple[Any | None, str, bool]:
        """Accept only timezone-aware canonical TI snapshot timestamps.

        Temporal Trust ledger-recorded time is intentionally never an input to
        this helper. It remains available on each event as audit metadata.
        """
        allowed = {
            "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "CANONICAL_TI_SNAPSHOT_GENERATED_AT",
            "CANONICAL_TI_SNAPSHOT_TIME",
        }
        normalized_basis = str(basis or ("NOT_SUPPLIED" if value is None else "NOT_ESTABLISHED")).strip().upper()
        if value is None or value == "":
            return None, normalized_basis if normalized_basis != "NOT_ESTABLISHED" else "NOT_SUPPLIED", False
        if normalized_basis not in allowed:
            return None, normalized_basis, False
        try:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None, "INVALID_CANONICAL_TIMESTAMP", False
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None, "TIMEZONE_NOT_SUPPLIED", False
        return value, normalized_basis, True

    @classmethod
    def _institutional_trust_state_timeline(
        cls,
        *,
        state: CanonicalTrustIntelligenceState,
        snapshot: TICanonicalSnapshot,
        history: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Project retained TI state events and reconcile the current snapshot.

        The retained Temporal Trust ledger rows are individual TI_STATE_OBSERVED
        records. A current snapshot is merged into the latest retained row only
        when its timestamp, categorical state, state ID, claim, version and
        methodology all match exactly. No event is removed or deduplicated.
        """
        series: list[dict[str, Any]] = []

        def parse_aware(value: Any) -> datetime | None:
            if value is None or value == "":
                return None
            try:
                parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return None
            return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None

        retained_count = 0
        for index, item in enumerate(history):
            if not isinstance(item, Mapping):
                continue
            retained_count += 1
            raw_timestamp = item.get("snapshot_generated_at") or item.get("generated_at") or item.get("timestamp")
            raw_basis = item.get("timestamp_basis") or "NOT_SUPPLIED"
            timestamp, timestamp_basis, timestamp_valid = cls._canonical_state_timestamp(raw_timestamp, raw_basis)
            state_value = item.get("current_trust_state") or item.get("trust_state") or item.get("state")
            reasons: list[str] = []
            if not state_value:
                reasons.append("STATE_VALUE_NOT_SUPPLIED")
            if not timestamp_valid:
                reasons.append(
                    "CANONICAL_TIMESTAMP_NOT_TIMEZONE_AWARE_OR_NOT_SUPPLIED"
                    if timestamp_basis in {"TIMEZONE_NOT_SUPPLIED", "NOT_SUPPLIED"}
                    else f"CANONICAL_TIMESTAMP_NOT_ELIGIBLE:{timestamp_basis}"
                )
            event_id = item.get("event_id")
            state_id = item.get("state_id")
            series.append(
                {
                    "observation_id": str(event_id or state_id or f"retained-state-event-{index + 1}"),
                    "event_id": event_id,
                    "ledger_event_id": event_id,
                    "observation_role": "RETAINED_TI_STATE_OBSERVATION",
                    "is_current_snapshot": False,
                    "timestamp": timestamp,
                    "timestamp_basis": timestamp_basis,
                    "time_axis_eligible": bool(timestamp_valid and state_value),
                    "time_axis_exclusion_reasons": tuple(reasons),
                    "ledger_recorded_at": item.get("ledger_recorded_at") or item.get("observed_at"),
                    "ledger_timestamp_basis": item.get("ledger_timestamp_basis") or (
                        "TEMPORAL_TRUST_LEDGER_RECORDED_AT"
                        if (item.get("ledger_recorded_at") or item.get("observed_at")) is not None
                        else "NOT_SUPPLIED"
                    ),
                    "state": state_value,
                    "confidence": item.get("confidence"),
                    "readiness": item.get("readiness"),
                    "stability": item.get("stability"),
                    "trend": item.get("trend"),
                    "state_id": state_id,
                    "claim_id": item.get("claim_id"),
                    "version_number": item.get("version_number"),
                    "methodology_version": item.get("methodology_version"),
                    "source": "TRUST_INTELLIGENCE",
                    "owner": "TRUST_INTELLIGENCE",
                    "historical": True,
                    "basis": "RETAINED_TI_STATE_OBSERVATION_STORED_IN_TEMPORAL_TRUST",
                }
            )

        current_timestamp, current_basis, current_valid = cls._canonical_state_timestamp(
            snapshot.generated_at,
            "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if snapshot.generated_at is not None else "NOT_SUPPLIED",
        )
        current_state = snapshot.current_state
        current_record = {
            "observation_id": f"CURRENT:{snapshot.state_id or snapshot.claim_id or 'TI'}:{snapshot.version_number or 'NA'}",
            "event_id": None,
            "ledger_event_id": None,
            "observation_role": "CURRENT_CANONICAL_SNAPSHOT",
            "is_current_snapshot": True,
            "timestamp": current_timestamp,
            "timestamp_basis": current_basis,
            "time_axis_eligible": bool(current_valid and current_state),
            "time_axis_exclusion_reasons": () if current_valid and current_state else (
                "STATE_VALUE_NOT_SUPPLIED" if current_valid else "CURRENT_CANONICAL_TIMESTAMP_NOT_ELIGIBLE"
            ,),
            "ledger_recorded_at": None,
            "ledger_timestamp_basis": "NOT_APPLICABLE_CURRENT_SNAPSHOT",
            "state": current_state,
            "confidence": snapshot.confidence,
            "readiness": snapshot.readiness_state,
            "stability": snapshot.stability,
            "trend": snapshot.trend,
            "state_id": snapshot.state_id,
            "claim_id": snapshot.claim_id,
            "version_number": snapshot.version_number,
            "methodology_version": snapshot.methodology_version,
            "source": "TRUST_INTELLIGENCE",
            "owner": "TRUST_INTELLIGENCE",
            "historical": False,
            "basis": "CANONICAL_TI_STATE_SNAPSHOT",
        }

        current_time = parse_aware(current_timestamp)
        matching_indices: list[int] = []
        if current_time is not None and current_state:
            for index, retained in enumerate(series):
                retained_time = parse_aware(retained.get("timestamp"))
                # Strict identity: absent identifiers do not qualify for a merge.
                exact_identity = all(
                    retained.get(field) not in (None, "")
                    and current_record.get(field) not in (None, "")
                    and str(retained.get(field)) == str(current_record.get(field))
                    for field in ("state_id", "claim_id", "version_number", "methodology_version")
                )
                if (
                    retained_time == current_time
                    and str(retained.get("state") or "").upper() == str(current_state).upper()
                    and exact_identity
                ):
                    matching_indices.append(index)

        current_snapshot_merged = False
        if len(matching_indices) == 1:
            matched_index = matching_indices[0]
            latest_history_time = max(
                (parsed for item in series if (parsed := parse_aware(item.get("timestamp"))) is not None),
                default=None,
            )
            matched_time = parse_aware(series[matched_index].get("timestamp"))
            if matched_time is not None and matched_time == latest_history_time:
                # Keep the original event ID / observation identity. Add the
                # current snapshot role to the same canonical observation.
                series[matched_index].update(
                    {
                        "observation_role": "RETAINED_TI_STATE_OBSERVATION_AND_CURRENT_CANONICAL_SNAPSHOT",
                        "is_current_snapshot": True,
                        "current_snapshot_merged": True,
                        "current_snapshot_observation_id": current_record["observation_id"],
                        "current_snapshot_generated_at": current_timestamp,
                        "current_snapshot_state_id": snapshot.state_id,
                        "current_snapshot_confidence": snapshot.confidence,
                        "current_snapshot_readiness": snapshot.readiness_state,
                        "current_snapshot_stability": snapshot.stability,
                        "current_snapshot_trend": snapshot.trend,
                    }
                )
                current_snapshot_merged = True

        if not current_snapshot_merged:
            series.append(current_record)

        dated_records = [item for item in series if item.get("time_axis_eligible") is True]
        unplaced_records = [item for item in series if item.get("time_axis_eligible") is not True]
        dated_records.sort(key=lambda item: parse_aware(item.get("timestamp")).timestamp())
        for sequence_index, item in enumerate(dated_records):
            item["sequence_index"] = sequence_index
        for item in unplaced_records:
            item["sequence_index"] = None
        series = [*dated_records, *unplaced_records]

        timestamps = [parse_aware(item.get("timestamp")) for item in dated_records]
        timestamp_values = [item for item in timestamps if item is not None]
        chronology_reasons: list[str] = []
        if len(dated_records) < 2:
            chronology_reasons.append("AT_LEAST_TWO_CANONICAL_OBSERVATIONS_REQUIRED")
        if unplaced_records:
            chronology_reasons.append("ONE_OR_MORE_OBSERVATIONS_LACK_CANONICAL_TIME_OR_STATE")
        if len({item.timestamp() for item in timestamp_values}) != len(timestamp_values):
            chronology_reasons.append("DUPLICATE_CANONICAL_TIMESTAMPS_PREVENT_UNAMBIGUOUS_ORDERING")

        methods = {str(item.get("methodology_version") or "").strip() for item in series}
        if any(not item for item in methods):
            chronology_reasons.append("METHODOLOGY_IDENTITY_NOT_SUPPLIED_FOR_EVERY_OBSERVATION")
        if len(methods) != 1:
            chronology_reasons.append("METHODOLOGY_VERSIONS_ARE_NOT_UNIFORM")

        claim_versions = {
            (str(item.get("claim_id") or "").strip(), str(item.get("version_number") or "").strip())
            for item in series
        }
        if any(not claim or not version for claim, version in claim_versions):
            chronology_reasons.append("CLAIM_VERSION_IDENTITY_NOT_SUPPLIED_FOR_EVERY_OBSERVATION")
        if len(claim_versions) != 1:
            chronology_reasons.append("OBSERVATIONS_SPAN_MULTIPLE_CLAIM_VERSIONS")

        current_point = next((item for item in series if item.get("is_current_snapshot") is True), None)
        latest_time = max(timestamp_values, default=None)
        current_time_in_series = parse_aware(current_point.get("timestamp")) if current_point else None
        if current_point is None:
            chronology_reasons.append("CURRENT_CANONICAL_SNAPSHOT_NOT_INCLUDED")
        elif current_time_in_series is None or current_time_in_series != latest_time:
            chronology_reasons.append("CURRENT_CANONICAL_SNAPSHOT_IS_NOT_THE_LATEST_CANONICAL_OBSERVATION")

        connection_established = not chronology_reasons
        method_value = next(iter(methods)) if len(methods) == 1 and next(iter(methods)) else None
        history_manifest = {
            "retained_history_event_count": retained_count,
            "retained_history_record_count": retained_count,
            "current_snapshot_count": 1 if current_state else 0,
            "current_snapshot_included": current_point is not None,
            "current_snapshot_merged_with_retained_observation": current_snapshot_merged,
            "current_snapshot_series_observation_id": current_point.get("observation_id") if current_point else None,
            "total_record_count": len(series),
            "historical_time_axis_eligible_count": sum(1 for item in dated_records if item.get("historical") is True),
            "current_snapshot_time_axis_eligible": bool(current_point and current_point.get("time_axis_eligible")),
            "total_time_axis_eligible_count": len(dated_records),
            "not_placed_on_time_axis_count": len(unplaced_records),
            "not_placed_records": tuple(
                {
                    "observation_id": item.get("observation_id"),
                    "event_id": item.get("event_id"),
                    "state_id": item.get("state_id"),
                    "timestamp_basis": item.get("timestamp_basis"),
                    "exclusion_reasons": tuple(item.get("time_axis_exclusion_reasons") or ()),
                    "claim_id": item.get("claim_id"),
                    "version_number": item.get("version_number"),
                    "methodology_version": item.get("methodology_version"),
                    "ledger_recorded_at": item.get("ledger_recorded_at"),
                }
                for item in unplaced_records
            ),
            "connection_eligibility": {
                "status": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
                "methodology_version": method_value,
                "basis": "UNIQUE_TIMEZONE_AWARE_CANONICAL_TI_STATE_OBSERVATIONS_WITH_CURRENT_SNAPSHOT_RECONCILIATION",
                "reasons": tuple(dict.fromkeys(chronology_reasons)),
            },
            "source": "TEMPORAL_TRUST_TI_STATE_OBSERVED_RECONCILED_WITH_CURRENT_TI_SNAPSHOT",
            "owner": "TRUST_INTELLIGENCE",
        }
        return {
            **cls._base(
                graph_id="TI_INSTITUTIONAL_TRUST_STATE_TIMELINE",
                graph_type="CATEGORICAL_EVENT_TIME_STEP_LINE",
                basis="CANONICAL_TI_STATE_AND_RETAINED_TEMPORAL_STATE_HISTORY",
                limitations=(
                    "Institutional state is categorical; lane position is not a numeric score or quality ranking.",
                    "The current snapshot is merged into a retained event only when timestamp, state, state ID, claim/version and methodology match exactly.",
                    "Records without a timezone-aware canonical TI timestamp remain inspectable but are not positioned on the time axis.",
                    "Connections require unique timestamps, one methodology version, one claim/version and the current snapshot at the latest observation time.",
                ),
            ),
            "x_field": "timestamp",
            "value_field": "state",
            "not_a_numeric_score": True,
            "state_lanes": ("DEVELOPING", "ESTABLISHED", "INSUFFICIENT", "LIMITED", "SUPPORTED"),
            "series": tuple(series),
            "history_manifest": history_manifest,
        }

    @classmethod
    def _pillar_matrix(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        rows = tuple(
            {
                "pillar": p.pillar,
                "lifecycle": p.lifecycle,
                "verification_state": p.verification_state,
                "verification_band": p.verification_band,
                "snapshot_state": p.snapshot_state,
                "dependency_health": p.dependency_health,
                "pillar_posture": p.pillar_posture,
                "analytics_materialized": p.analytics_materialized,
                "snapshot_id": p.snapshot_id,
                "certificate_id": p.certificate_id,
                "limitations": p.limitations,
            }
            for p in state.pillar_states
        )
        return {
            **cls._base(
                graph_id="TI_TRUST_PILLAR_MATRIX",
                graph_type="HEATMAP_MATRIX",
                basis="CURRENT_CANONICAL_TI_PILLAR_STATE",
                limitations=("Matrix cells expose canonical state dimensions only; no cell is a trust score.",),
            ),
            "columns": (
                "pillar",
                "lifecycle",
                "verification_state",
                "verification_band",
                "snapshot_state",
                "dependency_health",
                "pillar_posture",
            ),
            "row_count": len(rows),
            "rows": rows,
        }

    @classmethod
    def _composition_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        by_pillar = {p.pillar: p for p in state.pillar_states}
        nodes: list[dict[str, Any]] = [
            {
                "id": "TRUST_INTELLIGENCE",
                "kind": "SYNTHESIS",
                "label": "Trust Intelligence",
                "state": state.current_state,
                "confidence": state.confidence,
                "readiness": state.readiness.state,
                "details": {
                    "current_state": state.current_state,
                    "confidence": state.confidence,
                    "readiness": state.readiness.state,
                    "historical_state": state.historical_state,
                    "stability": state.stability,
                    "trend": state.trend,
                },
            }
        ]
        edges: list[dict[str, Any]] = []
        for layer, pillars in cls.LAYER_MAP.items():
            layer_id = f"LAYER:{layer}"
            nodes.append(
                {
                    "id": layer_id,
                    "kind": "TRUST_LAYER",
                    "label": cls._display_label(layer),
                    "layer": layer,
                    "required_pillars": pillars,
                    "details": {
                        "layer": cls._display_label(layer),
                        "required_pillars": tuple(cls._display_label(pillar) for pillar in pillars),
                    },
                }
            )
            for pillar_name in pillars:
                pillar = by_pillar.get(pillar_name)
                if pillar is None:
                    continue
                nodes.append(
                    {
                        "id": f"PILLAR:{pillar.pillar}",
                        "kind": "PILLAR",
                        "label": cls._display_label(pillar.pillar),
                        "pillar": pillar.pillar,
                        "posture": pillar.pillar_posture,
                        "snapshot_state": pillar.snapshot_state,
                        "verification_state": pillar.verification_state,
                        "verification_band": pillar.verification_band,
                        "details": {
                            "pillar": cls._display_label(pillar.pillar),
                            "posture": pillar.pillar_posture,
                            "lifecycle": pillar.lifecycle,
                            "snapshot_state": pillar.snapshot_state,
                            "dependency_health": pillar.dependency_health,
                            "verification_state": pillar.verification_state,
                            "verification_band": pillar.verification_band,
                            "analytics_materialized": pillar.analytics_materialized,
                            "snapshot_id": pillar.snapshot_id,
                            "certificate_id": pillar.certificate_id,
                        },
                    }
                )
                edges.append(
                    {
                        "source": f"PILLAR:{pillar.pillar}",
                        "relation": "MEMBER_OF",
                        "target": layer_id,
                        "state": pillar.pillar_posture,
                    }
                )
            edges.append(
                {
                    "source": layer_id,
                    "relation": "SYNTHESIS_LAYER",
                    "target": "TRUST_INTELLIGENCE",
                    "state": state.current_state,
                }
            )
        # De-duplicate pillar nodes caused by layer iteration.
        unique_nodes = {item["id"]: item for item in nodes}
        return {
            **cls._base(
                graph_id="TI_TRUST_COMPOSITION_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="FOUR_LAYER_STATE_COMPOSITION_OF_CANONICAL_LOWER_PILLARS",
                limitations=(
                    "No numeric pillar contribution is asserted because the canonical TI methodology does not define one.",
                    "Composition expresses layer membership and synthesis relationship rather than causal attribution.",
                ),
            ),
            "value_semantics": "STATE_ONLY_NO_NUMERIC_CONTRIBUTION",
            "numeric_contribution_available": False,
            "nodes": tuple(unique_nodes.values()),
            "edges": tuple(edges),
        }

    @classmethod
    def _layer_composition_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        by_pillar = {p.pillar: p for p in state.pillar_states}
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        for layer, pillars in cls.LAYER_MAP.items():
            members = [by_pillar[p] for p in pillars if p in by_pillar]
            posture_counts = Counter(p.pillar_posture for p in members)
            layer_id = f"LAYER:{layer}"
            nodes.append({
                "id": layer_id,
                "kind": "TRUST_LAYER",
                "label": cls._display_label(layer),
                "state": max(
                    posture_counts,
                    key=lambda token: (posture_counts[token], token),
                    default="UNOBSERVED",
                ),
                "required_pillars": tuple(cls._display_label(p) for p in pillars),
                "present_count": len(members),
                "required_count": len(pillars),
                "posture_distribution": dict(sorted(posture_counts.items())),
                "current_count": sum(p.snapshot_state == "CURRENT" for p in members),
                "limitations": tuple(limit for p in members for limit in p.limitations),
            })
            for pillar in members:
                edges.append({
                    "source": f"PILLAR:{pillar.pillar}",
                    "relation": "MEMBER_OF",
                    "target": layer_id,
                    "state": pillar.pillar_posture,
                })
        nodes.extend(
            {
                "id": f"PILLAR:{p.pillar}",
                "kind": "PILLAR",
                "label": cls._display_label(p.pillar),
                "posture": p.pillar_posture,
                "verification_state": p.verification_state,
                "snapshot_state": p.snapshot_state,
                "dependency_health": p.dependency_health,
                "analytics_materialized": p.analytics_materialized,
                "details": {
                    "pillar": cls._display_label(p.pillar),
                    "posture": p.pillar_posture,
                    "verification": p.verification_state,
                    "freshness": p.snapshot_state,
                    "dependency": p.dependency_health,
                    "analytics_materialized": p.analytics_materialized,
                    "lifecycle": p.lifecycle,
                },
            }
            for p in state.pillar_states
        )
        return {
            **cls._base(
                graph_id="TI_TRUST_LAYER_COMPOSITION",
                graph_type="COMPOSITION",
                basis="FOUR_LAYER_STATE_COMPOSITION_OF_CANONICAL_LOWER_PILLARS",
                limitations=(
                    "Layer membership is canonical composition; no numeric layer contribution is asserted.",
                ),
            ),
            "value_semantics": "STATE_AND_MEMBERSHIP_ONLY",
            "numeric_contribution_available": False,
            "nodes": tuple(nodes),
            "edges": tuple(edges),
        }

    @classmethod
    def _verification_composition_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        distribution = Counter(str(p.verification_state or "UNKNOWN") for p in state.pillar_states)
        records = tuple(
            {
                "pillar": p.pillar,
                "state": p.verification_state,
                "band": p.verification_band,
                "certificate_id": p.certificate_id,
                "verified_at": p.verified_at,
                "limitations": p.limitations,
            }
            for p in state.pillar_states
        )
        return {
            **cls._base(
                graph_id="TI_VERIFICATION_COMPOSITION",
                graph_type="CATEGORY_VALUE",
                basis="CANONICAL_TVS_VERIFICATION_STATE_PER_LOWER_PILLAR",
                limitations=(
                    "Verification state and band remain owned by TVS; TI does not recalculate thresholds.",
                ),
            ),
            "category_field": "verification_state",
            "value_field": "count",
            "distribution": tuple({"category": key, "count": value} for key, value in sorted(distribution.items())),
            "records": records,
        }

    @classmethod
    def _analytical_composition_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        owner_counts: Counter[str] = Counter()
        available = 0
        unavailable = 0
        records: list[dict[str, Any]] = []
        for pillar in state.pillar_states:
            profile = state.pillar_intelligence.get(pillar.pillar, {}) if isinstance(state.pillar_intelligence, Mapping) else {}
            analytics = profile.get("analytics", {}) if isinstance(profile, Mapping) else {}
            owners = tuple(str(owner) for owner in (analytics.get("owners") or ()) if str(owner).strip()) if isinstance(analytics, Mapping) else ()
            is_available = bool(analytics.get("available")) if isinstance(analytics, Mapping) else bool(pillar.analytics_materialized)
            if is_available:
                available += 1
            else:
                unavailable += 1
            for owner in owners:
                owner_counts[owner] += 1
            records.append({
                "pillar": pillar.pillar,
                "available": is_available,
                "owners": owners,
                "signal_count": int(analytics.get("signal_count") or 0) if isinstance(analytics, Mapping) else 0,
                "source": profile.get("source") if isinstance(profile, Mapping) else None,
                "limitations": tuple(analytics.get("limitations") or ()) if isinstance(analytics, Mapping) else (),
            })
        distribution = [
            {"category": "AVAILABLE", "count": available},
            {"category": "UNAVAILABLE", "count": unavailable},
        ]
        return {
            **cls._base(
                graph_id="TI_ANALYTICAL_COMPOSITION",
                graph_type="CATEGORY_VALUE",
                basis="CANONICAL_TPS_DAS_ANALYTICAL_PROFILE_AVAILABILITY",
                limitations=(
                    "Analytical ownership and values remain sourced from TPS/DAS; absence is not interpreted as negative truth.",
                ),
            ),
            "category_field": "availability",
            "value_field": "count",
            "distribution": tuple(distribution),
            "owner_distribution": tuple({"category": key, "count": value} for key, value in sorted(owner_counts.items())),
            "records": tuple(records),
        }

    @classmethod
    def _driver_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        determination = state.state_determination
        nodes: list[dict[str, Any]] = [
            {
                "id": "INSTITUTIONAL_STATE",
                "kind": "SYNTHESIS",
                "label": cls._display_label(state.current_state),
                "state": state.current_state,
                "details": {
                    "state": state.current_state,
                    "rule": determination.rule_name,
                    "rule_version": determination.rule_version,
                    "selection_basis": determination.selection_basis,
                    "interpretation": determination.interpretation,
                },
            }
        ]
        edges: list[dict[str, Any]] = []
        ordered_pillars: list[str] = []
        for group in (determination.blocking_pillars, determination.limiting_pillars, determination.stale_pillars):
            for pillar_name in group:
                if pillar_name not in ordered_pillars:
                    ordered_pillars.append(pillar_name)
        for pillar_name in ordered_pillars:
            pillar = next((item for item in state.pillar_states if item.pillar == pillar_name), None)
            if pillar is None:
                continue
            if pillar_name in determination.blocking_pillars:
                classification = "BLOCKING_CONSTRAINT"
                relation = "STATE_SELECTION_CONSTRAINT"
                interpretation = f"{cls._display_label(pillar_name)} is insufficient under the canonical state-selection rule."
            elif pillar_name in determination.limiting_pillars:
                classification = "LIMITING_CONSTRAINT"
                relation = "STATE_SELECTION_CONSTRAINT"
                interpretation = f"{cls._display_label(pillar_name)} is limited or conditional under the canonical state-selection rule."
            else:
                classification = "FRESHNESS_PRESSURE"
                relation = "FRESHNESS_CONSTRAINT"
                interpretation = f"{cls._display_label(pillar_name)} is not current and introduces freshness pressure."
            node_id = f"PILLAR:{pillar_name}"
            nodes.append({
                "id": node_id,
                "kind": "DRIVER_PILLAR",
                "label": cls._display_label(pillar_name),
                "pillar": pillar_name,
                "classification": classification,
                "posture": pillar.pillar_posture,
                "verification_state": pillar.verification_state,
                "snapshot_state": pillar.snapshot_state,
                "verification_state": pillar.verification_state,
                "verification_band": pillar.verification_band,
                "details": {
                    "classification": classification,
                    "interpretation": interpretation,
                    "basis": determination.selection_basis,
                },
            })
            edges.append({
                "source": node_id,
                "relation": relation,
                "target": "INSTITUTIONAL_STATE",
                "classification": classification,
                "basis": determination.rule_name,
            })
        return {
            **cls._base(
                graph_id="TI_INSTITUTIONAL_DRIVER_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis=determination.rule_name,
                limitations=(
                    "Only canonical state-selection constraints and freshness pressure are represented as driver relationships.",
                    "Developing posture is shown as composition context, not inferred causality.",
                ),
            ),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
            "relationship_semantics": "STATE_SELECTION_AND_FRESHNESS_CONTEXT",
        }

    @classmethod
    def _state_determination_trace_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        determination = state.state_determination
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        stages = (
            ("PILLAR_OBSERVATIONS", "Pillar observations", len(state.pillar_states)),
            ("PILLAR_POSTURES", "Pillar postures", len(state.pillar_states)),
            ("COMPOSITION_CLASSIFICATION", "Composition classification", len(state.pillar_states)),
            ("BINDING_CONSTRAINTS", "Binding constraints", len(determination.blocking_pillars) + len(determination.limiting_pillars)),
            ("SUPPORTING_CONDITIONS", "Supporting conditions", len(determination.supported_pillars) + len(determination.established_pillars)),
            ("COUNTERVAILING_CONDITIONS", "Countervailing conditions", 0),
            ("UNRESOLVED_CONDITIONS", "Unresolved conditions", len(determination.stale_pillars) + len(determination.blocking_pillars)),
            ("STATE_DETERMINATION", cls._display_label(state.current_state), 1),
        )
        previous: str | None = None
        for index, (stage, label, count) in enumerate(stages):
            node_id = f"TRACE:{stage}"
            nodes.append(
                {
                    "id": node_id,
                    "kind": "TRACE_STAGE",
                    "stage": stage,
                    "label": label,
                    "order": index,
                    "count": count,
                    "details": {
                        "stage": stage,
                        "count": count,
                        "selection_rule": determination.rule_name,
                        "rule_version": determination.rule_version,
                    },
                }
            )
            if previous:
                edges.append(
                    {
                        "source": previous,
                        "relation": "FEEDS",
                        "target": node_id,
                        "basis": "CANONICAL_TI_STATE_DETERMINATION_TRACE",
                    }
                )
            previous = node_id
        nodes.append(
            {
                "id": "STATE_SELECTION_RULE",
                "kind": "METHODOLOGY",
                "label": determination.rule_name,
                "rule_code": determination.rule_code,
                "rule_version": determination.rule_version,
                "details": {
                    "basis": tuple(determination.selection_basis),
                    "interpretation": determination.interpretation,
                },
            }
        )
        edges.append(
            {
                "source": "TRACE:STATE_DETERMINATION",
                "relation": "GOVERNED_BY",
                "target": "STATE_SELECTION_RULE",
                "basis": determination.rule_name,
            }
        )
        return {
            **cls._base(
                graph_id="TI_STATE_DETERMINATION_TRACE_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="CANONICAL_TI_STATE_SELECTION_AND_COMPOSITION_TRACE",
                limitations=(
                    "The trace represents deterministic institutional-state methodology; it does not infer unsupported causal relationships.",
                    "History and persistence are not inferred from absent retained observations.",
                ),
            ),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
            "current_state": state.current_state,
            "selection_rule": determination.rule_name,
            "selection_rule_code": determination.rule_code,
            "rule_version": determination.rule_version,
            "selection_basis": tuple(determination.selection_basis),
        }

    @classmethod
    def _driver_interaction_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        determination = state.state_determination
        nodes: list[dict[str, Any]] = [
            {
                "id": "STATE:CURRENT",
                "kind": "INSTITUTIONAL_STATE",
                "label": cls._display_label(state.current_state),
                "state": state.current_state,
                "details": {
                    "state": state.current_state,
                    "selection_rule": determination.rule_name,
                    "rule_version": determination.rule_version,
                },
            }
        ]
        edges: list[dict[str, Any]] = []
        classes_seen: set[str] = set()
        pillar_map = {p.pillar: p for p in state.pillar_states}
        for pillar_name in [p.pillar for p in state.pillar_states]:
            pillar = pillar_map[pillar_name]
            driver_class, direction, interpretation, condition_type = classify_driver_class(
                selected_state=state.current_state,
                pillar_posture=pillar.pillar_posture,
            )
            class_node = f"DRIVER_CLASS:{driver_class}"
            if driver_class not in classes_seen:
                classes_seen.add(driver_class)
                nodes.append(
                    {
                        "id": class_node,
                        "kind": "DRIVER_CLASS",
                        "label": cls._display_label(driver_class),
                        "driver_class": driver_class,
                        "details": {
                            "driver_class": driver_class,
                            "direction": direction,
                            "interpretation": interpretation,
                        },
                    }
                )
            pillar_node = f"PILLAR:{pillar_name}"
            nodes.append(
                {
                    "id": pillar_node,
                    "kind": "DRIVER_PILLAR",
                    "label": cls._display_label(pillar_name),
                    "pillar": pillar_name,
                    "layer": layer_for_pillar(pillar_name),
                    "posture": pillar.pillar_posture,
                    "driver_class": driver_class,
                    "condition_type": condition_type,
                    "freshness": pillar.snapshot_state,
                    "details": {
                        "pillar": cls._display_label(pillar_name),
                        "layer": cls._display_label(layer_for_pillar(pillar_name)),
                        "posture": pillar.pillar_posture,
                        "driver_class": driver_class,
                        "condition_type": condition_type,
                        "verification_state": pillar.verification_state,
                        "verification_band": pillar.verification_band,
                        "snapshot_state": pillar.snapshot_state,
                        "dependency_health": pillar.dependency_health,
                    },
                }
            )
            edges.append(
                {
                    "source": pillar_node,
                    "relation": "CLASSIFIED_AS",
                    "target": class_node,
                    "classification": driver_class,
                    "basis": "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION",
                }
            )
            if driver_class == "BINDING":
                edges.append(
                    {
                        "source": class_node,
                        "relation": "CAN_CONSTRAIN",
                        "target": "STATE:CURRENT",
                        "basis": determination.rule_name,
                    }
                )
            elif driver_class == "SUPPORTING":
                edges.append(
                    {
                        "source": class_node,
                        "relation": "SUPPORTS_CONTEXT_FOR",
                        "target": "STATE:CURRENT",
                        "basis": "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION",
                    }
                )
            elif driver_class == "COUNTERVAILING":
                edges.append(
                    {
                        "source": class_node,
                        "relation": "COUNTERVAILS",
                        "target": "STATE:CURRENT",
                        "basis": "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION",
                    }
                )
            elif driver_class == "INSUFFICIENT":
                edges.append(
                    {
                        "source": class_node,
                        "relation": "LEAVES_UNRESOLVED",
                        "target": "STATE:CURRENT",
                        "basis": "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION",
                    }
                )
        return {
            **cls._base(
                graph_id="TI_DRIVER_INTERACTION_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="DETERMINISTIC_TI03_DRIVER_CLASSIFICATION_AND_CANONICAL_STATE_RULE",
                limitations=(
                    "Edges express governed classification and state-selection semantics; they do not imply unsupported causal economics or performance attribution.",
                    "Developing conditions remain composition context unless a canonical rule promotes them to a driver relationship.",
                ),
            ),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
            "relationship_semantics": "CLASSIFICATION_CONSTRAINT_SUPPORT_COUNTERVAILING_CONTEXT",
        }

    @classmethod
    def _layer_driver_heatmap_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for layer, members in cls.LAYER_MAP.items():
            cells = {driver_class: 0 for driver_class in DRIVER_CLASSES}
            for pillar in state.pillar_states:
                if pillar.pillar not in members:
                    continue
                driver_class, _, _, _ = classify_driver_class(
                    selected_state=state.current_state,
                    pillar_posture=pillar.pillar_posture,
                )
                cells[driver_class] = cells.get(driver_class, 0) + 1
            rows.append(
                {
                    "layer": layer,
                    "label": cls._display_label(layer),
                    "counts": cells,
                }
            )
        return {
            **cls._base(
                graph_id="TI_LAYER_DRIVER_HEATMAP",
                graph_type="COMPOSITION",
                basis="DETERMINISTIC_TI03_LAYER_AND_DRIVER_CLASSIFICATION",
                limitations=(
                    "Cells are categorical composition counts, not weights, scores, or contribution percentages.",
                ),
            ),
            "rows": tuple(rows),
            "columns": DRIVER_CLASSES,
            "value_semantics": "CATEGORY_COUNT_ONLY",
            "numeric_contribution_available": False,
        }

    @classmethod
    def _stability_timeline(
        cls,
        *,
        state: CanonicalTrustIntelligenceState,
        snapshot: TICanonicalSnapshot,
        institutional_timeline: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        """Build the TI-05 institutional state, stability and categorical trend graph.

        The monitor contains TI state observations only. It does not add separate
        Temporal Trust event or Market Environment tracks. Those systems remain
        authoritative sources/owners elsewhere in TTL, not chart dimensions here.
        """
        series = tuple(item for item in (institutional_timeline.get("series") or ()) if isinstance(item, Mapping))
        history_manifest = dict(institutional_timeline.get("history_manifest") or {})
        connection = dict(history_manifest.get("connection_eligibility") or {})
        connection_established = str(connection.get("status") or "NOT_ESTABLISHED").upper() == "ESTABLISHED"

        def parse_aware(value: Any) -> datetime | None:
            if value is None or value == "":
                return None
            try:
                parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return None
            return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None

        ordered = sorted(
            (item for item in series if item.get("time_axis_eligible") is True and parse_aware(item.get("timestamp")) is not None),
            key=lambda item: parse_aware(item.get("timestamp")).timestamp(),
        )
        stability_intervals: list[dict[str, Any]] = []
        transition_register: list[dict[str, Any]] = []
        if connection_established:
            for index, (previous, following) in enumerate(zip(ordered, ordered[1:]), start=1):
                changed = str(previous.get("state") or "").upper() != str(following.get("state") or "").upper()
                interval = {
                    "interval_id": f"TI05-INTERVAL-{index}",
                    "from_observation_id": previous.get("observation_id"),
                    "to_observation_id": following.get("observation_id"),
                    "from_event_id": previous.get("event_id"),
                    "to_event_id": following.get("event_id"),
                    "from_state_id": previous.get("state_id"),
                    "to_state_id": following.get("state_id"),
                    "from_timestamp": previous.get("timestamp"),
                    "to_timestamp": following.get("timestamp"),
                    "from_state": previous.get("state"),
                    "to_state": following.get("state"),
                    "status": "STATE_CHANGED" if changed else "STABLE",
                    "comparison_basis": "ADJACENT_CHRONOLOGICALLY_ORDERED_CANONICAL_TI_STATE_OBSERVATIONS",
                }
                stability_intervals.append(interval)
                if changed:
                    transition_register.append(
                        {**interval, "direction": "NOT_INFERRED", "improvement_or_deterioration": "NOT_ESTABLISHED"}
                    )

        if not connection_established:
            if len(ordered) < 2:
                stability_status = "INSUFFICIENT_HISTORY"
                trend_status = "INSUFFICIENT_HISTORY"
                determination_reason = "At least two eligible canonical TI state observations are required."
            else:
                stability_status = "NOT_ESTABLISHED"
                trend_status = "NOT_ESTABLISHED"
                determination_reason = "; ".join(str(item) for item in (connection.get("reasons") or ())) or "Chronology or comparability is not established."
        elif not stability_intervals:
            stability_status = "INSUFFICIENT_HISTORY"
            trend_status = "INSUFFICIENT_HISTORY"
            determination_reason = "At least two eligible canonical TI state observations are required."
        elif transition_register:
            stability_status = "STATE_CHANGED"
            trend_status = "STATE_CHANGED"
            determination_reason = "One or more categorical state changes were observed; improving or deteriorating direction is not inferred."
        else:
            stability_status = "STABLE"
            trend_status = "STABLE"
            determination_reason = "All eligible adjacent canonical TI observations retain the same categorical institutional state."

        stable_count = sum(1 for item in stability_intervals if item.get("status") == "STABLE")
        changed_count = sum(1 for item in stability_intervals if item.get("status") == "STATE_CHANGED")
        interval_count = len(stability_intervals) if connection_established else None
        persistence_percent = round(stable_count / len(stability_intervals) * 100, 2) if connection_established and stability_intervals else None
        current_point = next((item for item in series if item.get("is_current_snapshot") is True), None)
        current_state = state.current_state
        prior_state = ordered[-2].get("state") if len(ordered) >= 2 else None
        current_observed_at = current_point.get("timestamp") if current_point else (ordered[-1].get("timestamp") if ordered else None)
        current_methodology = current_point.get("methodology_version") if current_point else (ordered[-1].get("methodology_version") if ordered else None)
        streak = None
        if connection_established and ordered:
            streak = 0
            for item in reversed(ordered):
                if str(item.get("state") or "").upper() == str(current_state or "").upper():
                    streak += 1
                else:
                    break

        history_manifest.update(
            {
                "retained_history_record_count": int(history_manifest.get("retained_history_event_count") or 0),
                "current_state_observation_included": current_point is not None,
                "current_snapshot_included_in_sequence": current_point is not None,
                "current_snapshot_merged_with_retained_observation": bool(history_manifest.get("current_snapshot_merged_with_retained_observation")),
                "comparison_observation_count": len(ordered) if connection_established else None,
                "adjacent_state_comparison_count": interval_count,
                "stable_interval_count": stable_count if connection_established else None,
                "changed_interval_count": changed_count if connection_established else None,
                "state_connection_status": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
                "state_connection_reasons": tuple(connection.get("reasons") or ()),
            }
        )

        state_transition = {
            "state": (
                "NO_STATE_CHANGE_OBSERVED" if connection_established and changed_count == 0 and stability_intervals
                else "STATE_CHANGED" if connection_established and changed_count > 0
                else "NOT_ESTABLISHED"
            ),
            "changed": bool(changed_count) if connection_established else None,
            "previous_state": prior_state,
            "current_state": current_state,
            "previous_observed_at": ordered[-2].get("timestamp") if len(ordered) >= 2 else None,
            "current_observed_at": current_observed_at,
            "comparison_status": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
            "basis": "ADJACENT_CANONICAL_TI_STATE_OBSERVATION_COMPARISONS",
            "reason": determination_reason,
            "transition_count": changed_count if connection_established else None,
            "limitations": (),
        }
        stability_summary = {
            "state": stability_status,
            "prior_state": prior_state,
            "current_state": current_state,
            "methodology_version": current_methodology,
            "history_depth": int(history_manifest.get("retained_history_event_count") or 0),
            "retained_history_record_count": int(history_manifest.get("retained_history_event_count") or 0),
            "observed_state_count": int(history_manifest.get("retained_history_event_count") or 0),
            "retained_state_observation_count": int(history_manifest.get("retained_history_event_count") or 0),
            "current_snapshot_included_in_sequence": current_point is not None,
            "current_snapshot_merged_with_retained_observation": bool(history_manifest.get("current_snapshot_merged_with_retained_observation")),
            "comparison_observation_count": len(ordered) if connection_established else None,
            "current_state_streak_includes_current_snapshot": current_point is not None if connection_established else None,
            "current_state_streak_basis": "CONSECUTIVE_CANONICAL_STATE_OBSERVATIONS_INCLUDING_CURRENT_SNAPSHOT" if connection_established else "NOT_ESTABLISHED",
            "distinct_state_count": len({str(item.get("state") or "").upper() for item in ordered if item.get("state")}) if connection_established else None,
            "distinct_states": tuple(dict.fromkeys(str(item.get("state") or "").upper() for item in ordered if item.get("state"))) if connection_established else (),
            "state_transition_count": changed_count if connection_established else None,
            "adjacent_state_comparison_count": interval_count,
            "stable_interval_count": stable_count if connection_established else None,
            "changed_interval_count": changed_count if connection_established else None,
            "adjacent_state_persistence_percent": persistence_percent,
            "current_state_streak": streak,
            "first_observed_at": ordered[0].get("timestamp") if ordered and connection_established else None,
            "last_observed_at": ordered[-1].get("timestamp") if ordered and connection_established else None,
            "comparison_status": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
            "temporal_coverage": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
            "basis": "UNIQUE_TIMEZONE_AWARE_CANONICAL_TI_STATE_OBSERVATIONS_WITH_CURRENT_SNAPSHOT_RECONCILIATION",
            "limitations": () if connection_established else tuple(connection.get("reasons") or (determination_reason,)),
        }
        trend_summary = {
            "trend": trend_status,
            "change_direction": "NOT_ESTABLISHED" if trend_status == "STATE_CHANGED" else trend_status,
            "prior_state": prior_state,
            "current_state": current_state,
            "prior_observed_at": ordered[-2].get("timestamp") if len(ordered) >= 2 else None,
            "current_observed_at": current_observed_at,
            "methodology_version": current_methodology,
            "history_depth": int(history_manifest.get("retained_history_event_count") or 0),
            "comparison_status": "ESTABLISHED" if connection_established else "NOT_ESTABLISHED",
            "interpretation": (
                "No categorical institutional-state change was observed across eligible, chronologically ordered observations."
                if trend_status == "STABLE"
                else "Categorical state changes were observed; improving or deteriorating direction is not established."
                if trend_status == "STATE_CHANGED"
                else "At least two eligible, comparable canonical observations are required to establish categorical trend."
                if trend_status == "INSUFFICIENT_HISTORY"
                else "Categorical trend is not established because observation chronology or comparability is incomplete."
            ),
            "basis": "CANONICAL_CATEGORICAL_TI_STATE_HISTORY",
            "limitations": () if trend_status == "STABLE" else (determination_reason,),
        }

        return {
            **cls._base(
                graph_id="TI_INSTITUTIONAL_STABILITY_TREND",
                graph_type="INSTITUTIONAL_CATEGORICAL_STEP_LINE_WITH_STABILITY_INTERVALS",
                basis="CANONICAL_TI_STATE_OBSERVATIONS_WITH_RECONCILED_CURRENT_SNAPSHOT",
                limitations=(
                    "Institutional state is categorical; lane position is not a numeric score or quality ranking.",
                    "The current snapshot is merged with a retained event only when canonical timestamp, state, state ID, claim/version and methodology match exactly.",
                    "Stability intervals compare adjacent eligible canonical observations; repeated state identity does not delete distinct event records.",
                    "A categorical state change is not an improvement or deterioration determination.",
                ),
            ),
            "x_field": "timestamp",
            "value_field": "state",
            "not_a_numeric_score": True,
            "state_lanes": ("DEVELOPING", "ESTABLISHED", "INSUFFICIENT", "LIMITED", "SUPPORTED"),
            "series": series,
            "history_manifest": history_manifest,
            "connection_eligibility": connection,
            "stability_intervals": tuple(stability_intervals),
            "transition_register": tuple(transition_register),
            "stability_determination": {
                "status": stability_status,
                "stable_interval_count": stable_count if connection_established else None,
                "changed_interval_count": changed_count if connection_established else None,
                "interval_count": interval_count,
                "adjacent_state_persistence_percent": persistence_percent,
                "basis": "ADJACENT_CANONICAL_TI_STATE_OBSERVATION_COMPARISONS",
                "reason": determination_reason,
            },
            "trend_determination": {
                "status": trend_status,
                "categorical_only": True,
                "basis": "CANONICAL_CATEGORICAL_TI_STATE_HISTORY",
                "reason": determination_reason,
            },
            "stability_summary": stability_summary,
            "trend_summary": trend_summary,
            "state_transition": state_transition,
            "current_stability": stability_status,
            "current_trend": trend_status,
        }

    @classmethod
    def project_ti05_stability_timeline_from_history(
        cls,
        *,
        canonical_state: Mapping[str, Any],
        historical_states: Sequence[Mapping[str, Any]],
        claim_id: int | None = None,
        version_number: int | None = None,
    ) -> dict[str, Any]:
        """Build the TI-05 graph from the current canonical snapshot and live ledger history.

        This is a read-only projection; it does not write observations or rematerialize
        a claim. The API can therefore expose already-retained history immediately.
        """
        source = _record(canonical_state)
        readiness = source.get("readiness")
        readiness_state = readiness.get("state") if isinstance(readiness, Mapping) else readiness
        snapshot = SimpleNamespace(
            generated_at=source.get("generated_at"),
            state_id=source.get("state_id"),
            claim_id=source.get("claim_id") or claim_id,
            version_number=source.get("version_number") or version_number,
            current_state=source.get("current_state"),
            confidence=source.get("confidence"),
            readiness_state=readiness_state,
            stability=source.get("stability"),
            trend=source.get("trend"),
            methodology_version=source.get("methodology_version"),
        )
        state = SimpleNamespace(
            current_state=source.get("current_state"),
            stability=source.get("stability"),
            trend=source.get("trend"),
        )
        institutional_timeline = cls._institutional_trust_state_timeline(
            state=state,
            snapshot=snapshot,
            history=historical_states,
        )
        return cls._stability_timeline(
            state=state,
            snapshot=snapshot,
            institutional_timeline=institutional_timeline,
            events=(),
        )

    @classmethod
    def _verification_coverage_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        """Expose coverage counts without converting unknown populations to zero."""
        groups = (
            "CURRENT",
            "STALE",
            "MISSING",
            "UNAVAILABLE",
            "PROJECTION_ERROR",
            "UNRESOLVED",
            "NOT_ESTABLISHED",
        )
        pillars = tuple(state.pillar_states)
        required_raw = state.coverage.get("required")
        required = int(required_raw) if isinstance(required_raw, (int, float)) and not isinstance(required_raw, bool) and required_raw >= 0 else None
        current_raw = state.coverage.get("current")
        canonical_current = int(current_raw) if isinstance(current_raw, (int, float)) and not isinstance(current_raw, bool) and current_raw >= 0 else None
        population_evaluated = bool(pillars)
        expected_pillars = set(TRUST_INTELLIGENCE_PILLARS)
        observed_pillar_names = [str(pillar.pillar or "").strip().upper() for pillar in pillars]
        unique_represented = set(name for name in observed_pillar_names if name in expected_pillars)
        duplicate_pillars = tuple(sorted(name for name in unique_represented if observed_pillar_names.count(name) > 1))
        unknown_pillars = tuple(sorted(set(observed_pillar_names) - expected_pillars))
        normalized_states = tuple(
            str(pillar.snapshot_state or "NOT_ESTABLISHED").upper()
            if str(pillar.snapshot_state or "NOT_ESTABLISHED").upper() in groups
            else "NOT_ESTABLISHED"
            for pillar in pillars
        )
        distribution: dict[str, int | None] = {
            group: sum(1 for snapshot_state in normalized_states if snapshot_state == group)
            if population_evaluated else None
            for group in groups
        }
        observed_current = distribution["CURRENT"] if population_evaluated else None
        current = canonical_current
        current_count_consistency = (
            "CONSISTENT" if canonical_current == observed_current else "MISMATCH"
        ) if canonical_current is not None and observed_current is not None else "NOT_ESTABLISHED"
        observed_selected = sum(1 for pillar in pillars if pillar.claim_id is not None) if population_evaluated else None
        selected_raw = state.coverage.get("selected")
        selected = int(selected_raw) if isinstance(selected_raw, (int, float)) and not isinstance(selected_raw, bool) and selected_raw >= 0 else None
        selected_count_consistency = (
            "CONSISTENT" if selected == observed_selected else "MISMATCH"
        ) if selected is not None and observed_selected is not None else "NOT_ESTABLISHED"
        represented = len(unique_represented) if population_evaluated else None
        unrepresented_pillars = tuple(sorted(expected_pillars - unique_represented)) if population_evaluated else ()
        unrepresented = len(unrepresented_pillars) if population_evaluated else None
        distribution["UNREPRESENTED"] = unrepresented
        row_exceptions = sum(
            1 for pillar in pillars
            if str(pillar.snapshot_state or "NOT_ESTABLISHED").upper() != "CURRENT" or pillar.claim_id is None
        )
        coverage_exception_count = (
            row_exceptions
            + int(unrepresented or 0)
            + len(duplicate_pillars)
            + len(unknown_pillars)
            if required is not None and population_evaluated else None
        )
        attention = coverage_exception_count
        count_inputs_established = required is not None and selected is not None and canonical_current is not None and population_evaluated
        evaluation_status = "ESTABLISHED" if count_inputs_established else "NOT_ESTABLISHED"
        if evaluation_status == "ESTABLISHED" and selected == required and represented == required and current == required and coverage_exception_count == 0 and current_count_consistency == "CONSISTENT" and selected_count_consistency == "CONSISTENT":
            coverage_state = "COMPLETE"
        elif evaluation_status == "ESTABLISHED":
            coverage_state = "ATTENTION_REQUIRED"
        else:
            coverage_state = "NOT_ESTABLISHED"
        series = tuple(
            {
                "status": group,
                "label": cls._display_label(group),
                "count": distribution[group],
                "authoritative": True,
            }
            for group in (*groups, "UNREPRESENTED")
        )
        return {
            **cls._base(
                graph_id="TI_VERIFICATION_COVERAGE_GRAPH",
                graph_type="COVERAGE_DISTRIBUTION",
                basis="CANONICAL_TI_PILLAR_SNAPSHOT_AND_COVERAGE_PROFILE",
                limitations=(
                    "Coverage categories describe dependency representation and currency; they do not establish substantive evidence sufficiency or verification quality.",
                    "A missing count is displayed as not established, not converted to zero.",
                    "Historical coverage is not inferred when retained observations are unavailable.",
                ),
            ),
            "evaluation_status": evaluation_status,
            "x_field": "status",
            "value_field": "count",
            "required": required,
            "selected": selected,
            "observed_selected": observed_selected,
            "selected_count_consistency": selected_count_consistency,
            "represented": represented,
            "unrepresented_pillars": unrepresented_pillars,
            "duplicate_pillars": duplicate_pillars,
            "unknown_pillars": unknown_pillars,
            "complete_definition": "COMPLETE requires required, selected, represented and current counts to reconcile; the represented identity set must match the required pillar set exactly; selected and current counts must agree with their row-level populations; and there must be no stale, missing, unavailable, unresolved, projection-error, unselected, duplicate or unknown dependency rows.",
            "current": current,
            "observed_current": observed_current,
            "current_count_consistency": current_count_consistency,
            "unrepresented": unrepresented,
            "attention_count": attention,
            "coverage_exception_count": coverage_exception_count,
            "coverage_state": coverage_state,
            "distribution": distribution,
            "series": series,
            "pillar_rows": tuple(
                {
                    "pillar": pillar.pillar,
                    "requirement_id": (pillar.provenance or {}).get("requirement_id") if isinstance(pillar.provenance, Mapping) else None,
                    "requirement_label": (pillar.provenance or {}).get("requirement_label") if isinstance(pillar.provenance, Mapping) else None,
                    "coverage_state": "COMPLETE" if str(pillar.snapshot_state or "").upper() == "CURRENT" else str(pillar.snapshot_state or "NOT_ESTABLISHED").upper(),
                    "snapshot_state": str(pillar.snapshot_state or "NOT_ESTABLISHED").upper(),
                    "snapshot_currency_state": str(pillar.snapshot_state or "NOT_ESTABLISHED").upper(),
                    "freshness_state": "NOT_ESTABLISHED",
                    "freshness_policy_status": str((_record(pillar.intelligence.get("freshness")).get("policy_status") if isinstance(pillar.intelligence, Mapping) else None) or "NOT_ESTABLISHED").upper(),
                    "freshness_policy_owner": (_record(pillar.intelligence.get("freshness")).get("policy_owner") if isinstance(pillar.intelligence, Mapping) else None) or "CLAIM_OPERATIONS / UCS",
                    "freshness_policy_source": (_record(pillar.intelligence.get("freshness")).get("policy_source") if isinstance(pillar.intelligence, Mapping) else None) or "NOT_SUPPLIED",
                    "freshness_policy_evaluation_status": "NOT_PERFORMED",
                    "freshness_policy_evaluation_authority": "CLAIM_OPERATIONS / UCS",
                    "selected": pillar.claim_id is not None,
                    "selection_state": "SELECTED" if pillar.claim_id is not None else "NOT_SELECTED",
                    "claim_id": pillar.claim_id,
                    "version_number": pillar.version_number,
                    "evidence_posture": _record(pillar.intelligence.get("evidence")) if isinstance(pillar.intelligence, Mapping) else {},
                    "coverage_exception": str(pillar.snapshot_state or "").upper() != "CURRENT" or pillar.claim_id is None,
                    "constraint": (
                        f"Required pillar projection is {str(pillar.snapshot_state).lower().replace('_', ' ')}."
                        if str(pillar.snapshot_state or "").upper() != "CURRENT" else None
                    ),
                    "source_system": (pillar.provenance or {}).get("source_system", pillar.source) if isinstance(pillar.provenance, Mapping) else pillar.source,
                    "source_reference": (pillar.provenance or {}).get("source_reference", pillar.snapshot_id) if isinstance(pillar.provenance, Mapping) else pillar.snapshot_id,
                    "snapshot_id": pillar.snapshot_id,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                    "source_observed_at": (pillar.provenance or {}).get("source_observed_at") or (pillar.provenance or {}).get("source_observation_at") if isinstance(pillar.provenance, Mapping) else None,
                    "source_observation_timestamp_basis": ((pillar.provenance or {}).get("source_observation_timestamp_basis") if isinstance(pillar.provenance, Mapping) else None) or "NOT_SUPPLIED",
                    "verification_verified_at": pillar.verified_at,
                    "verification_timestamp_basis": "TVS_VERIFIED_AT" if pillar.verified_at is not None else "NOT_SUPPLIED",
                    "snapshot_timestamp_basis": "CANONICAL_UCS_SNAPSHOT_GENERATED_AT" if pillar.snapshot_generated_at is not None else "NOT_SUPPLIED",
                    "last_successful_refresh": (pillar.provenance or {}).get("last_successful_refresh") if isinstance(pillar.provenance, Mapping) else None,
                    "freshness_policy": _record(_record(pillar.intelligence.get("freshness")).get("policy")) if isinstance(pillar.intelligence, Mapping) else {},
                }
                for pillar in pillars
            ),
        }

    @classmethod
    def _pillar_coverage_heatmap_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        """Project the governed lower-pillar dependency matrix with explicit source freshness policy.

        Snapshot currency is retained as the canonical UCS state. Source freshness
        policy presence and evaluation are separate fields; TI does not evaluate
        source freshness or infer it from snapshot/verification timestamps.
        """
        pillars = tuple(state.pillar_states)
        required_raw = state.coverage.get("required")
        required = int(required_raw) if isinstance(required_raw, (int, float)) and not isinstance(required_raw, bool) and required_raw >= 0 else None
        selected_raw = state.coverage.get("selected")
        selected = int(selected_raw) if isinstance(selected_raw, (int, float)) and not isinstance(selected_raw, bool) and selected_raw >= 0 else None
        current_raw = state.coverage.get("current")
        canonical_current = int(current_raw) if isinstance(current_raw, (int, float)) and not isinstance(current_raw, bool) and current_raw >= 0 else None
        population_evaluated = bool(pillars)
        expected_pillars = set(TRUST_INTELLIGENCE_PILLARS)
        observed_names = [str(pillar.pillar or "").strip().upper() for pillar in pillars]
        represented_pillars = set(name for name in observed_names if name in expected_pillars)
        represented = len(represented_pillars) if population_evaluated else None
        duplicate_pillars = tuple(sorted(name for name in represented_pillars if observed_names.count(name) > 1))
        unknown_pillars = tuple(sorted(set(observed_names) - expected_pillars))
        unrepresented_pillars = tuple(sorted(expected_pillars - represented_pillars)) if population_evaluated else ()
        unrepresented = len(unrepresented_pillars) if population_evaluated else None

        observed_current = len({
            str(pillar.pillar or "").strip().upper()
            for pillar in pillars
            if str(pillar.pillar or "").strip().upper() in expected_pillars
            and str(pillar.snapshot_state or "NOT_ESTABLISHED").strip().upper() == "CURRENT"
        }) if population_evaluated else None
        observed_selected = len({
            str(pillar.pillar or "").strip().upper()
            for pillar in pillars
            if str(pillar.pillar or "").strip().upper() in expected_pillars
            and pillar.claim_id is not None
        }) if population_evaluated else None
        current_count_consistency = (
            "CONSISTENT" if canonical_current == observed_current else "MISMATCH"
        ) if canonical_current is not None and observed_current is not None else "NOT_ESTABLISHED"
        selected_count_consistency = (
            "CONSISTENT" if selected == observed_selected else "MISMATCH"
        ) if selected is not None and observed_selected is not None else "NOT_ESTABLISHED"

        rows: list[dict[str, Any]] = []
        for pillar in pillars:
            provenance = dict(pillar.provenance or {})
            intelligence = _record(pillar.intelligence)
            freshness = _record(intelligence.get("freshness"))
            freshness_policy = _record(freshness.get("policy"))
            snapshot_state = str(pillar.snapshot_state or "NOT_ESTABLISHED").strip().upper()
            pillar_name = str(pillar.pillar or "").strip().upper()
            selected_row = pillar.claim_id is not None
            duplicate_identity = pillar_name in duplicate_pillars
            unknown_identity = pillar_name in unknown_pillars
            unselected_or_stale = snapshot_state != "CURRENT" or not selected_row
            policy_status = str(freshness.get("policy_status") or ("ESTABLISHED" if freshness_policy else "NOT_ESTABLISHED")).upper()
            rows.append(
                {
                    "pillar": pillar.pillar,
                    "requirement_id": provenance.get("requirement_id") or provenance.get("dependency_key"),
                    "requirement_label": provenance.get("requirement_label") or f"{pillar.pillar} dependency projection",
                    "coverage_state": "COMPLETE" if snapshot_state == "CURRENT" and selected_row else snapshot_state if snapshot_state != "CURRENT" else "NOT_SELECTED",
                    "snapshot_state": snapshot_state,
                    "snapshot_currency_state": snapshot_state,
                    "freshness_state": "NOT_ESTABLISHED",
                    "freshness_policy_status": policy_status,
                    "freshness_policy_owner": freshness.get("policy_owner") or "CLAIM_OPERATIONS / UCS",
                    "freshness_policy_source": freshness.get("policy_source") or ("VERSIONED_CLAIM_INTELLIGENCE_PROFILE" if policy_status == "ESTABLISHED" else "NOT_SUPPLIED"),
                    "freshness_policy_evaluation_status": "NOT_PERFORMED",
                    "freshness_policy_evaluation_authority": freshness.get("evaluation_authority") or "CLAIM_OPERATIONS / UCS",
                    "freshness_policy": dict(freshness_policy) if freshness_policy else None,
                    "selected": selected_row,
                    "selection_state": "SELECTED" if selected_row else "NOT_SELECTED",
                    "evidence_posture": _record(intelligence.get("evidence")),
                    "coverage_exception": bool(unselected_or_stale or duplicate_identity or unknown_identity),
                    "exception_state": snapshot_state if snapshot_state != "CURRENT" else "DUPLICATE_REQUIREMENT_IDENTITY" if duplicate_identity else "UNKNOWN_REQUIREMENT_IDENTITY" if unknown_identity else "NOT_SELECTED" if not selected_row else "NONE_ESTABLISHED",
                    "constraint": (
                        f"Required pillar projection is {snapshot_state.lower().replace('_', ' ')}."
                        if snapshot_state != "CURRENT" else "Required dependency is not selected." if not selected_row else "Duplicate required pillar identity." if duplicate_identity else "Unknown required pillar identity." if unknown_identity else None
                    ),
                    "duplicate_requirement_identity": duplicate_identity,
                    "unknown_requirement_identity": unknown_identity,
                    "source_system": provenance.get("source_system") or pillar.source,
                    "source_reference": provenance.get("source_reference") or pillar.snapshot_id,
                    "snapshot_id": pillar.snapshot_id,
                    "claim_id": pillar.claim_id,
                    "version_number": pillar.version_number,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                    "source_observed_at": provenance.get("source_observed_at") or provenance.get("source_observation_at"),
                    "source_observation_timestamp_basis": provenance.get("source_observation_timestamp_basis") or ("SOURCE_REPORTED_AT" if provenance.get("source_observed_at") or provenance.get("source_observation_at") else "NOT_SUPPLIED"),
                    "verification_verified_at": pillar.verified_at,
                    "verification_timestamp_basis": "TVS_VERIFIED_AT" if pillar.verified_at is not None else "NOT_SUPPLIED",
                    "snapshot_timestamp_basis": "CANONICAL_UCS_SNAPSHOT_GENERATED_AT" if pillar.snapshot_generated_at is not None else "NOT_SUPPLIED",
                    "last_successful_refresh": provenance.get("last_successful_refresh"),
                    "authoritative": True,
                }
            )

        row_exceptions = sum(1 for row in rows if row["coverage_exception"])
        reconciliation_exceptions = (
            (1 if current_count_consistency == "MISMATCH" else 0)
            + (1 if selected_count_consistency == "MISMATCH" else 0)
            + len(duplicate_pillars)
            + len(unknown_pillars)
            + len(unrepresented_pillars)
            + (1 if required is not None and required != len(expected_pillars) else 0)
        ) if population_evaluated and required is not None else None
        exception_count = row_exceptions + reconciliation_exceptions if reconciliation_exceptions is not None else None
        evaluation_status = "ESTABLISHED" if required is not None and selected is not None and canonical_current is not None and population_evaluated else "NOT_ESTABLISHED"
        complete = bool(
            evaluation_status == "ESTABLISHED"
            and required == len(expected_pillars)
            and selected == required
            and represented == required
            and canonical_current == required
            and unrepresented == 0
            and not duplicate_pillars
            and not unknown_pillars
            and current_count_consistency == "CONSISTENT"
            and selected_count_consistency == "CONSISTENT"
            and exception_count == 0
        )
        coverage_state = "COMPLETE" if complete else "ATTENTION_REQUIRED" if evaluation_status == "ESTABLISHED" else "NOT_ESTABLISHED"
        return {
            **cls._base(
                graph_id="TI_PILLAR_COVERAGE_HEATMAP",
                graph_type="HEATMAP",
                basis="CANONICAL_TI_PILLAR_REQUIREMENT_COVERAGE",
                limitations=(
                    "This matrix is limited to required dependency representation and snapshot currency; verification conditions remain source-owned and separately assessed.",
                    "Source freshness policy is carried for inspection only. TI does not perform source freshness evaluation.",
                    "Snapshot generation and TVS verification timestamps are not substituted for source observation time.",
                    "Unavailable lineage/time fields remain not established rather than being inferred.",
                ),
            ),
            "evaluation_status": evaluation_status,
            "coverage_state": coverage_state,
            "scope": "REQUIRED_LOWER_PILLAR_DEPENDENCY_SET",
            "required_count": required,
            "selected_count": selected,
            "observed_selected_count": observed_selected,
            "selected_count_consistency": selected_count_consistency,
            "represented_count": represented,
            "current_count": canonical_current,
            "observed_current_count": observed_current,
            "current_count_consistency": current_count_consistency,
            "unrepresented_count": unrepresented,
            "unrepresented_pillars": unrepresented_pillars,
            "duplicate_pillars": duplicate_pillars,
            "unknown_pillars": unknown_pillars,
            "complete_definition": "COMPLETE requires the exact governed lower-pillar identity set, reconciled required/selected/represented/current populations, no duplicate or unknown identities, and zero row or population reconciliation exceptions.",
            "dimensions": ("requirement", "selection_state", "coverage_state", "snapshot_currency_state", "freshness_policy_status", "coverage_exception", "source_lineage"),
            "rows": tuple(rows),
            "pillar_count": represented,
            "coverage_exception_count": exception_count,
        }

    @classmethod
    def _readiness_state_graph(
        cls,
        *,
        state: CanonicalTrustIntelligenceState,
        snapshot: TICanonicalSnapshot,
        history: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Project canonical readiness history as state episodes, not repeated observations."""
        observed: list[dict[str, Any]] = []
        for item in history:
            readiness = item.get("readiness") or item.get("readiness_state")
            timestamp = item.get("generated_at") or item.get("observed_at") or item.get("timestamp")
            if readiness is None or timestamp is None:
                continue
            observed.append(
                {
                    "timestamp": timestamp,
                    "state": readiness,
                    "source": "TEMPORAL_TRUST",
                    "state_id": item.get("state_id") or item.get("event_id"),
                    "historical": True,
                }
            )

        # Retain only state-change observations for the visible timeline. This
        # prevents a long sequence of identical readiness observations from
        # becoming a visually meaningless row of repeated points.
        compressed: list[dict[str, Any]] = []
        for item in observed:
            if compressed and compressed[-1].get("state") == item.get("state"):
                continue
            compressed.append(item)

        current = {
            "timestamp": snapshot.generated_at,
            "state": snapshot.readiness_state,
            "source": "TRUST_INTELLIGENCE",
            "state_id": snapshot.state_id,
            "historical": False,
        }
        if not compressed or compressed[-1].get("state") != current.get("state"):
            compressed.append(current)
        elif compressed:
            # Keep the current canonical timestamp/state authoritative without
            # fabricating another transition.
            compressed[-1] = current

        states = tuple(dict.fromkeys(str(item["state"]) for item in compressed if item.get("state")))
        transitions = tuple(
            {
                "from_state": previous.get("state"),
                "to_state": current_item.get("state"),
                "from_timestamp": previous.get("timestamp"),
                "to_timestamp": current_item.get("timestamp"),
            }
            for previous, current_item in zip(compressed, compressed[1:])
            if previous.get("state") != current_item.get("state")
        )
        return {
            **cls._base(
                graph_id="TI_INSTITUTIONAL_READINESS_STATE_GRAPH",
                graph_type="STATE_TIMELINE",
                basis="CANONICAL_TI_READINESS_STATE_HISTORY",
                limitations=(
                    "Readiness is an institutional synthesis state, not an investment recommendation or allocation instruction.",
                    "Historical points exist only where canonical retained observations exist.",
                    "Repeated observations of the same state are compressed for presentation; they are not treated as separate state transitions.",
                ),
            ),
            "x_field": "timestamp",
            "value_field": "state",
            "series": tuple(compressed),
            "current_state": snapshot.readiness_state,
            "historical_observation_count": len(observed),
            "display_transition_count": len(transitions),
            "transition_count": len(transitions),
            "states": tuple(states),
            "transitions": transitions,
            "historical_available": bool(observed),
            "investment_recommendation": False,
        }

    @classmethod
    def _confidence_evidence_quality_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        dimensions = state.confidence_dimensions
        dimension_names = (
            "evidence_availability",
            "verification_availability",
            "freshness",
            "cross_pillar_completeness",
            "dependency_health",
        )
        labels = {
            "evidence_availability": "Evidence availability",
            "verification_availability": "Verification availability",
            "freshness": "Freshness",
            "cross_pillar_completeness": "Cross-pillar completeness",
            "dependency_health": "Dependency health",
        }
        source_owner = {
            "evidence_availability": "CLAIM_OPERATIONS",
            "verification_availability": "TVS",
            "freshness": "CLAIM_OPERATIONS_UCS",
            "cross_pillar_completeness": "TRUST_INTELLIGENCE",
            "dependency_health": "TRUST_INTELLIGENCE",
        }
        source_label = {
            "evidence_availability": "Claim Operations",
            "verification_availability": "TVS",
            "freshness": "Claim Operations / UCS",
            "cross_pillar_completeness": "Trust Intelligence",
            "dependency_health": "Trust Intelligence",
        }

        trace = dimensions.get("_determination_trace") if isinstance(dimensions.get("_determination_trace"), Mapping) else {}
        measurements = []
        for name in dimension_names:
            raw = dimensions.get(name)
            percent = round(float(raw) * 100) if isinstance(raw, (int, float)) and not isinstance(raw, bool) and 0 <= float(raw) <= 1 else None
            condition = "NOT_ESTABLISHED" if raw is None else ("COMPLETE" if percent == 100 else "WATCH" if percent is not None and percent >= 75 else "LIMITED")
            if name == "freshness" and percent == 100:
                condition = "CURRENT"
            constrained_pillars = []
            if name == "verification_availability":
                for pillar in state.pillar_states:
                    combined = f"{str(pillar.verification_state or '')} {str(pillar.verification_band or '')}".upper()
                    if any(token in combined for token in ("INSUFFICIENT", "BLOCKED")):
                        condition = "INSUFFICIENT"
                    elif any(token in combined for token in ("LIMITED", "CONDITIONAL")):
                        if condition != "INSUFFICIENT":
                            condition = "LIMITED"
                    if any(token in combined for token in ("INSUFFICIENT", "BLOCKED", "LIMITED", "CONDITIONAL")):
                        constrained_pillars.append(pillar.pillar)
            elif name == "dependency_health":
                for pillar in state.pillar_states:
                    dependency = str(pillar.dependency_health or "").upper()
                    if dependency in {"CURRENT_LIMITED", "LIMITED", "INSUFFICIENT", "BLOCKED"}:
                        constrained_pillars.append(pillar.pillar)
                        condition = "INSUFFICIENT" if dependency in {"INSUFFICIENT", "BLOCKED"} else "LIMITED"
            elif name == "freshness":
                stale = [pillar.pillar for pillar in state.pillar_states if str(pillar.snapshot_state or "").upper() != "CURRENT"]
                constrained_pillars.extend(stale)
                if stale:
                    condition = "STALE"
            elif name == "cross_pillar_completeness":
                if state.coverage.get("selected") is None or state.coverage.get("required") is None:
                    condition = "NOT_ESTABLISHED"
            elif name == "evidence_availability":
                if state.coverage.get("selected") is None or state.coverage.get("required") is None:
                    condition = "NOT_ESTABLISHED"
            provenance_rows = []
            for pillar in state.pillar_states:
                provenance = dict(pillar.provenance or {})
                source_reference = provenance.get("source_reference") or pillar.snapshot_id or pillar.certificate_id
                if name == "verification_availability":
                    has_input = pillar.verification_state not in {"", "NOT_REPORTED", "UNKNOWN"} or pillar.verification_band not in {"", "NOT_REPORTED", "UNKNOWN"}
                    if not has_input:
                        continue
                if not source_reference:
                    continue
                observed_value = pillar.verified_at if name == "verification_availability" else pillar.snapshot_generated_at
                provenance_rows.append({
                    "pillar": pillar.pillar,
                    "claim_id": pillar.claim_id,
                    "version_number": pillar.version_number,
                    "snapshot_id": pillar.snapshot_id,
                    "certificate_id": pillar.certificate_id,
                    "source_system": provenance.get("source_system") or ("TVS" if name == "verification_availability" else pillar.source),
                    "source_reference": source_reference,
                    "observed_at": observed_value,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                })
            observation_times = [str(item["observed_at"]) for item in provenance_rows if item.get("observed_at") is not None]
            distinct_times = tuple(dict.fromkeys(observation_times))
            source_reference_count = len(provenance_rows) if provenance_rows else None
            canonical_condition = condition
            role = "CONSTRAINT" if condition in {"LIMITED", "WATCH", "INSUFFICIENT", "NOT_ESTABLISHED", "BLOCKED", "STALE"} else "POSITIVE_CONDITION"
            if name == "verification_availability" and constrained_pillars:
                limitation = f"Verification output is available for the represented source set, but {len(set(constrained_pillars))} pillar(s) have a constrained authoritative verification condition."
            elif name == "dependency_health" and constrained_pillars:
                limitation = f"Dependency health is limited or insufficient for {len(set(constrained_pillars))} pillar(s)."
            elif name == "freshness" and constrained_pillars:
                limitation = f"Freshness is not current for {len(set(constrained_pillars))} pillar(s)."
            elif canonical_condition == "NOT_ESTABLISHED":
                limitation = "The canonical basis does not establish this dimension's complete input state."
            elif role == "CONSTRAINT":
                limitation = "The canonical condition constrains confidence; inspect the listed pillar/source references for its basis."
            else:
                limitation = "No material constraint is recorded for this dimension in the available canonical observations."
            measurements.append(
                {
                    "dimension": name,
                    "key": name,
                    "label": labels[name],
                    "value": raw,
                    "unit": "ratio",
                    "percent": percent,
                    "availability_percent": percent,
                    "availability_status": "NOT_ESTABLISHED" if raw is None else ("COMPLETE" if percent == 100 else "PARTIAL"),
                    "status": canonical_condition,
                    "condition": canonical_condition,
                    "role": role,
                    "limitation": limitation,
                    "constrained_pillars": tuple(dict.fromkeys(constrained_pillars)),
                    "authoritative": True,
                    "source_owner": source_owner[name],
                    "source": source_label[name],
                    "basis": f"CANONICAL_{source_owner[name]}_READ_MODEL",
                    "source_reference_count": source_reference_count,
                    "source_references": tuple(provenance_rows),
                    "observed_at": distinct_times[0] if len(distinct_times) == 1 else None,
                    "source_observation_times": tuple({"pillar": item["pillar"], "observed_at": item["observed_at"], "snapshot_id": item["snapshot_id"], "source_reference": item["source_reference"]} for item in provenance_rows if item.get("observed_at") is not None),
                    "implication": limitation,
                }
            )
        return {
            **cls._base(
                graph_id="TI_CONFIDENCE_EVIDENCE_QUALITY_GRAPH",
                graph_type="CONFIDENCE_DIMENSION_PROFILE",
                basis="EXPLICIT_TI_CONFIDENCE_DIMENSIONS",
                limitations=(
                    "Values are explicit component dimensions, not a composite trust score.",
                    "Availability is distinct from condition; no dimension is used to infer another dimension.",
                ),
            ),
            "confidence_classification": state.confidence,
            "determination_trace": dict(trace),
            "determination_trace_status": "ESTABLISHED" if trace.get("rule_id") and trace.get("selected_branch") else "NOT_ESTABLISHED",
            "measurements": tuple(measurements),
            "component_only": True,
            "numeric_composite": False,
        }

    @classmethod
    def _dependency_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        nodes = [
            {
                "id": "TRUST_INTELLIGENCE",
                "kind": "SYNTHESIS",
                "label": "Trust Intelligence",
                "state": state.current_state,
                "confidence": state.confidence,
                "readiness": state.readiness.state,
                "details": {
                    "current_state": state.current_state,
                    "confidence": state.confidence,
                    "readiness": state.readiness.state,
                    "stability": state.stability,
                    "trend": state.trend,
                },
            }
        ]
        edges: list[dict[str, Any]] = []
        for pillar in state.pillar_states:
            nodes.append(
                {
                    "id": pillar.pillar,
                    "kind": "PILLAR",
                    "label": cls._display_label(pillar.pillar),
                    "pillar": pillar.pillar,
                    "state": pillar.pillar_posture,
                    "snapshot_state": pillar.snapshot_state,
                    "verification_state": pillar.verification_state,
                    "verification_band": pillar.verification_band,
                    "dependency_health": pillar.dependency_health,
                    "dependency_state": pillar.dependency_state,
                    "snapshot_id": pillar.snapshot_id,
                    "certificate_id": pillar.certificate_id,
                    "analytics_materialized": pillar.analytics_materialized,
                    "analytics_state": pillar.analytics_state,
                    "freshness_state": pillar.freshness_state,
                    "coverage_state": pillar.coverage_state,
                    "authority_state": pillar.authority_state,
                    "revalidation_state": pillar.revalidation_state,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                    "details": {
                        "pillar": cls._display_label(pillar.pillar),
                        "posture": pillar.pillar_posture,
                        "lifecycle": pillar.lifecycle,
                        "snapshot_state": pillar.snapshot_state,
                        "dependency_health": pillar.dependency_health,
                        "dependency_state": pillar.dependency_state,
                        "verification_state": pillar.verification_state,
                        "verification_band": pillar.verification_band,
                        "analytics_materialized": pillar.analytics_materialized,
                        "analytics_state": pillar.analytics_state,
                        "freshness_state": pillar.freshness_state,
                        "coverage_state": pillar.coverage_state,
                        "authority_state": pillar.authority_state,
                        "revalidation_state": pillar.revalidation_state,
                        "snapshot_id": pillar.snapshot_id,
                        "certificate_id": pillar.certificate_id,
                        "snapshot_generated_at": pillar.snapshot_generated_at,
                    },
                }
            )
            edges.append(
                {
                    "source": "TRUST_INTELLIGENCE",
                    "relation": "DEPENDS_ON",
                    "target": pillar.pillar,
                    "pillar_state": pillar.pillar_posture,
                    "snapshot_state": pillar.snapshot_state,
                    "verification_state": pillar.verification_state,
                    "verification_band": pillar.verification_band,
                    "dependency_health": pillar.dependency_health,
                    "dependency_state": pillar.dependency_state,
                    "freshness_state": pillar.freshness_state,
                    "coverage_state": pillar.coverage_state,
                    "authority_state": pillar.authority_state,
                    "revalidation_state": pillar.revalidation_state,
                    "basis": "EXPLICIT_CANONICAL_TI_PILLAR_DEPENDENCY",
                    "causal_inference": "NOT_PERFORMED",
                }
            )
        return {
            **cls._base(
                graph_id="TI_CROSS_PILLAR_DEPENDENCY_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="ELEVEN_PILLAR_CANONICAL_DEPENDENCY_PROJECTION",
                limitations=(
                    "Edges are explicit canonical Trust Intelligence → pillar dependency relationships; no pillar-to-pillar or causal influence is inferred.",
                ),
            ),
            "node_count": len(nodes),
            "dependency_count": len(state.pillar_states),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
        }

    @classmethod
    def _pillar_intelligence_relationship_graph(
        cls,
        state: CanonicalTrustIntelligenceState,
    ) -> dict[str, Any]:
        """Project the canonical pillar-to-owner intelligence relationships.

        The graph describes how each lower pillar is connected to TVS, TPS, DAS
        and Temporal Trust based on canonical ownership and materialized outputs.
        It does not infer unsupported causal influence between pillars.
        """
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []

        owner_nodes = {
            "TVS": {"id": "TVS", "kind": "AUTHORITY", "label": "TVS", "owner": "TVS"},
            "TPS": {"id": "TPS", "kind": "ANALYTICS_OWNER", "label": "TPS", "owner": "TPS"},
            "DAS": {"id": "DAS", "kind": "ANALYTICS_OWNER", "label": "DAS", "owner": "DAS"},
            "TEMPORAL_TRUST": {"id": "TEMPORAL_TRUST", "kind": "TEMPORAL_OWNER", "label": "Temporal Trust", "owner": "TEMPORAL_TRUST"},
        }
        nodes.extend(owner_nodes.values())

        for pillar in state.pillar_states:
            intelligence = dict(pillar.intelligence or state.pillar_intelligence.get(pillar.pillar, {}))
            verification = dict(intelligence.get("verification") or {})
            analytics = dict(intelligence.get("analytics") or {})
            temporal = dict(intelligence.get("temporal") or {})
            timeframe = dict(intelligence.get("timeframe") or {})
            relationships = tuple(intelligence.get("relationships") or ())

            pillar_id = f"PILLAR:{pillar.pillar}"
            nodes.append(
                {
                    "id": pillar_id,
                    "kind": "PILLAR_INTELLIGENCE",
                    "label": cls._display_label(pillar.pillar),
                    "pillar": pillar.pillar,
                    "state": pillar.pillar_posture,
                    "verification_state": pillar.verification_state,
                    "verification_band": pillar.verification_band,
                    "verification_score": verification.get("score"),
                    "analytics_count": analytics.get("signal_count", 0),
                    "analytics_owners": tuple(analytics.get("owners") or ()),
                    "timeframe": timeframe,
                    "details": intelligence,
                }
            )

            edges.append(
                {
                    "source": pillar_id,
                    "relation": "VERIFIED_BY",
                    "target": "TVS",
                    "state": verification.get("state") or pillar.verification_state,
                    "score": verification.get("score"),
                    "maximum": verification.get("maximum"),
                    "interpretation": "TVS supplies the claim-specific verification context for the pillar.",
                    "timeframe": timeframe,
                }
            )

            owners = set(str(item) for item in (analytics.get("owners") or ()))
            if "TPS" in owners:
                edges.append(
                    {
                        "source": pillar_id,
                        "relation": "ANALYZED_BY",
                        "target": "TPS",
                        "state": "COMPUTED" if analytics.get("available") else "UNAVAILABLE",
                        "signal_count": sum(1 for signal in (analytics.get("signals") or ()) if str(signal.get("owner")) == "TPS"),
                        "interpretation": "TPS supplies claim-scoped performance analytics where applicable.",
                        "timeframe": timeframe,
                    }
                )
            if "DAS" in owners:
                edges.append(
                    {
                        "source": pillar_id,
                        "relation": "ANALYZED_BY",
                        "target": "DAS",
                        "state": "COMPUTED" if analytics.get("available") else "UNAVAILABLE",
                        "signal_count": sum(1 for signal in (analytics.get("signals") or ()) if str(signal.get("owner")) == "DAS"),
                        "interpretation": "DAS supplies claim-scoped domain analytics and interpretations.",
                        "timeframe": timeframe,
                    }
                )

            edges.append(
                {
                    "source": pillar_id,
                    "relation": "MONITORED_BY",
                    "target": "TEMPORAL_TRUST",
                    "state": "REVALIDATION_REQUIRED" if temporal.get("revalidation_required") else "CURRENT",
                    "revalidation_required": bool(temporal.get("revalidation_required")),
                    "interpretation": "Temporal Trust owns current/prior state, material change and revalidation context.",
                    "timeframe": timeframe,
                }
            )

            # Claim Intelligence relationships are retained as node-level
            # governed details. We do not invent cross-pillar edges from them.
            if relationships:
                nodes[-1]["claim_intelligence_relationship_count"] = len(relationships)

        return {
            **cls._base(
                graph_id="TI_PILLAR_INTELLIGENCE_RELATIONSHIP_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="CANONICAL_PILLAR_STATE_VERIFICATION_ANALYTICS_TEMPORAL_RELATIONSHIPS",
                semantic="CANONICAL_PILLAR_INTELLIGENCE_RELATIONSHIPS",
                limitations=(
                    "Relationships express canonical ownership, dependency and temporal context; they do not imply unsupported causal influence.",
                    "Analytical values and interpretations remain owned by TPS/DAS; verification remains owned by TVS.",
                ),
            ),
            "value_semantics": "RELATIONSHIPS_AND_CONTEXT_NO_UNIVERSAL_TRUST_SCORE",
            "nodes": tuple(nodes),
            "edges": tuple(edges),
        }

    @classmethod
    def _analytical_owner_graph(cls, state: CanonicalTrustIntelligenceState) -> dict[str, Any]:
        """Compact analytical ownership graph; metric values are not repeated here."""
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        owner_nodes = (
            {"id": "TPS", "kind": "ANALYTICS_OWNER", "label": "TPS", "owner": "TPS"},
            {"id": "DAS", "kind": "ANALYTICS_OWNER", "label": "DAS", "owner": "DAS"},
            {"id": "TVS", "kind": "VERIFICATION_OWNER", "label": "TVS", "owner": "TVS"},
        )
        nodes.extend(owner_nodes)
        for pillar in state.pillar_states:
            intelligence = dict(pillar.intelligence or state.pillar_intelligence.get(pillar.pillar, {}))
            analytics = dict(intelligence.get("analytics") or {})
            profile = dict(analytics.get("analytical_profile") or {})
            pillar_id = f"PILLAR:{pillar.pillar}"
            nodes.append({
                "id": pillar_id,
                "kind": "PILLAR_ANALYTICS",
                "pillar": pillar.pillar,
                "label": cls._display_label(pillar.pillar),
                "observation_count": int(profile.get("observation_count") or 0),
                "computed_observation_count": int(profile.get("computed_observation_count") or 0),
                "owners": dict(profile.get("owners") or {}),
                "analytical_coverage_ratio": profile.get("analytical_coverage_ratio"),
            })
            owners = dict(profile.get("owners") or {})
            for owner in ("TPS", "DAS"):
                count = int(owners.get(owner) or 0)
                if count <= 0:
                    continue
                edges.append({
                    "source": pillar_id,
                    "relation": "ANALYZED_BY",
                    "target": owner,
                    "observation_count": count,
                    "basis": "CANONICAL_CLAIM_OPERATIONS_ANALYTICAL_PROFILE",
                    "causal_inference": False,
                })
            verification = dict(profile.get("verification") or {})
            if verification.get("available"):
                edges.append({
                    "source": pillar_id,
                    "relation": "VERIFIED_BY",
                    "target": "TVS",
                    "verification_band": verification.get("band"),
                    "verification_score": verification.get("score"),
                    "verification_maximum": verification.get("maximum"),
                    "basis": "CANONICAL_TVS_VERIFICATION_CONTEXT",
                    "causal_inference": False,
                })
        return {
            **cls._base(
                graph_id="TI_ANALYTICAL_OWNER_RELATIONSHIP_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                semantic="ANALYTICAL_OWNERSHIP_AND_VERIFICATION",
                basis="CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
                limitations=(
                    "Edges show canonical analytical/verification ownership only; they do not imply causal influence.",
                    "Metric values remain in the claim-scoped analytical observation contract and are not duplicated in this graph.",
                ),
            ),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
        }

    @classmethod
    def _workspace_claim_lineage_graph(
        cls,
        monitoring: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Project workspace claim monitoring as a hierarchical institutional graph.

        The graph surface intentionally shows the institutional hierarchy rather than
        every claim-version node at once. Each pillar node carries the complete
        claim-series/version lineage in its canonical details so the graph can be
        inspected progressively without a wall of overlapping nodes.
        """
        nodes: list[dict[str, Any]] = [
            {
                "id": "TRUST_INTELLIGENCE",
                "kind": "SYNTHESIS",
                "label": "Trust Intelligence",
                "state": "WORKSPACE MONITORING",
                "details": {
                    "scope": "Workspace-wide lower-pillar claim monitoring",
                    "workspace_claim_count": monitoring.get("total_workspace_claims", 0),
                    "lower_pillar_claim_versions": monitoring.get("lower_pillar_claim_versions", 0),
                    "claim_series_count": monitoring.get("claim_series_count", 0),
                    "linked_succession_series_count": monitoring.get("linked_succession_series_count", 0),
                    "independent_series_count": monitoring.get("independent_series_count", 0),
                    "revalidation_required_claim_versions": monitoring.get("revalidation_required_claim_versions", 0),
                    "progression": "Institution → Pillar → Claim series → Version lineage",
                },
            }
        ]
        edges: list[dict[str, Any]] = []
        pillar_intelligence = monitoring.get("pillar_intelligence")
        source_profiles = pillar_intelligence if isinstance(pillar_intelligence, Mapping) else {}

        for pillar in TRUST_INTELLIGENCE_PILLARS:
            profile = source_profiles.get(pillar) if isinstance(source_profiles, Mapping) else None
            if not isinstance(profile, Mapping):
                continue
            claim_series = tuple(profile.get("claim_series") or ())
            claim_count = int(profile.get("claim_count", 0) or 0)
            if claim_count <= 0 and not claim_series:
                continue

            series_lines: list[str] = []
            for series in claim_series:
                if not isinstance(series, Mapping):
                    continue
                sid = series.get("series_id")
                versions = tuple(series.get("versions") or ())
                current = series.get("current") if isinstance(series.get("current"), Mapping) else {}
                version_tokens = " → ".join(
                    f"v{item.get('version_number')}"
                    for item in versions
                    if isinstance(item, Mapping)
                )
                series_lines.append(
                    f"Series {sid}: {version_tokens or 'no version'} · "
                    f"current #{current.get('claim_id')} v{current.get('version_number')} · "
                    f"{series.get('lineage_class', 'CLAIM_SERIES')}"
                )

            pillar_id = f"PILLAR:{pillar}"
            nodes.append({
                "id": pillar_id,
                "kind": "PILLAR",
                "label": cls._display_label(pillar),
                "pillar": pillar,
                "claim_count": claim_count,
                "claim_series_count": profile.get("claim_series_count", len(claim_series)),
                "current_version_count": profile.get("current_version_count", 0),
                "historical_version_count": profile.get("historical_version_count", 0),
                "state_distribution": profile.get("state_distribution") or {},
                "verification_distribution": profile.get("verification_distribution") or {},
                "analytics": profile.get("analytics") or {},
                "temporal": profile.get("temporal") or {},
                "details": {
                    "pillar": cls._display_label(pillar),
                    "claim_count": claim_count,
                    "claim_series_count": profile.get("claim_series_count", len(claim_series)),
                    "current_version_count": profile.get("current_version_count", 0),
                    "historical_version_count": profile.get("historical_version_count", 0),
                    "linked_succession_series_count": profile.get("linked_succession_series_count", 0),
                    "independent_series_count": profile.get("independent_series_count", 0),
                    "state_distribution": profile.get("state_distribution") or {},
                    "verification_distribution": profile.get("verification_distribution") or {},
                    "analytics": profile.get("analytics") or {},
                    "temporal": profile.get("temporal") or {},
                    "claim_series": tuple(series_lines),
                    "drilldown": "Select this pillar for claim-series and version-lineage detail.",
                },
            })
            edges.append({
                "source": pillar_id,
                "relation": "MONITORED_BY",
                "target": "TRUST_INTELLIGENCE",
                "state": "CURRENT" if profile.get("current_version_count", 0) else "UNRESOLVED",
                "interpretation": "The workspace monitoring plane tracks every canonical claim series and available version for this lower pillar.",
            })

        unmapped = tuple(monitoring.get("unmapped_claims") or ())
        if unmapped:
            nodes.append({
                "id": "UNMAPPED_WORKSPACE_CLAIMS",
                "kind": "CLAIM_GROUP",
                "label": "Other workspace claims",
                "claim_count": len(unmapped),
                "details": {
                    "claim_count": len(unmapped),
                    "reason": "Canonical claims outside the eleven lower Trust Intelligence pillars.",
                },
            })
            edges.append({
                "source": "UNMAPPED_WORKSPACE_CLAIMS",
                "relation": "EXCLUDED_FROM_LOWER_PILLARS",
                "target": "TRUST_INTELLIGENCE",
                "interpretation": "Canonical workspace claims outside the eleven lower Trust Intelligence pillars remain visible as an explicit boundary.",
            })

        return {
            **cls._base(
                graph_id="TI_WORKSPACE_CLAIM_LINEAGE_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="CANONICAL_UCS_WORKSPACE_CLAIM_INVENTORY_SERIES_AND_VERSION_LINEAGE",
                semantic="WORKSPACE_CLAIM_MONITORING_HIERARCHY",
                limitations=(
                    "The graph intentionally aggregates claims by pillar and claim series for readability.",
                    "Version lineage is preserved inside the selected pillar node details; it is never inferred across independent claim roots.",
                    "Missing snapshot, verification, analytics or temporal state is not inferred.",
                ),
            ),
            "value_semantics": "WORKSPACE_CLAIM_HIERARCHY_WITH_EXPLICIT_SERIES_LINEAGE_NO_UNIVERSAL_TRUST_SCORE",
            "workspace_claim_count": monitoring.get("total_workspace_claims", 0),
            "lower_pillar_claim_versions": monitoring.get("lower_pillar_claim_versions", 0),
            "claim_series_count": monitoring.get("claim_series_count", 0),
            "linked_succession_series_count": monitoring.get("linked_succession_series_count", 0),
            "independent_series_count": monitoring.get("independent_series_count", 0),
            "nodes": tuple(nodes),
            "edges": tuple(edges),
        }

    @classmethod
    def _pillar_trust_state_evolution_graph(
        cls,
        monitoring: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Project governed lower-pillar posture observations through time.

        The graph is observation-oriented rather than a synthetic trust score.
        A point belongs to the originating claim/version and claim series. Only
        canonical version-linked series are eligible for connected transitions;
        independent claim roots remain distinct observations.
        """
        source_profiles = monitoring.get("pillar_intelligence")
        source_profiles = source_profiles if isinstance(source_profiles, Mapping) else {}

        pillar_series: list[dict[str, Any]] = []
        all_points: list[dict[str, Any]] = []

        def point_time(row: Mapping[str, Any]) -> str | None:
            for key in ("created_at", "snapshot_generated_at", "verified_at", "updated_at"):
                value = row.get(key)
                if value is not None and str(value).strip():
                    return str(value)
            return None

        for pillar in TRUST_INTELLIGENCE_PILLARS:
            profile = source_profiles.get(pillar)
            if not isinstance(profile, Mapping):
                continue
            series = profile.get("claim_series")
            series = series if isinstance(series, (list, tuple)) else ()
            pillar_points: list[dict[str, Any]] = []
            for series_record in series:
                if not isinstance(series_record, Mapping):
                    continue
                series_id = series_record.get("series_id")
                lineage_class = str(series_record.get("lineage_class") or "INDEPENDENT_CLAIM_SERIES")
                linked = bool(series_record.get("linked_version_lineage") is True)
                versions = series_record.get("versions")
                versions = versions if isinstance(versions, (list, tuple)) else ()
                for row in versions:
                    if not isinstance(row, Mapping):
                        continue
                    timestamp = point_time(row)
                    state = str(
                        row.get("pillar_posture")
                        or row.get("claim_verdict")
                        or "NOT_ESTABLISHED"
                    ).strip().upper()
                    if not timestamp:
                        continue
                    item = {
                        "timestamp": timestamp,
                        "state": state,
                        "pillar": pillar,
                        "pillar_label": cls._display_label(pillar),
                        "series_id": series_id,
                        "claim_id": row.get("claim_id"),
                        "version_number": row.get("version_number"),
                        "claim_name": row.get("name"),
                        "historical": not bool(row.get("is_latest_version")),
                        "current": bool(row.get("is_latest_version")),
                        "lineage_class": lineage_class,
                        "connected": linked,
                        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
                        "owner": "TRUST_INTELLIGENCE",
                    }
                    pillar_points.append(item)
                    all_points.append(item)

            pillar_points.sort(
                key=lambda item: (
                    str(item.get("timestamp") or ""),
                    int(item.get("version_number") or 0),
                    int(item.get("claim_id") or 0),
                )
            )
            if pillar_points:
                pillar_series.append(
                    {
                        "id": f"PILLAR:{pillar}",
                        "pillar": pillar,
                        "label": cls._display_label(pillar),
                        "points": tuple(pillar_points),
                    }
                )

        all_points.sort(
            key=lambda item: (
                str(item.get("timestamp") or ""),
                str(item.get("pillar") or ""),
                int(item.get("claim_id") or 0),
                int(item.get("version_number") or 0),
            )
        )

        limitations = (
            "This graph represents canonical pillar posture observations from workspace claim/version projections; it is not a universal numeric trust score.",
            "Independent claim roots are displayed as separate observations and are never treated as institutional succession.",
            "Connected progression is asserted only for canonical version-linked claim series.",
            "Missing timestamps or states are omitted rather than inferred.",
        )

        return {
            **cls._base(
                graph_id="TI_PILLAR_TRUST_STATE_EVOLUTION",
                graph_type="STATE_TIMELINE",
                basis="CANONICAL_UCS_WORKSPACE_CLAIM_SERIES_AND_VERSION_OBSERVATIONS",
                semantic="PILLAR_TRUST_STATE_EVOLUTION",
                limitations=limitations,
            ),
            "x_field": "timestamp",
            "value_field": "state",
            "not_a_numeric_score": True,
            "pillar_count": len(pillar_series),
            "observation_count": len(all_points),
            "series": tuple(pillar_series),
            # Flat points remain available for consumers that do not support
            # grouped series, while each point retains its pillar/series scope.
            "points": tuple(all_points),
        }

    @classmethod
    def _revalidation_graph(
        cls,
        *,
        state: CanonicalTrustIntelligenceState,
        snapshot: TICanonicalSnapshot,
        events: Sequence[Mapping[str, Any]],
        revalidation_plan: Mapping[str, Any],
    ) -> dict[str, Any]:
        temporal = snapshot.temporal_context or {}
        affected_pillars = tuple(temporal.get("affected_pillars") or revalidation_plan.get("affected_pillars") or ())
        open_requests = tuple(temporal.get("open_requests") or revalidation_plan.get("open_requests") or ())
        last_event_id = temporal.get("last_event_id") or revalidation_plan.get("last_event_id")

        raw_required = temporal.get("revalidation_required")
        explicit_state = str(
            temporal.get("revalidation_determination_state")
            or temporal.get("determination_state")
            or revalidation_plan.get("determination_state")
            or ""
        ).strip().upper()
        explicitly_supplied = temporal.get("revalidation_required_supplied") is True
        if raw_required is True or explicit_state in {"REQUIRED", "REVALIDATION_REQUIRED"}:
            required: bool | None = True
        elif explicit_state in {"NOT_REQUIRED", "REVALIDATION_NOT_REQUIRED"}:
            required = False
        elif raw_required is False and explicitly_supplied:
            required = False
        else:
            # None and an unqualified False are both non-establishment. A lack
            # of events/requests is not an explicit negative determination.
            required = None
        determination_state = "REQUIRED" if required is True else ("NOT_REQUIRED" if required is False else "NOT_ESTABLISHED")

        nodes: list[dict[str, Any]] = [{
            "id": "TRUST_INTELLIGENCE",
            "kind": "SYNTHESIS",
            "label": "Trust Intelligence",
            "state": state.current_state,
            "revalidation_state": state.revalidation_trigger_state,
            "details": {
                "current_state": state.current_state,
                "revalidation_state": state.revalidation_trigger_state,
                "revalidation_required": required,
                "determination_state": determination_state,
                "determination_established": required is not None,
                "affected_pillars": tuple(affected_pillars),
                "open_request_count": len(open_requests),
                "last_event_id": last_event_id,
            },
        }]
        edges: list[dict[str, Any]] = []

        if last_event_id:
            nodes.append({
                "id": f"EVENT:{last_event_id}",
                "kind": "TEMPORAL_EVENT",
                "label": "Temporal event",
                "event_id": last_event_id,
                "details": {"event_id": last_event_id, "source": "Temporal Trust"},
            })
            edges.append({"source": f"EVENT:{last_event_id}", "relation": "AFFECTS", "target": "TRUST_INTELLIGENCE"})

        for pillar in affected_pillars:
            nodes.append({
                "id": f"PILLAR:{pillar}",
                "kind": "PILLAR",
                "label": cls._display_label(pillar),
                "pillar": pillar,
                "details": {"pillar": cls._display_label(pillar), "scope": tuple(temporal.get("minimum_revalidation_scopes") or ())},
            })
            edges.append({
                "source": "TRUST_INTELLIGENCE",
                "relation": "REQUIRES_REVALIDATION" if required is True else "AFFECTED_CONTEXT",
                "target": f"PILLAR:{pillar}",
                "minimum_scopes": tuple(temporal.get("minimum_revalidation_scopes") or ()),
            })

        for index, request in enumerate(open_requests):
            if isinstance(request, Mapping):
                request_id = request.get("request_id") or request.get("id") or f"OPEN_REQUEST:{index}"
                request_payload = {
                    "id": f"REQUEST:{request_id}",
                    "kind": "REVALIDATION_REQUEST",
                    "label": "Open revalidation request",
                    "request_id": request_id,
                    "scope": request.get("scope"),
                    "status": request.get("status"),
                    "details": {"request_id": request_id, "scope": request.get("scope"), "status": request.get("status")},
                }
            else:
                request_id = str(request)
                request_payload = {
                    "id": f"REQUEST:{request_id}",
                    "kind": "REVALIDATION_REQUEST",
                    "label": "Open revalidation request",
                    "request_id": request_id,
                    "details": {"request_id": request_id},
                }
            nodes.append(request_payload)
            edges.append({"source": "TRUST_INTELLIGENCE", "relation": "HAS_OPEN_REVALIDATION_REQUEST", "target": request_payload["id"]})

        nodes.append({
            "id": f"REVALIDATION:{determination_state}",
            "kind": "STATUS",
            "label": {
                "REQUIRED": "Revalidation required",
                "NOT_REQUIRED": "Revalidation not required",
                "NOT_ESTABLISHED": "Revalidation determination not established",
            }[determination_state],
            "state": determination_state,
            "details": {
                "revalidation_required": required,
                "determination_established": required is not None,
                "basis": temporal.get("revalidation_determination_basis") or revalidation_plan.get("determination_basis") or "TEMPORAL_TRUST_CANONICAL_CONTEXT",
            },
        })
        edges.append({
            "source": "TRUST_INTELLIGENCE",
            "relation": "HAS_REVALIDATION_DETERMINATION",
            "target": f"REVALIDATION:{determination_state}",
        })

        return {
            **cls._base(
                graph_id="TI_REVALIDATION_GRAPH",
                graph_type="RELATIONSHIP_GRAPH",
                basis="TEMPORAL_TRUST_REVALIDATION_CONTEXT",
                source_system="TEMPORAL_TRUST",
                owner="TEMPORAL_TRUST",
                limitations=(
                    "Temporal Trust remains authoritative for event classification, affected-claim resolution and minimum revalidation scope.",
                    "An absent event, affected pillar or open request does not establish NOT_REQUIRED.",
                    "An explicit negative determination is shown only when the canonical source supplies it.",
                ),
            ),
            "trigger_state": state.revalidation_trigger_state,
            "required": required,
            "determination_state": determination_state,
            "determination_established": required is not None,
            "nodes": tuple(nodes),
            "edges": tuple(edges),
            "event_count": len(events),
        }

