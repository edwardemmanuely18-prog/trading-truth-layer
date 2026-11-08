from __future__ import annotations

import hashlib
import json
from sqlalchemy import select

from app.services.market_environment.models import (
    MarketEnvironmentSeries,
    MarketEnvironmentDataset,
    MarketEnvironmentSource,
    MarketEnvironmentObservation,
    MarketEnvironmentIndicator,
)
from app.services.market_environment.analytics.indicator_engine import IndicatorEngine
from app.services.market_environment.analytics.methodology_registry import get_method


class IndicatorAnalyticsService:
    def __init__(self, db):
        self.db = db
        self.engine = IndicatorEngine()

    def recompute(self, *, series_ids: list[str], indicator_code: str):
        if not series_ids:
            raise ValueError("At least one series_id is required.")
        if len(series_ids) > 100:
            raise ValueError("At most 100 series can be recalculated in one request.")

        method = get_method(indicator_code)
        method_code = method.code
        unique_series_ids = list(dict.fromkeys(series_ids))
        results = []

        for series_id in unique_series_ids:
            series = self.db.get(MarketEnvironmentSeries, series_id)
            if series is None or not series.enabled:
                raise ValueError(f"Enabled series {series_id!r} was not found.")

            dataset = self.db.get(MarketEnvironmentDataset, series.dataset_id)
            source = self.db.get(MarketEnvironmentSource, dataset.source_id) if dataset else None
            rows = self.db.execute(
                select(MarketEnvironmentObservation)
                .where(
                    MarketEnvironmentObservation.series_id == series_id,
                    MarketEnvironmentObservation.is_current.is_(True),
                )
                .order_by(
                    MarketEnvironmentObservation.observation_period_start,
                    MarketEnvironmentObservation.id,
                )
            ).scalars().all()

            result = self.engine.calculate(method_code, rows)
            input_ids = set(result.get("inputs", []))
            input_rows = [row for row in rows if row.id in input_ids]
            result.update({
                "input_temporal_availability_bases": sorted({str(row.temporal_availability_basis) for row in input_rows if row.temporal_availability_basis}),
                "input_source_release_timestamp_count": sum(1 for row in input_rows if row.released_at is not None),
                "input_source_vintage_count": sum(1 for row in input_rows if row.vintage_date is not None),
                "point_in_time_eligibility": "NOT_ASSESSED_BY_INDICATOR_ENGINE",
                "calculation_basis": "CURRENT_CANONICAL_OBSERVATIONS",
            })
            result.update({
                "series_id": series_id,
                "series_code": series.series_code,
                "series_name": series.series_name,
                "dimension_code": series.dimension_code,
                "provider_code": source.source_code if source else None,
                "provider_name": source.source_name if source else None,
                "dataset_code": dataset.dataset_code if dataset else None,
                "dataset_name": dataset.dataset_name if dataset else None,
                "unit": ("%" if method.unit_rule == "PERCENT" else series.native_unit),
                "indicator_code": method_code,
                "methodology_name": method.name,
                "methodology_version": method.version,
                "methodology_formula": method.formula,
            })

            if result.get("status") == "COMPUTED":
                latest_input = next((row for row in rows if row.id == result["inputs"][-1]), None)
                vintage_date = latest_input.vintage_date if latest_input is not None else None
                fingerprint_payload = {
                    "series_id": series_id,
                    "indicator": method_code,
                    "methodology": method.version,
                    "inputs": result["inputs"],
                }
                fingerprint = hashlib.sha256(
                    json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                existing = self.db.execute(
                    select(MarketEnvironmentIndicator).where(
                        MarketEnvironmentIndicator.series_id == series_id,
                        MarketEnvironmentIndicator.indicator_code == method_code,
                        MarketEnvironmentIndicator.methodology_version == method.version,
                        MarketEnvironmentIndicator.observation_period_start == result["period_start"],
                        MarketEnvironmentIndicator.input_fingerprint == fingerprint,
                    )
                ).scalar_one_or_none()

                if existing is None:
                    metadata = {
                        "methodology_name": method.name,
                        "description": method.description,
                        "formula": method.formula,
                        "unit_rule": method.unit_rule,
                        "change_sign": result.get("change_sign"),
                        "comparison_period_start": str(result["comparison_period_start"]) if result.get("comparison_period_start") else None,
                        "calculation_basis": "CURRENT_CANONICAL_OBSERVATIONS",
                        "directional_interpretation": "NOT_ASSESSED",
                        "input_temporal_availability_bases": result.get("input_temporal_availability_bases", []),
                        "input_source_release_timestamp_count": result.get("input_source_release_timestamp_count", 0),
                        "input_source_vintage_count": result.get("input_source_vintage_count", 0),
                        "point_in_time_eligibility": "NOT_ASSESSED_BY_INDICATOR_ENGINE",
                    }
                    stored = MarketEnvironmentIndicator(
                        series_id=series.id,
                        dimension_code=series.dimension_code,
                        indicator_code=method_code,
                        methodology_version=method.version,
                        observation_period_start=result["period_start"],
                        vintage_date=vintage_date,
                        indicator_value=result["value"],
                        unit=result["unit"],
                        direction="NOT_ASSESSED",
                        result_status=result["status"],
                        input_observation_ids=result["inputs"],
                        input_fingerprint=fingerprint,
                        methodology_metadata=metadata,
                    )
                    self.db.add(stored)
                    result["persisted"] = True
                else:
                    result["persisted"] = False
                    result["persisted_indicator_id"] = existing.id
            else:
                result["persisted"] = False

            results.append(result)

        self.db.commit()
        return {
            "indicator_code": method_code,
            "methodology_name": method.name,
            "methodology_version": method.version,
            "methodology_description": method.description,
            "methodology_formula": method.formula,
            "results": results,
        }
