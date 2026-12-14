from collections import defaultdict


class DimensionEngine:
    """Produce evidence coverage states, not directional market assessments."""

    def build_dimension_payload(self, dimensions, series_rows, observations_by_series):
        grouped = defaultdict(list)
        for series in series_rows:
            grouped[series.dimension_code].append(series)

        output = []
        for dimension in dimensions:
            expected = grouped.get(dimension.dimension_code, [])
            observed = sum(
                1 for series in expected if observations_by_series.get(series.id)
            )

            # Observation presence is a coverage fact, not a freshness assessment.
            # A frequency-aware calculation requires configured update intervals
            # and an approved methodology; neither exists in this foundation.
            freshness = "NOT_ASSESSED"
            state = (
                "NOT_ESTABLISHED"
                if observed == 0
                else "OBSERVED"
                if observed == len(expected)
                else "PARTIAL_COVERAGE"
            )
            output.append(
                {
                    "dimension_code": dimension.dimension_code,
                    "state_label": state,
                    "directional_state": "NOT_ASSESSED",
                    "confidence_band": "NOT_ESTABLISHED",
                    "series_observed": observed,
                    "series_expected": len(expected),
                    "freshness_status": freshness,
                    "coherence_status": "NOT_ASSESSED",
                }
            )
        return output
