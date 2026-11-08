from decimal import Decimal

class UnitNormalizationError(ValueError): pass

# Conversions are explicit and dimensionally safe. No implicit FX conversion is performed.
CONVERSIONS = {
    ("PERCENT", "BASIS_POINTS"): Decimal("100"),
    ("BASIS_POINTS", "PERCENT"): Decimal("0.01"),
}

def convert_unit(value: Decimal, source_unit: str, target_unit: str) -> Decimal:
    if source_unit == target_unit: return value
    factor=CONVERSIONS.get((source_unit.upper(),target_unit.upper()))
    if factor is None: raise UnitNormalizationError(f"No approved conversion from {source_unit} to {target_unit}.")
    return value*factor
