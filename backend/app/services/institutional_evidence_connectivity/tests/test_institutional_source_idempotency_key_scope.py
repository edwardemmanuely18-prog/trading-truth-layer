import pytest

from institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    _derive_source_page_idempotency_key,
)


def _key(requirement_id="req-risk", page_number=1, cursor=None):
    return _derive_source_page_idempotency_key(
        request_idempotency_key="iec-general-same-parent-key",
        requirement_id=requirement_id,
        page_number=page_number,
        cursor=cursor,
    )


def test_same_parent_key_different_requirements_do_not_collide():
    risk = _key("source-native-risk-position-v1")
    trading = _key("source-native-trading-activity-v1")
    assert risk != trading
    assert risk.startswith("iec-page:") and trading.startswith("iec-page:")


def test_same_requirement_page_and_cursor_are_idempotent():
    assert _key("source-native-risk-position-v1") == _key("source-native-risk-position-v1")


def test_each_page_cursor_has_a_distinct_key():
    first = _key("source-native-risk-position-v1", 1, None)
    second = _key("source-native-risk-position-v1", 2, "opaque-cursor-2")
    assert first != second


def test_same_page_different_cursor_is_distinct():
    first = _key("source-native-risk-position-v1", 2, "opaque-cursor-A")
    second = _key("source-native-risk-position-v1", 2, "opaque-cursor-B")
    assert first != second


@pytest.mark.parametrize("kwargs", [
    {"request_idempotency_key": "", "requirement_id": "req", "page_number": 1, "cursor": None},
    {"request_idempotency_key": "key", "requirement_id": "", "page_number": 1, "cursor": None},
    {"request_idempotency_key": "key", "requirement_id": "req", "page_number": 0, "cursor": None},
    {"request_idempotency_key": "key", "requirement_id": "req", "page_number": True, "cursor": None},
])
def test_invalid_page_key_inputs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        _derive_source_page_idempotency_key(**kwargs)
