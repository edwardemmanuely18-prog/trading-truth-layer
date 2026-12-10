"""Canonical source-environment classification and route-scope contract.

Source deployment environment is distinct from broker account environment and
is an eligibility boundary for institutional source routes only.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

from app.services.source_environment import (
    SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION,
    SOURCE_ENVIRONMENT_VALUES,
    normalize_source_environment,
    normalize_source_environment_scope,
)


class SourceEnvironmentMode(str, Enum):
    INCLUDE = "INCLUDE"
    EXCLUDE = "EXCLUDE"


@dataclass(frozen=True, slots=True)
class SourceEnvironmentScope:
    """Canonical claim-derived source-environment boundary for route selection.

    A missing boundary is represented by ``None`` on EvidenceAcquisitionRequest,
    not by a permissive instance of this class. Unknown environments fail closed
    whenever a boundary is present unless INCLUDE explicitly names UNKNOWN.
    """

    mode: SourceEnvironmentMode
    values: tuple[str, ...]
    classification_version: str = SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION

    def __post_init__(self) -> None:
        mode = self.mode
        if not isinstance(mode, SourceEnvironmentMode):
            try:
                mode = SourceEnvironmentMode(str(getattr(mode, "value", mode)).upper())
            except ValueError as exc:
                raise ValueError("source-environment route scope mode must be INCLUDE or EXCLUDE") from exc
            object.__setattr__(self, "mode", mode)
        if not self.values:
            raise ValueError("source-environment route scope requires at least one canonical value")
        normalized = tuple(normalize_source_environment_scope(value) for value in self.values)
        if len(set(normalized)) != len(normalized):
            raise ValueError("source-environment route scope has duplicate canonical values")
        object.__setattr__(self, "values", normalized)
        if self.classification_version != SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION:
            raise ValueError("unsupported source-environment classification version")

    def allows(self, raw_environment: Any) -> bool:
        environment, _label = normalize_source_environment(raw_environment)
        if environment == "UNKNOWN":
            # UNKNOWN is permitted only by an explicit INCLUDE boundary.
            return self.mode is SourceEnvironmentMode.INCLUDE and "UNKNOWN" in self.values
        if self.mode is SourceEnvironmentMode.INCLUDE:
            return environment in self.values
        return environment not in self.values

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "values": list(self.values),
            "classification_version": self.classification_version,
        }


def source_environment_scope_from_claim_scope(claim_scope: Any) -> SourceEnvironmentScope | None:
    """Translate an already-resolved canonical ClaimScope into the IEC route contract.

    This function intentionally accepts a resolved server-side ClaimScope object
    or its canonical serialized shape. It must not be called with an arbitrary
    user-supplied scope as a substitute for UCS resolution.
    """
    if isinstance(claim_scope, Mapping):
        boundaries = claim_scope.get("boundaries", ()) or ()
    else:
        boundaries = getattr(claim_scope, "boundaries", ()) or ()

    matches = []
    for boundary in boundaries:
        if isinstance(boundary, Mapping):
            boundary_type = boundary.get("boundary_type")
            mode = boundary.get("mode", "INCLUDE")
            values = boundary.get("values", ()) or ()
        else:
            boundary_type = getattr(boundary, "boundary_type", None)
            mode = getattr(boundary, "mode", "INCLUDE")
            values = getattr(boundary, "values", ()) or ()
        boundary_type = str(getattr(boundary_type, "value", boundary_type)).upper()
        if boundary_type == "SOURCE_ENVIRONMENT":
            matches.append((mode, values))

    if len(matches) > 1:
        raise ValueError("Canonical claim scope contains multiple SOURCE_ENVIRONMENT boundaries")
    if not matches:
        return None
    mode, values = matches[0]
    return SourceEnvironmentScope(
        mode=SourceEnvironmentMode(str(getattr(mode, "value", mode)).upper()),
        values=tuple(str(value) for value in values),
    )


def source_node_is_institutional(source: Any) -> bool:
    metadata = getattr(source, "metadata", None) or {}
    source_kind = str(metadata.get("source_kind", "")).upper()
    category = str(getattr(source, "source_category", "")).upper()
    return source_kind == "INSTITUTIONAL_SYSTEM" or category.startswith("INSTITUTIONAL_")


def source_node_environment(source: Any) -> tuple[str, str | None]:
    """Get institutional deployment environment without reading broker account env."""
    metadata = getattr(source, "metadata", None) or {}
    raw = metadata.get("institutional_source_environment")
    label = metadata.get("institutional_source_environment_label")
    if raw is None and source_node_is_institutional(source):
        # Older institutional nodes used the unqualified `environment` metadata
        # field. We only consult it after positively identifying an institutional
        # source; never fall back to account_environment or broker account data.
        raw = metadata.get("environment")
    canonical, original_label = normalize_source_environment(raw, label=label)
    return canonical, original_label


__all__ = [
    "SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION",
    "SOURCE_ENVIRONMENT_VALUES",
    "SourceEnvironmentMode",
    "SourceEnvironmentScope",
    "normalize_source_environment",
    "normalize_source_environment_scope",
    "source_environment_scope_from_claim_scope",
    "source_node_environment",
    "source_node_is_institutional",
]
