from __future__ import annotations

from .identifiers import CanonicalReference, ContractValidationError


def normalize_canonical_references(values):
    if values is None:
        return []
    if not isinstance(values, list):
        raise ContractValidationError("canonical references must be a list")
    return [CanonicalReference.from_mapping(item).as_dict() for item in values]


__all__ = ["CanonicalReference", "ContractValidationError", "normalize_canonical_references"]
