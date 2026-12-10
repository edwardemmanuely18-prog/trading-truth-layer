"""IEC connection/topology/authorization/capability lifecycle event contract."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .common import assert_no_secret_material, require_non_empty, require_utc_aware, utc_now


@dataclass(frozen=True, slots=True)
class ConnectionEvent:
    event_id: str
    workspace_id: int
    institutional_profile_id: str
    event_type: str
    occurred_at: datetime = field(default_factory=utc_now)
    actor_type: str = "SYSTEM"
    actor_ref: str | None = None
    source_node_id: str | None = None
    psc_id: str | None = None
    connection_id: str | None = None
    authorization_grant_ref: str | None = None
    before_state: dict[str, Any] = field(default_factory=dict)
    after_state: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    correlation_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("event_id", "institutional_profile_id", "event_type"):
            require_non_empty(getattr(self, name), name)
        if self.workspace_id <= 0:
            raise ValueError("workspace_id must be positive")
        require_utc_aware(self.occurred_at, "occurred_at")
        assert_no_secret_material(self.before_state, field_name="connection_event.before_state")
        assert_no_secret_material(self.after_state, field_name="connection_event.after_state")
        assert_no_secret_material(self.metadata, field_name="connection_event.metadata")
