from datetime import datetime, timezone
from uuid import uuid4
from app.services.market_environment.analytics.dimension_engine import DimensionEngine
from app.services.market_environment.analytics.coherence_engine import CoherenceEngine
from app.services.market_environment.analytics.divergence_engine import DivergenceEngine

class EnvironmentStateEngine:
    VERSION="ME-STATE-1.0"
    def __init__(self): self.dimensions=DimensionEngine(); self.coherence=CoherenceEngine(); self.divergence=DivergenceEngine()
    def evaluate(self, dimensions, series_rows, observations_by_series, *, scope_code="GLOBAL", as_of_date=None):
        payload=self.dimensions.build_dimension_payload(dimensions,series_rows,observations_by_series)
        return {"scope_code":scope_code,"as_of_date":as_of_date,"methodology_version":self.VERSION,"dimensions":payload,
            "coherence":self.coherence.assess(payload),"divergence":self.divergence.detect(payload),"generated_at":datetime.now(timezone.utc).isoformat(),"universal_score":None}
