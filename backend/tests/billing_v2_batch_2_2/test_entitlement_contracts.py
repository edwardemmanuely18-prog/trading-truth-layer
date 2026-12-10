from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.entitlements_v2.contracts import (
    EntitlementIntegrityError,
    as_decimal,
    canonical_json_bytes,
    sha256_json,
    validate_typed_value,
)


def test_canonical_json_hash_is_key_order_independent():
    left = {"b": 2, "a": {"y": 1, "x": 0}}
    right = {"a": {"x": 0, "y": 1}, "b": 2}
    assert canonical_json_bytes(left) == canonical_json_bytes(right)
    assert sha256_json(left) == sha256_json(right)


@pytest.mark.parametrize("value, expected", [(True, True), (False, True), (1, False), ("true", False)])
def test_boolean_entitlement_type_is_strict(value, expected):
    assert validate_typed_value(value, "boolean") is expected


@pytest.mark.parametrize("value, expected", [(0, True), (4, True), (-1, False), (True, False), (1.5, False)])
def test_integer_entitlement_type_is_strict(value, expected):
    assert validate_typed_value(value, "integer") is expected


def test_decimal_validation_rejects_bool_nan_and_infinity():
    assert as_decimal("1.250", field="quota") == Decimal("1.250")
    for invalid in (True, None, "NaN", "Infinity", "-1"):
        with pytest.raises(EntitlementIntegrityError):
            as_decimal(invalid, field="quota")
