from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .methodology_registry import get_method


class IndicatorEngine:
    """Deterministic transformations over current canonical observations.

    Arithmetic change sign is descriptive. Directional interpretation is never
    inferred from the sign of a level or a transformation result.
    """

    @staticmethod
    def _numeric_value(row: Any) -> Decimal | None:
        raw = getattr(row, "normalized_value", None)
        if raw is None:
            raw = getattr(row, "raw_value", None)
        if raw is None:
            return None
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError):
            return None
        return value if value.is_finite() else None

    @staticmethod
    def _change_sign(value: Decimal) -> str:
        if value > 0:
            return "INCREASED"
        if value < 0:
            return "DECREASED"
        return "UNCHANGED"

    @staticmethod
    def _base_result(method: Any, available_points: int) -> dict[str, Any]:
        return {
            "value": None,
            "status": "NOT_COMPUTED",
            "direction": "NOT_ASSESSED",
            "change_sign": "NOT_APPLICABLE",
            "inputs": [],
            "period_start": None,
            "comparison_period_start": None,
            "methodology_version": method.version,
            "methodology_description": method.description,
            "methodology_formula": method.formula,
            "minimum_points": method.minimum_points,
            "available_points": available_points,
            "reason_code": None,
            "explanation": None,
        }

    def calculate(self, method_code: str, observations: list[Any]) -> dict[str, Any]:
        method = get_method(method_code)
        usable: list[tuple[Any, Decimal]] = []
        ignored_invalid_values = 0

        for row in observations:
            value = self._numeric_value(row)
            if value is None or getattr(row, "observation_period_start", None) is None:
                ignored_invalid_values += 1
                continue
            usable.append((row, value))

        # Stable ID tie-breaker makes selection deterministic where periods tie.
        usable.sort(key=lambda pair: (pair[0].observation_period_start, int(getattr(pair[0], "id", 0) or 0)))
        rows = [pair[0] for pair in usable]
        values = [pair[1] for pair in usable]
        result = self._base_result(method, len(rows))
        result["ignored_invalid_value_count"] = ignored_invalid_values

        if not rows:
            result.update({
                "status": "NO_ELIGIBLE_OBSERVATIONS",
                "reason_code": "NO_CURRENT_NUMERIC_OBSERVATIONS",
                "explanation": "No current canonical observations with a usable numeric value are available for this series.",
            })
            return result

        if len(rows) < method.minimum_points:
            result.update({
                "status": "INSUFFICIENT_HISTORY",
                "reason_code": "MINIMUM_OBSERVATION_COUNT_NOT_MET",
                "explanation": f"This method requires {method.minimum_points} eligible observation(s); {len(rows)} are currently available.",
            })
            return result

        latest = rows[-1]
        current = values[-1]
        result["period_start"] = latest.observation_period_start
        result["inputs"] = [latest.id]

        if method.code == "LEVEL":
            value = current
            change_sign = "NOT_APPLICABLE"

        elif method.code == "ABSOLUTE_CHANGE":
            prior = values[-2]
            value = current - prior
            result["inputs"] = [rows[-2].id, latest.id]
            result["comparison_period_start"] = rows[-2].observation_period_start
            change_sign = self._change_sign(value)

        elif method.code == "PERCENT_CHANGE":
            prior = values[-2]
            if prior <= 0:
                result.update({
                    "status": "UNDEFINED_NONPOSITIVE_BASE",
                    "reason_code": "PRIOR_VALUE_NOT_POSITIVE",
                    "explanation": "Percentage change is undefined under this registered method because the prior observation is not strictly positive.",
                    "inputs": [rows[-2].id, latest.id],
                    "comparison_period_start": rows[-2].observation_period_start,
                })
                return result
            value = (current - prior) / prior * Decimal("100")
            result["inputs"] = [rows[-2].id, latest.id]
            result["comparison_period_start"] = rows[-2].observation_period_start
            change_sign = self._change_sign(value)

        else:  # YEAR_OVER_YEAR
            observed = latest.observation_period_start
            try:
                target = date(observed.year - 1, observed.month, observed.day)
            except ValueError:
                # A leap-day observation compares at or before 28 February.
                target = date(observed.year - 1, observed.month, 28)
            prior_candidates = [
                (row, candidate_value)
                for row, candidate_value in usable[:-1]
                if row.observation_period_start <= target
            ]
            if not prior_candidates:
                result.update({
                    "status": "INSUFFICIENT_COMPARISON_HISTORY",
                    "reason_code": "NO_OBSERVATION_ON_OR_BEFORE_ONE_YEAR_TARGET",
                    "explanation": f"No eligible comparison observation exists on or before {target.isoformat()}.",
                })
                return result
            prior_row, prior_value = prior_candidates[-1]
            if prior_value <= 0:
                result.update({
                    "status": "UNDEFINED_NONPOSITIVE_BASE",
                    "reason_code": "COMPARISON_VALUE_NOT_POSITIVE",
                    "explanation": "Year-over-year change is undefined under this registered method because the comparison observation is not strictly positive.",
                    "inputs": [prior_row.id, latest.id],
                    "comparison_period_start": prior_row.observation_period_start,
                })
                return result
            value = (current - prior_value) / prior_value * Decimal("100")
            result["inputs"] = [prior_row.id, latest.id]
            result["comparison_period_start"] = prior_row.observation_period_start
            change_sign = self._change_sign(value)

        result.update({
            "value": value,
            "status": "COMPUTED",
            "direction": "NOT_ASSESSED",
            "change_sign": change_sign,
            "reason_code": None,
            "explanation": "Computed from current canonical observations. Directional or investment interpretation has not been assessed.",
        })
        return result

    def calculate_timeline(
        self,
        method_code: str,
        observations: list[Any],
        target_start: date | None = None,
        target_end: date | None = None,
        target_period: date | None = None,
    ) -> list[dict[str, Any]]:
        """Calculate one deterministic output for each eligible target period.

        Comparisons use the complete current-canonical history available to the
        calculation, including observations before a requested date-range start.
        This is retrospective current-canonical analysis, not point-in-time
        reconstruction. Source availability evidence is retained separately.
        """
        method = get_method(method_code)
        usable: list[tuple[Any, Decimal]] = []
        ignored_invalid_values = 0
        for row in observations:
            value = self._numeric_value(row)
            if value is None or getattr(row, "observation_period_start", None) is None:
                ignored_invalid_values += 1
                continue
            usable.append((row, value))

        usable.sort(
            key=lambda pair: (
                pair[0].observation_period_start,
                int(getattr(pair[0], "id", 0) or 0),
            )
        )

        # A canonical series should normally contain one current row per
        # period. If legacy data contains ties, use the highest ID consistently.
        period_rows: list[tuple[Any, Decimal]] = []
        for pair in usable:
            if period_rows and period_rows[-1][0].observation_period_start == pair[0].observation_period_start:
                period_rows[-1] = pair
            else:
                period_rows.append(pair)

        if target_period is not None:
            targets = [
                index for index, (row, _) in enumerate(period_rows)
                if row.observation_period_start == target_period
            ]
            if not targets:
                return [self._timeline_empty(
                    method,
                    target_period,
                    "NO_OBSERVATION_FOR_TARGET_PERIOD",
                    f"No current canonical numeric observation exists for {target_period.isoformat()}.",
                    ignored_invalid_values,
                )]
        else:
            targets = [
                index for index, (row, _) in enumerate(period_rows)
                if (target_start is None or row.observation_period_start >= target_start)
                and (target_end is None or row.observation_period_start <= target_end)
            ]

        if not period_rows:
            reason = "NO_CURRENT_NUMERIC_OBSERVATIONS"
            explanation = "No current canonical observations with usable numeric values are available for this series."
            return [self._timeline_empty(method, target_period, reason, explanation, ignored_invalid_values)]

        if not targets:
            return [self._timeline_empty(
                method,
                target_period,
                "NO_TARGET_OBSERVATIONS_IN_SCOPE",
                "No eligible observation periods fall within the selected calculation scope.",
                ignored_invalid_values,
            )]

        results: list[dict[str, Any]] = []
        for target_index in targets:
            current_row, current_value = period_rows[target_index]
            base = self._base_result(method, 1)
            base.update({
                "period_start": current_row.observation_period_start,
                "inputs": [current_row.id],
                "ignored_invalid_value_count": ignored_invalid_values,
                "available_points": 1,
            })

            comparison_row = None
            comparison_value = None
            value = None
            change_sign = "NOT_APPLICABLE"

            if method.code == "LEVEL":
                value = current_value

            elif method.code in {"ABSOLUTE_CHANGE", "PERCENT_CHANGE"}:
                if target_index == 0:
                    base.update({
                        "status": "INSUFFICIENT_HISTORY",
                        "reason_code": "NO_PRECEDING_ELIGIBLE_OBSERVATION",
                        "explanation": "This target period has no preceding eligible numeric observation in the current canonical history.",
                    })
                    results.append(base)
                    continue
                comparison_row, comparison_value = period_rows[target_index - 1]
                base["inputs"] = [comparison_row.id, current_row.id]
                base["comparison_period_start"] = comparison_row.observation_period_start
                base["available_points"] = 2
                if method.code == "ABSOLUTE_CHANGE":
                    value = current_value - comparison_value
                else:
                    if comparison_value <= 0:
                        base.update({
                            "status": "UNDEFINED_NONPOSITIVE_BASE",
                            "reason_code": "PRIOR_VALUE_NOT_POSITIVE",
                            "explanation": "Percentage change is undefined under this registered method because the prior observation is not strictly positive.",
                        })
                        results.append(base)
                        continue
                    value = (current_value - comparison_value) / comparison_value * Decimal("100")
                change_sign = self._change_sign(value)

            elif method.code == "YEAR_OVER_YEAR":
                observed = current_row.observation_period_start
                try:
                    target = date(observed.year - 1, observed.month, observed.day)
                except ValueError:
                    target = date(observed.year - 1, observed.month, 28)
                prior_candidates = [
                    pair for pair in period_rows[:target_index]
                    if pair[0].observation_period_start <= target
                ]
                if not prior_candidates:
                    base.update({
                        "status": "INSUFFICIENT_COMPARISON_HISTORY",
                        "reason_code": "NO_OBSERVATION_ON_OR_BEFORE_ONE_YEAR_TARGET",
                        "explanation": f"No eligible comparison observation exists on or before {target.isoformat()}.",
                    })
                    results.append(base)
                    continue
                comparison_row, comparison_value = prior_candidates[-1]
                base["inputs"] = [comparison_row.id, current_row.id]
                base["comparison_period_start"] = comparison_row.observation_period_start
                base["available_points"] = 2
                if comparison_value <= 0:
                    base.update({
                        "status": "UNDEFINED_NONPOSITIVE_BASE",
                        "reason_code": "COMPARISON_VALUE_NOT_POSITIVE",
                        "explanation": "Year-over-year change is undefined under this registered method because the comparison observation is not strictly positive.",
                    })
                    results.append(base)
                    continue
                value = (current_value - comparison_value) / comparison_value * Decimal("100")
                change_sign = self._change_sign(value)
            else:
                raise ValueError(f"Unsupported calculation method: {method.code}")

            base.update({
                "value": value,
                "status": "COMPUTED",
                "direction": "NOT_ASSESSED",
                "change_sign": change_sign,
                "reason_code": None,
                "explanation": (
                    "Calculated from the current canonical observation history. "
                    "The output is retrospective and does not establish historical point-in-time availability."
                ),
            })
            results.append(base)

        return results

    @staticmethod
    def _timeline_empty(
        method: Any,
        period: date | None,
        reason_code: str,
        explanation: str,
        ignored_invalid_values: int,
    ) -> dict[str, Any]:
        result = IndicatorEngine._base_result(method, 0)
        status_by_reason = {
            "NO_CURRENT_NUMERIC_OBSERVATIONS": "NO_ELIGIBLE_OBSERVATIONS",
            "NO_OBSERVATION_FOR_TARGET_PERIOD": "NO_OBSERVATION_FOR_TARGET_PERIOD",
            "NO_TARGET_OBSERVATIONS_IN_SCOPE": "NO_TARGET_OBSERVATIONS_IN_SCOPE",
        }
        result.update({
            "period_start": period,
            "status": status_by_reason.get(reason_code, "NOT_COMPUTED"),
            "reason_code": reason_code,
            "explanation": explanation,
            "ignored_invalid_value_count": ignored_invalid_values,
            "direction": "NOT_ASSESSED",
            "change_sign": "NOT_APPLICABLE",
        })
        return result

