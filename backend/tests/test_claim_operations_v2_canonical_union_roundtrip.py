from dataclasses import dataclass

from app.services.claim_operations_v2.claim_service import _json_to_type


@dataclass(frozen=True)
class _NestedPayload:
    label: str


@dataclass(frozen=True)
class _OuterPayload:
    nested: _NestedPayload | None


def test_json_to_type_reconstructs_pep604_optional_dataclass():
    restored = _json_to_type(
        {"nested": {"label": "canonical"}},
        _OuterPayload,
    )

    assert isinstance(restored, _OuterPayload)
    assert isinstance(restored.nested, _NestedPayload)
    assert restored.nested.label == "canonical"


def test_json_to_type_preserves_none_for_pep604_optional_dataclass():
    restored = _json_to_type(
        {"nested": None},
        _OuterPayload,
    )

    assert isinstance(restored, _OuterPayload)
    assert restored.nested is None
