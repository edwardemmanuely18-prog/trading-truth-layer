from datetime import date, datetime
from pydantic import BaseModel
from typing import Any

class EnvironmentStateRead(BaseModel):
    id: str
    scope_code: str
    as_of_date: date
    dimension_code: str
    state_label: str
    directional_state: str
    confidence_band: str
    series_observed: int
    series_expected: int
    freshness_status: str
    coherence_status: str
    methodology_version: str
    lineage: dict[str, Any]
    generated_at: datetime
