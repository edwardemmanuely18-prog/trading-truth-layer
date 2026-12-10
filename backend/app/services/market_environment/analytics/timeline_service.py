from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.services.market_environment.models import (
    MarketEnvironmentAnalyticsBatch,
    MarketEnvironmentAnalyticsResult,
    MarketEnvironmentSeries,
    MarketEnvironmentDataset,
    MarketEnvironmentSource,
    MarketEnvironmentObservation,
    MarketEnvironmentIndicator,
)
from app.services.market_environment.analytics.indicator_engine import IndicatorEngine
from app.services.market_environment.analytics.methodology_registry import get_method


EXECUTION_ENGINE_VERSION = "ME-ANALYTICS-ENGINE-1.0"
MAX_SERIES_PER_BATCH = 100
MAX_HISTORY_ROWS_PER_SERIES = 20000
MAX_OUTPUT_ROWS_PER_BATCH = 10000


def _iso(value):
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _input_snapshot(row):
    return {
        "observation_id": int(row.id),
        "observation_period_start": _iso(row.observation_period_start),
        "observation_period_end": _iso(row.observation_period_end),
        "release_id": row.release_id,
        "acquisition_run_id": row.acquisition_run_id,
        "canonical_observation_key": row.canonical_observation_key,
        "source_value_hash": row.source_value_hash,
        "source_value_text": row.source_value_text,
        "is_current": bool(row.is_current),
        "normalized_value": str(row.normalized_value) if row.normalized_value is not None else None,
        "raw_value": str(row.raw_value) if row.raw_value is not None else None,
        "unit": row.unit,
        "vintage_date": _iso(row.vintage_date),
        "observed_at": _iso(row.observed_at),
        "released_at": _iso(row.released_at),
        "temporal_availability_basis": row.temporal_availability_basis,
        "revision_number": row.revision_number,
        "ingested_at": _iso(row.ingested_at),
    }


