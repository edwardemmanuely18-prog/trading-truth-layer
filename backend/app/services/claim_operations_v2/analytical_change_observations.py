from __future__ import annotations

"""Build source-grounded, observation-only analytical change records.

This module does not classify materiality, decide whether a change is good or bad,
or calculate TPS/DAS outputs. It compares already-produced, canonical values only.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence


def _read(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "value") and not isinstance(value, (str, bytes, Mapping, list, tuple)):
        value = value.value
    return str(value).strip()


def _number(value: Any) -> Decimal | None:
    """Parse for comparison without converting source values to binary float."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _stored_value(value: Any) -> Any:
    """Keep JSON-compatible source numerics exact when the producer used Decimal."""
    return str(value) if isinstance(value, Decimal) else value


def _point_timestamp(point: Mapping[str, Any]) -> tuple[datetime, str] | None:
    raw = next(
        (point.get(key) for key in (
            "timestamp", "observed_at", "effective_at", "time", "date", "period_end", "period_start"
        ) if point.get(key) not in (None, "")),
        None,
    )
    if raw is None:
        return None
    if isinstance(raw, datetime):
        parsed = raw
        display = raw.isoformat()
    else:
        display = str(raw).strip()
        try:
            parsed = datetime.fromisoformat(display.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    # Never assign a timezone to a naive source timestamp. A timestamp without
    # an explicit offset is not safe to persist as an event's effective time.
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc), display


