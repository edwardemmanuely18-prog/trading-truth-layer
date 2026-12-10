"""Regression tests for CNS downstream evidence field access."""

from types import SimpleNamespace

import pytest

from app.services.currency_v2.downstream import _MISSING, _value


def test_value_reads_mapping_field_before_metadata_fallback():
    item = {
        "amount": "125.50",
        "metadata": {"amount": "999.00", "currency": "USD"},
    }

    assert _value(item, "amount") == "125.50"
    assert _value(item, "currency") == "USD"


def test_value_reads_object_attribute_and_metadata_fallback():
    item = SimpleNamespace(
        amount="125.50",
        metadata={"currency": "USD"},
    )

    assert _value(item, "amount") == "125.50"
    assert _value(item, "currency") == "USD"


def test_value_returns_explicit_missing_sentinel_for_absent_field():
    item = {"evidence_id": "E-1", "metadata": {}}

    assert _value(item, "amount", default=_MISSING) is _MISSING


def test_value_returns_caller_supplied_default_for_absent_field():
    default = object()
    item = SimpleNamespace(evidence_id="E-1")

    assert _value(item, "currency", default=default) is default


def test_value_rejects_non_string_field_names_with_actionable_error():
    item = {"evidence_id": "E-1"}

    with pytest.raises(TypeError, match="field names must be strings"):
        _value(item, "amount", object())
