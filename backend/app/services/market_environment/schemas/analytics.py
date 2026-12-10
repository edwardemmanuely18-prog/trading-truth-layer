from datetime import date
from typing import Literal
from pydantic import BaseModel, Field


CalculationScope = Literal["LATEST", "SINGLE_PERIOD", "DATE_RANGE", "FULL_HISTORY"]


class IndicatorRecomputeRequest(BaseModel):
    series_ids: list[str] = Field(min_length=1, max_length=100)
    indicator_code: str = "LEVEL"
    calculation_scope: CalculationScope = "LATEST"
    start_date: date | None = None
    end_date: date | None = None
    target_period: date | None = None
    comparison_basis: Literal["REGISTERED_METHOD_DEFAULT"] = "REGISTERED_METHOD_DEFAULT"
    idempotency_key: str | None = Field(default=None, max_length=100)


class IndicatorRead(BaseModel):
    id: int
    series_id: str
    dimension_code: str
    indicator_code: str
    methodology_version: str
    observation_period_start: date
    indicator_value: str | None
    unit: str | None
    direction: str
    result_status: str
    input_observation_ids: list[int]