def _nested_measurement(source: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in ("measurement_metadata", "unit_metadata", "measurement", "unit"):
        nested = source.get(name)
        if isinstance(nested, Mapping):
            result.update(nested)
    result.update(source)
    unit = result.get("unit")
    if isinstance(unit, Mapping):
        nested = dict(unit)
        result.update(nested)
        result["unit"] = nested.get("unit") or nested.get("type") or nested.get("dimension")
    currency = result.get("currency")
    if isinstance(currency, Mapping):
        result["currency_code"] = result.get("currency_code") or currency.get("code") or currency.get("currency_code")
    return result


def _measurement_signature(metadata: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    normalized = _nested_measurement(metadata)
    return (
        _text(normalized.get("unit") or normalized.get("measurement_dimension") or normalized.get("quantity_kind")).upper(),
        _text(normalized.get("currency_code") or normalized.get("denomination")).upper(),
        _text(normalized.get("display_unit") or normalized.get("unit_label") or normalized.get("unit_symbol")).upper(),
        _text(normalized.get("display_scale") or 1),
        _text(normalized.get("methodology") or normalized.get("methodology_id") or normalized.get("methodology_version") or normalized.get("calculation_basis")),
    )


def _metadata_fields(metadata: Mapping[str, Any]) -> dict[str, Any]:
    normalized = _nested_measurement(metadata)
    return {
        "unit": normalized.get("unit") or normalized.get("measurement_dimension") or normalized.get("quantity_kind"),
        "display_unit": normalized.get("display_unit") or normalized.get("unit_label") or normalized.get("unit_symbol"),
        "currency_code": normalized.get("currency_code") or normalized.get("denomination"),
        "display_scale": normalized.get("display_scale") or 1,
        "methodology": normalized.get("methodology") or normalized.get("methodology_id") or normalized.get("methodology_version") or normalized.get("calculation_basis"),
    }


def _output_groups(bundle: Any) -> list[tuple[str, Mapping[str, Any], Mapping[str, Any]]]:
    analytics = _read(bundle, "analytics")
    performance = _read(bundle, "performance")
    return [
        (
            "DAS",
            _mapping(_read(analytics, "domain_outputs", {})),
            _mapping(_read(analytics, "domain_output_metadata", {})),
        ),
        (
            "TPS",
            _mapping(_read(performance, "derived_outputs", {})),
            _mapping(_read(performance, "derived_output_metadata", {})),
        ),
    ]


def _lineage_metadata(bundle: Any, claim_type: str, claim_id: int, version_number: int) -> dict[str, Any]:
    intelligence = _mapping(_read(bundle, "claim_intelligence", {}))
    root_claim_id = intelligence.get("root_claim_id") or claim_id
    return {
        "claim_id": int(claim_id),
        "root_claim_id": int(root_claim_id) if str(root_claim_id).isdigit() else root_claim_id,
        "version_number": int(version_number),
        "claim_type": str(claim_type).upper(),
        "affected_claim_ids": [int(claim_id)],
        "affected_pillars": [str(claim_type).upper()],
        "snapshot_id": _text(_read(bundle, "composite_snapshot_id")) or None,
    }


def _native_series_observations(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: str,
    bundle: Any,
) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    lineage = _lineage_metadata(bundle, claim_type, claim_id, version_number)
    for owner, outputs, output_metadata in _output_groups(bundle):
        for raw_key, raw_value in outputs.items():
            if not isinstance(raw_value, (list, tuple)) or len(raw_value) < 2:
                continue
            metric_key = str(raw_key)
            parent_meta = _nested_measurement(_mapping(output_metadata.get(raw_key)))
            if not all(isinstance(point, Mapping) for point in raw_value):
                continue

            grouped: dict[str, list[tuple[datetime, str, Mapping[str, Any], Any, Decimal, dict[str, Any]]]] = {}
            invalid_series = False
            for raw_point in raw_value:
                point = _mapping(raw_point)
                timestamp = _point_timestamp(point)
                numeric = _number(point.get("value", point.get("numeric_value")))
                if timestamp is None or numeric is None:
                    invalid_series = True
                    break
                # A source can encode multiple accounts/series inside one output.
                # Keep them separate rather than concatenating independent points.
                group_key = _text(
                    point.get("series_id") or point.get("source_series_id") or point.get("account_id")
                    or point.get("account_reference") or point.get("source_id") or "NATIVE_SOURCE_SERIES"
                )
                point_meta = dict(parent_meta)
                point_meta.update(_nested_measurement(point))
                raw_value = point.get("value", point.get("numeric_value"))
                grouped.setdefault(group_key, []).append((timestamp[0], timestamp[1], point, _stored_value(raw_value), numeric, point_meta))
            if invalid_series:
                continue

            for group_key, points in grouped.items():
                points.sort(key=lambda item: item[0])
                if len(points) < 2:
                    continue
                timestamps = [item[0] for item in points]
                if len(set(timestamps)) != len(timestamps):
                    continue

                # Preserve every adjacent source-observed numeric movement in this
                # native series, not only the latest one. Stable event identities make
                # repeated materialization and historical reconciliation idempotent.
                for pair_index, (prior, current) in enumerate(zip(points[:-1], points[1:]), start=1):
                    if prior[4] == current[4]:
                        continue

                    prior_signature = _measurement_signature(prior[5])
                    current_signature = _measurement_signature(current[5])
                    compatible = True
                    # Metadata may be unspecified, but an explicit unit, currency,
                    # scale or methodology conflict prevents a numerical change event.
                    for field_index in range(len(prior_signature)):
                        left, right = prior_signature[field_index], current_signature[field_index]
                        if (left and right and left != right) or (bool(left) != bool(right)):
                            compatible = False
                            break
                    if not compatible:
                        continue

                    metadata_fields = _metadata_fields(current[5])
                    metric_metadata = {
                        **lineage,
                        "metric_key": metric_key,
                        "analytical_metric": metric_key,
                        "output_key": metric_key,
                        "owner": owner,
                        "source_domain": owner,
                        "source_system": owner,
                        "series_id": group_key,
                        "observation_origin": "CANONICAL_NATIVE_SERIES",
                        "comparison_basis": "EXPLICIT_SOURCE_TIMESTAMPS_WITHIN_ONE_NATIVE_SERIES",
                        "observation_sequence": pair_index,
                        "observation_interval": {
                            "previous_timestamp": prior[1],
                            "current_timestamp": current[1],
                        },
                        "materiality_assessment": "NOT_ASSESSED",
                        "revalidation_required": False,
                        "measurement": metadata_fields,
                        "temporal_resolution": {
                            "resolver_version": "OBSERVATION_ONLY",
                            "affected_claim_ids": lineage["affected_claim_ids"],
                            "affected_pillars": lineage["affected_pillars"],
                            "resolutions": [],
                        },
                    }
                    before_state = {
                        "metric_key": metric_key,
                        "owner": owner,
                        "value": prior[3],
                        "timestamp": prior[1],
                        **_metadata_fields(prior[5]),
                    }
                    after_state = {
                        "metric_key": metric_key,
                        "owner": owner,
                        "value": current[3],
                        "timestamp": current[1],
                        **metadata_fields,
                    }
                    stable_key = "|".join((
                        str(workspace_id), str(claim_id), owner, metric_key, group_key,
                        prior[1], current[1], repr(prior[4]), repr(current[4]), repr(current_signature),
                    ))
                    observations.append({
                        "observation_key": stable_key,
                        "event_type": "ANALYTICAL_OUTPUT_CHANGE_OBSERVED",
                        "source_type": owner,
                        "dependency_key": f"metric:{str(claim_type).lower()}:{owner.lower()}:{metric_key}",
                        "effective_at": current[1],
                        "source_reference": lineage.get("snapshot_id"),
                        "actor_id": "SYSTEM:CLAIM_MATERIALIZATION",
                        "before_state": before_state,
                        "after_state": after_state,
                        "metadata": metric_metadata,
                    })
    return observations


def _scalar_version_observations(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: str,
    bundle: Any,
    prior_bundle: Any | None,
) -> list[dict[str, Any]]:
    if prior_bundle is None:
        return []
    observations: list[dict[str, Any]] = []
    lineage = _lineage_metadata(bundle, claim_type, claim_id, version_number)
    current_generated = _text(_read(bundle, "generated_at")) or None
    prior_generated = _text(_read(prior_bundle, "generated_at")) or None
    current_groups = _output_groups(bundle)
    prior_groups = {owner: (outputs, metadata) for owner, outputs, metadata in _output_groups(prior_bundle)}

    for owner, outputs, output_metadata in current_groups:
        prior_outputs, prior_metadata = prior_groups.get(owner, ({}, {}))
        for raw_key, current_value in outputs.items():
            if raw_key not in prior_outputs:
                continue
            previous_value = prior_outputs[raw_key]
            current_meta = _nested_measurement(_mapping(output_metadata.get(raw_key)))
            previous_meta = _nested_measurement(_mapping(prior_metadata.get(raw_key)))
            current_is_scalar = _number(current_value) is not None
            previous_is_scalar = _number(previous_value) is not None
            if not current_is_scalar or not previous_is_scalar:
                continue  # native series changes use their own timestamped source points
            current_number = _number(current_value)
            previous_number = _number(previous_value)
            current_signature = _measurement_signature(current_meta)
            previous_signature = _measurement_signature(previous_meta)
            metadata_changed = current_signature != previous_signature
            if current_number == previous_number and not metadata_changed:
                continue
            event_type = "ANALYTICAL_MEASUREMENT_CONTRACT_CHANGED" if metadata_changed else "ANALYTICAL_OUTPUT_CHANGE_OBSERVED"
            before_state = {"metric_key": str(raw_key), "owner": owner, "value": _stored_value(previous_value), **_metadata_fields(previous_meta)}
            after_state = {"metric_key": str(raw_key), "owner": owner, "value": _stored_value(current_value), **_metadata_fields(current_meta)}
            metric_metadata = {
                **lineage,
                "metric_key": str(raw_key),
                "analytical_metric": str(raw_key),
                "output_key": str(raw_key),
                "owner": owner,
                "source_domain": owner,
                "source_system": owner,
                "observation_origin": "CANONICAL_CLAIM_VERSION_COMPARISON",
                "comparison_basis": "SAME_CLAIM_ID_ADJACENT_MATERIALIZED_VERSIONS",
                "previous_version_number": int(version_number) - 1,
                "current_version_number": int(version_number),
                "previous_snapshot_id": _text(_read(prior_bundle, "composite_snapshot_id")) or None,
                "current_snapshot_id": lineage.get("snapshot_id"),
                "materiality_assessment": "NOT_ASSESSED",
                "revalidation_required": False,
                "temporal_resolution": {
                    "resolver_version": "OBSERVATION_ONLY",
                    "affected_claim_ids": lineage["affected_claim_ids"],
                    "affected_pillars": lineage["affected_pillars"],
                    "resolutions": [],
                },
            }
            stable_key = "|".join((
                str(workspace_id), str(claim_id), owner, str(raw_key), str(version_number - 1), str(version_number),
                repr(previous_number), repr(current_number), repr(previous_signature), repr(current_signature),
            ))
            observations.append({
                "observation_key": stable_key,
                "event_type": event_type,
                "source_type": owner,
                "dependency_key": f"metric:{str(claim_type).lower()}:{owner.lower()}:{raw_key}",
                "effective_at": current_generated,
                "source_reference": lineage.get("snapshot_id"),
                "actor_id": "SYSTEM:CLAIM_MATERIALIZATION",
                "before_state": {**before_state, "timestamp": prior_generated},
                "after_state": {**after_state, "timestamp": current_generated},
                "metadata": metric_metadata,
            })
    return observations


def build_analytical_change_observations(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim_type: str,
    bundle: Any,
    prior_bundle: Any | None = None,
) -> tuple[dict[str, Any], ...]:
    """Describe source-reported changes without classifying their materiality."""
    if not isinstance(workspace_id, int) or workspace_id < 1 or not isinstance(claim_id, int) or claim_id < 1:
        return ()
    native = _native_series_observations(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
        bundle=bundle,
    )
    scalar = _scalar_version_observations(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_type=claim_type,
        bundle=bundle,
        prior_bundle=prior_bundle,
    )
    return tuple(native + scalar)
