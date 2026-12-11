from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:_./-]{0,255}$")
_POSITIVE_INTEGER_PATTERN = re.compile(r"^[0-9]+$")
_MAX_BIGINT = 9_223_372_036_854_775_807


class ContractValidationError(ValueError):
    """Raised when an IIS contract identifier or canonical reference is invalid."""


def validate_opaque_id(value: Any, field_name: str) -> str:
    if value is None:
        raise ContractValidationError(f"{field_name} is required")
    normalized = str(value).strip()
    if not normalized or not _ID_PATTERN.fullmatch(normalized):
        raise ContractValidationError(f"{field_name} is not a valid opaque identifier")
    return normalized


def validate_positive_integer(
    value: Any,
    field_name: str,
    *,
    optional: bool = False,
    maximum: int = _MAX_BIGINT,
) -> int | None:
    if value is None and optional:
        return None
    if isinstance(value, bool):
        raise ContractValidationError(f"{field_name} must be a positive integer")
    if isinstance(value, int):
        normalized = value
    elif isinstance(value, str) and _POSITIVE_INTEGER_PATTERN.fullmatch(value.strip()):
        normalized = int(value.strip())
    else:
        raise ContractValidationError(f"{field_name} must be a positive integer")
    if normalized <= 0 or normalized > maximum:
        raise ContractValidationError(f"{field_name} must be between 1 and {maximum}")
    return normalized


@dataclass(frozen=True, slots=True)
class CanonicalReference:
    """Reference to a canonical object owned by another TTL domain.

    IIS stores this reference and its investigative relationship; it does not
    copy or become the source-of-truth owner of the referenced object.
    """

    domain: str
    object_type: str
    canonical_id: str
    version: str | None = None
    snapshot_id: str | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "CanonicalReference":
        if not isinstance(value, dict):
            raise ContractValidationError("canonical reference must be an object")
        domain = validate_opaque_id(value.get("domain"), "canonical_reference.domain").upper()
        object_type = validate_opaque_id(value.get("object_type"), "canonical_reference.object_type").upper()
        canonical_id = validate_opaque_id(value.get("canonical_id"), "canonical_reference.canonical_id")
        version = value.get("version")
        snapshot_id = value.get("snapshot_id")
        return cls(
            domain=domain,
            object_type=object_type,
            canonical_id=canonical_id,
            version=validate_opaque_id(version, "canonical_reference.version") if version is not None else None,
            snapshot_id=validate_opaque_id(snapshot_id, "canonical_reference.snapshot_id") if snapshot_id is not None else None,
        )

    def as_dict(self) -> dict[str, str | None]:
        return {
            "domain": self.domain,
            "object_type": self.object_type,
            "canonical_id": self.canonical_id,
            "version": self.version,
            "snapshot_id": self.snapshot_id,
        }
