"""Auditable acquisition-route contract."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import AcquisitionDispatchFamily, EXISTING_ACQUISITION_ENGINES, assert_no_secret_material, require_non_empty, require_utc_aware, utc_now
from .request import TimeScope


@dataclass(frozen=True, slots=True)
class AcquisitionRoute:
    route_id: str
    workspace_id: int
    institutional_profile_id: str
    request_id: str
    requirement_id: str
    source_node_id: str
    psc_id: str
    connection_id: str | None
    engine_name: str | None
    adapter_ref: str
    authorization_grant_ref: str
    capability_ref: str
    capability_evidence_basis: str
    selected_by_policy: str
    selection_explanation: tuple[str, ...]
    requested_scope: dict[str, Any] = field(default_factory=dict)
    requested_time_scope: TimeScope = field(default_factory=TimeScope)
    requested_fields: tuple[str, ...] = ()
    requested_record_types: tuple[str, ...] = ()
    requested_metric_keys: tuple[str, ...] = ()
    planned_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    dispatch_family: AcquisitionDispatchFamily = AcquisitionDispatchFamily.EXISTING_ENGINE

    def __post_init__(self) -> None:
        for name in (
            "route_id", "institutional_profile_id", "request_id", "requirement_id",
            "source_node_id", "psc_id", "adapter_ref", "authorization_grant_ref",
            "capability_ref", "selected_by_policy",
        ):
            require_non_empty(getattr(self, name), name)
        dispatch_family = self.dispatch_family
        if not isinstance(dispatch_family, AcquisitionDispatchFamily):
            try:
                dispatch_family = AcquisitionDispatchFamily(str(getattr(dispatch_family, "value", dispatch_family)).upper())
            except ValueError as exc:
                raise ValueError("unsupported route dispatch_family") from exc
            object.__setattr__(self, "dispatch_family", dispatch_family)
        if dispatch_family == AcquisitionDispatchFamily.EXISTING_ENGINE:
            if not self.engine_name or self.engine_name not in EXISTING_ACQUISITION_ENGINES:
                raise ValueError("existing-engine routes must reference one of the four existing acquisition engines")
        else:
            if self.engine_name is not None:
                raise ValueError("institutional adapter routes must not masquerade as an acquisition engine")
            if not self.connection_id:
                raise ValueError("institutional adapter routes require the exact institutional connection_id")
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive")
        if not self.selection_explanation:
            raise ValueError("selection_explanation must explain the deterministic routing decision")
        require_utc_aware(self.planned_at, "planned_at")
        assert_no_secret_material(self.metadata, field_name="acquisition_route.metadata")