class AnalyticsTimelineService:
    """Creates immutable computation batches and period-level result snapshots."""

    def __init__(self, db):
        self.db = db
        self.engine = IndicatorEngine()

    def recompute(
        self,
        *,
        workspace_id: int,
        requested_by_user_id: int | None,
        series_ids: list[str],
        indicator_code: str,
        calculation_scope: str = "LATEST",
        start_date: date | None = None,
        end_date: date | None = None,
        target_period: date | None = None,
        comparison_basis: str = "REGISTERED_METHOD_DEFAULT",
        idempotency_key: str | None = None,
    ) -> MarketEnvironmentAnalyticsBatch:
        if not series_ids:
            raise ValueError("Select at least one series.")
        if len(series_ids) > MAX_SERIES_PER_BATCH:
            raise ValueError(f"A computation batch can contain at most {MAX_SERIES_PER_BATCH} series.")
        if calculation_scope not in {"LATEST", "SINGLE_PERIOD", "DATE_RANGE", "FULL_HISTORY"}:
            raise ValueError("Unsupported calculation scope.")
        if comparison_basis != "REGISTERED_METHOD_DEFAULT":
            raise ValueError("Only the registered methodology comparison default is currently supported.")
        if calculation_scope == "SINGLE_PERIOD":
            if target_period is None:
                raise ValueError("A target period is required for Single Period scope.")
            start_date = None
            end_date = None
        elif calculation_scope == "DATE_RANGE":
            if start_date is None or end_date is None:
                raise ValueError("Both start and end dates are required for Date Range scope.")
            if start_date > end_date:
                raise ValueError("Start date must be on or before end date.")
            target_period = None
        else:
            # Latest and Full History are complete scopes; they do not accept
            # date bounds. Use Date Range when the target window is constrained.
            start_date = None
            end_date = None
            target_period = None

        method = get_method(indicator_code)
        unique_series_ids = list(dict.fromkeys(str(item) for item in series_ids))
        request_payload = {
            "series_ids": unique_series_ids,
            "indicator_code": method.code,
            "methodology_version": method.version,
            "calculation_scope": calculation_scope,
            "start_date": _iso(start_date),
            "end_date": _iso(end_date),
            "target_period": _iso(target_period),
            "comparison_basis": comparison_basis,
            "execution_engine_version": EXECUTION_ENGINE_VERSION,
        }
        request_hash = hashlib.sha256(
            json.dumps(request_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        if idempotency_key:
            existing_batch = self.db.execute(
                select(MarketEnvironmentAnalyticsBatch).where(
                    MarketEnvironmentAnalyticsBatch.workspace_id == workspace_id,
                    MarketEnvironmentAnalyticsBatch.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing_batch is not None:
                if existing_batch.request_hash != request_hash:
                    raise ValueError("This idempotency key was already used for a different analytics request.")
                return existing_batch

        batch = MarketEnvironmentAnalyticsBatch(
            id=str(uuid4()),
            workspace_id=workspace_id,
            requested_by_user_id=requested_by_user_id,
            scope_code=calculation_scope,
            indicator_code=method.code,
            methodology_version=method.version,
            execution_engine_version=EXECUTION_ENGINE_VERSION,
            start_date=start_date,
            end_date=end_date,
            target_period=target_period,
            comparison_basis=comparison_basis,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            status="RUNNING",
            selected_series_count=len(unique_series_ids),
            request_payload=request_payload,
            summary={},
        )
        self.db.add(batch)
        self.db.flush()

        sequence = 0
        periods_evaluated = 0
        outputs_computed = 0
        outputs_persisted = 0
        outputs_reused = 0
        outputs_skipped = 0
        input_observation_count = 0

        for series_id in unique_series_ids:
            series = self.db.get(MarketEnvironmentSeries, series_id)
            if series is None or not series.enabled:
                raise ValueError(f"Enabled series {series_id!r} was not found.")

            dataset = self.db.get(MarketEnvironmentDataset, series.dataset_id)
            source = self.db.get(MarketEnvironmentSource, dataset.source_id) if dataset else None

            observations = self.db.execute(
                select(MarketEnvironmentObservation)
                .where(
                    MarketEnvironmentObservation.series_id == series_id,
                    MarketEnvironmentObservation.is_current.is_(True),
                )
                .order_by(
                    MarketEnvironmentObservation.observation_period_start,
                    MarketEnvironmentObservation.id,
                )
                .limit(MAX_HISTORY_ROWS_PER_SERIES + 1)
            ).scalars().all()

            if len(observations) > MAX_HISTORY_ROWS_PER_SERIES:
                raise ValueError(
                    f"Series {series.series_code} has more than {MAX_HISTORY_ROWS_PER_SERIES} current observations. "
                    "Use a narrower date range to keep the computation batch bounded."
                )

            numeric_candidates = [
                row for row in observations
                if row.observation_period_start is not None
                and self.engine._numeric_value(row) is not None
            ]

            if calculation_scope == "LATEST":
                target_dates = [max((row.observation_period_start for row in numeric_candidates), default=None)]
                if target_dates == [None]:
                    target_dates = []
                calculated = self.engine.calculate_timeline(method.code, observations, target_period=target_dates[0]) if target_dates else self.engine.calculate_timeline(method.code, observations)
            elif calculation_scope == "SINGLE_PERIOD":
                calculated = self.engine.calculate_timeline(method.code, observations, target_period=target_period)
            elif calculation_scope == "DATE_RANGE":
                calculated = self.engine.calculate_timeline(method.code, observations, target_start=start_date, target_end=end_date)
            else:
                calculated = self.engine.calculate_timeline(method.code, observations)

            if sequence + len(calculated) > MAX_OUTPUT_ROWS_PER_BATCH:
                raise ValueError(
                    f"The requested scope would exceed the {MAX_OUTPUT_ROWS_PER_BATCH:,} result limit. "
                    "Select fewer series or a narrower date range."
                )

            # The first record can be a scope-level diagnostic when no target
            # period is available. Every real target period gets an immutable row.
            periods_evaluated += sum(1 for item in calculated if item.get("period_start") is not None)
            input_observation_count += len(observations)

            observation_by_id = {int(row.id): row for row in observations}
            for item in calculated:
                sequence += 1
                input_ids = [int(value) for value in item.get("inputs", [])]
                input_rows = [observation_by_id[value] for value in input_ids if value in observation_by_id]
                input_snapshot = [_input_snapshot(row) for row in input_rows]
                input_snapshot_hash = hashlib.sha256(
                    json.dumps(input_snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                input_temporal_bases = sorted({
                    str(row.temporal_availability_basis)
                    for row in input_rows if row.temporal_availability_basis
                })
                release_count = sum(1 for row in input_rows if row.released_at is not None)
                vintage_count = sum(1 for row in input_rows if row.vintage_date is not None)
                unit = "%" if method.unit_rule == "PERCENT" else series.native_unit

                metadata = {
                    "methodology_name": method.name,
                    "methodology_description": method.description,
                    "methodology_formula": method.formula,
                    "methodology_version": method.version,
                    "execution_engine_version": EXECUTION_ENGINE_VERSION,
                    "calculation_scope": calculation_scope,
                    "calculation_basis": "CURRENT_CANONICAL_HISTORY",
                    "comparison_basis": comparison_basis,
                    "comparison_period_start": _iso(item.get("comparison_period_start")),
                    "directional_interpretation": "NOT_ASSESSED",
                    "arithmetic_change_sign": item.get("change_sign", "NOT_APPLICABLE"),
                    "input_temporal_availability_bases": input_temporal_bases,
                    "input_source_release_timestamp_count": release_count,
                    "input_source_vintage_count": vintage_count,
                    "point_in_time_eligibility": "NOT_ASSESSED",
                    "point_in_time_limitation": (
                        "The calculation uses current canonical observations. It does not reconstruct "
                        "the exact information set publicly available at the historical decision time."
                    ),
                    "batch_id": batch.id,
                    "input_snapshot": input_snapshot,
                    "input_snapshot_hash": input_snapshot_hash,
                    "input_observation_count": len(input_snapshot),
                }

                indicator_id = None
                persisted_new = False
                if item.get("status") == "COMPUTED":
                    # Preserve the v1.1 canonical input fingerprint contract so
                    # historical timeline runs reuse already-persisted outputs
                    # when method, target period and exact input IDs are identical.
                    fingerprint_payload = {
                        "series_id": series_id,
                        "indicator": method.code,
                        "methodology": method.version,
                        "inputs": input_ids,
                    }
                    fingerprint = hashlib.sha256(
                        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ).hexdigest()
                    existing = self.db.execute(
                        select(MarketEnvironmentIndicator).where(
                            MarketEnvironmentIndicator.series_id == series_id,
                            MarketEnvironmentIndicator.indicator_code == method.code,
                            MarketEnvironmentIndicator.methodology_version == method.version,
                            MarketEnvironmentIndicator.observation_period_start == item["period_start"],
                            MarketEnvironmentIndicator.input_fingerprint == fingerprint,
                        )
                    ).scalar_one_or_none()

                    if existing is None:
                        latest_input = input_rows[-1] if input_rows else None
                        stored = MarketEnvironmentIndicator(
                            series_id=series.id,
                            dimension_code=series.dimension_code,
                            indicator_code=method.code,
                            methodology_version=method.version,
                            observation_period_start=item["period_start"],
                            vintage_date=latest_input.vintage_date if latest_input else None,
                            indicator_value=item["value"],
                            unit=unit,
                            direction="NOT_ASSESSED",
                            result_status="COMPUTED",
                            input_observation_ids=input_ids,
                            input_fingerprint=fingerprint,
                            methodology_metadata=metadata,
                        )
                        self.db.add(stored)
                        self.db.flush()
                        indicator_id = stored.id
                        persisted_new = True
                        outputs_persisted += 1
                    else:
                        indicator_id = existing.id
                        outputs_reused += 1
                    outputs_computed += 1
                else:
                    outputs_skipped += 1

                result_row = MarketEnvironmentAnalyticsResult(
                    batch_id=batch.id,
                    batch_sequence=sequence,
                    series_id=series_id,
                    indicator_id=indicator_id,
                    observation_period_start=item.get("period_start"),
                    comparison_period_start=item.get("comparison_period_start"),
                    indicator_value=item.get("value"),
                    unit=unit,
                    result_status=item.get("status", "NOT_COMPUTED"),
                    reason_code=item.get("reason_code"),
                    explanation=item.get("explanation"),
                    direction="NOT_ASSESSED",
                    change_sign=item.get("change_sign", "NOT_APPLICABLE"),
                    input_observation_ids=input_ids,
                    input_snapshot=input_snapshot,
                    methodology_metadata=metadata,
                    persisted_new=persisted_new,
                )
                self.db.add(result_row)

        batch.periods_evaluated = periods_evaluated
        batch.outputs_computed = outputs_computed
        batch.outputs_persisted = outputs_persisted
        batch.outputs_reused = outputs_reused
        batch.outputs_skipped = outputs_skipped
        batch.input_observation_count = input_observation_count
        batch.status = "COMPLETED" if outputs_skipped == 0 else "COMPLETED_WITH_SKIPS"
        batch.completed_at = datetime.now(timezone.utc)
        batch.summary = {
            "selected_series_count": len(unique_series_ids),
            "periods_evaluated": periods_evaluated,
            "outputs_computed": outputs_computed,
            "outputs_persisted": outputs_persisted,
            "outputs_reused": outputs_reused,
            "outputs_skipped": outputs_skipped,
            "input_observation_count": input_observation_count,
            "point_in_time_eligibility": "NOT_ASSESSED",
            "calculation_basis": "CURRENT_CANONICAL_HISTORY",
        }
        self.db.flush()
        return batch
