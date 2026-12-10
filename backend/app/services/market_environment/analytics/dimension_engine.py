from collections import defaultdict

class DimensionEngine:
    """Produces evidence coverage states, not a cross-dimensional score or directional market call."""
    def build_dimension_payload(self, dimensions, series_rows, observations_by_series):
        grouped=defaultdict(list)
        for series in series_rows: grouped[series.dimension_code].append(series)
        output=[]
        for dimension in dimensions:
            expected=grouped.get(dimension.dimension_code,[])
            observed=sum(1 for s in expected if observations_by_series.get(s.id))
            freshness="NOT_ESTABLISHED" if not expected or observed==0 else "OBSERVED"
            state="NOT_ESTABLISHED" if observed==0 else "OBSERVED" if observed==len(expected) else "PARTIAL_COVERAGE"
            output.append({"dimension_code":dimension.dimension_code,"state_label":state,"directional_state":"NOT_ASSESSED",
                "confidence_band":"NOT_ESTABLISHED","series_observed":observed,"series_expected":len(expected),
                "freshness_status":freshness,"coherence_status":"NOT_ASSESSED"})
        return output
