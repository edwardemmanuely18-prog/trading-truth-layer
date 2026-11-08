from dataclasses import dataclass


@dataclass(frozen=True)
class IndicatorMethod:
    code: str
    version: str
    minimum_points: int
    name: str
    description: str
    formula: str
    unit_rule: str
    input_requirements: str


METHODS = {
    "LEVEL": IndicatorMethod(
        "LEVEL", "ME-LEVEL-1.1", 1, "Observed level",
        "Returns the value of each target observation period without transformation; Latest scope returns the latest eligible period.",
        "Xₜ", "PRESERVE_NATIVE",
        "At least one current observation with a numeric normalized or raw value.",
    ),
    "ABSOLUTE_CHANGE": IndicatorMethod(
        "ABSOLUTE_CHANGE", "ME-CHANGE-1.1", 2, "Absolute change",
        "Subtracts the immediately preceding eligible observation from each target period. The observations need not be adjacent calendar periods.",
        "Xₜ − Xₜ₋₁", "PRESERVE_NATIVE",
        "At least two current observations with numeric values.",
    ),
    "PERCENT_CHANGE": IndicatorMethod(
        "PERCENT_CHANGE", "ME-PCT-CHANGE-1.1", 2, "Percentage change",
        "Calculates the percentage change from the immediately preceding eligible observation. A non-positive baseline is rejected by this methodology.",
        "((Xₜ − Xₜ₋₁) / Xₜ₋₁) × 100", "PERCENT",
        "At least two current observations and a strictly positive prior value.",
    ),
    "YEAR_OVER_YEAR": IndicatorMethod(
        "YEAR_OVER_YEAR", "ME-YOY-1.1", 2, "Year-over-year change",
        "For each target period, compares the observation with the nearest eligible earlier observation on or before its one-year calendar comparison date.",
        "((Xₜ − Xₜ₋₁ᵧ) / Xₜ₋₁ᵧ) × 100", "PERCENT",
        "A latest observation and a numeric comparison observation on or before its one-year calendar comparison date; prior value must be positive.",
    ),
}


def get_method(code: str) -> IndicatorMethod:
    try:
        return METHODS[code.strip().upper()]
    except (KeyError, AttributeError) as exc:
        raise ValueError(f"No approved indicator methodology registered for {code!r}.") from exc
