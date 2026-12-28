from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


class ProjectorFailure(RuntimeError):
    """Sanitized internal failure; the message is a stable code, never source data."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ClaimedEvent:
    source_outbox_event_id: str
    workspace_id: int | None
    source_domain: str
    source_event_id: str
    idempotency_key: str
    schema_version: int
    source_event_type: str
    source_entity_type: str
    source_entity_id: str
    occurred_at: Any
    actor_kind: str
    actor_id: str
    severity: str
    correlation_id: str | None
    causation_id: str | None
    safe_context_json: Mapping[str, Any]
    payload_sha256: str
    recipient_policy_key: str
    resolver_version: str
    recipient_snapshot_sha256: str
    recipient_snapshot_count: int
    processed_recipient_count: int
    last_projected_recipient_user_id: int | None
    attempt_count: int
    fencing_token: int
    lease_token: str
    lease_expires_at: Any

    @property
    def scope_kind(self) -> str:
        # A nullable workspace_id is the durable audience discriminator.
        return "PLATFORM" if self.workspace_id is None else "WORKSPACE"

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "ClaimedEvent":
        return cls(
            source_outbox_event_id=str(row["source_outbox_event_id"]),
            workspace_id=(int(row["workspace_id"]) if row.get("workspace_id") is not None else None),
            source_domain=str(row["source_domain"]),
            source_event_id=str(row["source_event_id"]),
            idempotency_key=str(row["idempotency_key"]),
            schema_version=int(row["schema_version"]),
            source_event_type=str(row["source_event_type"]),
            source_entity_type=str(row["source_entity_type"]),
            source_entity_id=str(row["source_entity_id"]),
            occurred_at=row["occurred_at"],
            actor_kind=str(row["actor_kind"]),
            actor_id=str(row["actor_id"]),
            severity=str(row["severity"]),
            correlation_id=str(row["correlation_id"]) if row.get("correlation_id") is not None else None,
            causation_id=str(row["causation_id"]) if row.get("causation_id") is not None else None,
            safe_context_json=row["safe_context_json"] or {},
            payload_sha256=str(row["payload_sha256"]),
            recipient_policy_key=str(row["recipient_policy_key"]),
            resolver_version=str(row["resolver_version"]),
            recipient_snapshot_sha256=str(row["recipient_snapshot_sha256"]),
            recipient_snapshot_count=int(row["recipient_snapshot_count"]),
            processed_recipient_count=int(row["processed_recipient_count"]),
            last_projected_recipient_user_id=(
                int(row["last_projected_recipient_user_id"])
                if row.get("last_projected_recipient_user_id") is not None else None
            ),
            attempt_count=int(row["attempt_count"]),
            fencing_token=int(row["fencing_token"]),
            lease_token=str(row["lease_token"]),
            lease_expires_at=row["lease_expires_at"],
        )


@dataclass(frozen=True, slots=True)
class RecipientSnapshot:
    recipient_user_id: int
    membership_id: int | None
    membership_version: int | None
    resolver_policy_key: str
    resolver_version: str
    resolution_method: str
    access_assignment_id: int | None
    access_scope_assignment_id: int | None
    domain_access_grant_id: int | None
    elevated_permission_grant_id: int | None
    snapshot_sha256: str
    platform_access_grant_id: str | None = None
    platform_grant_version: int | None = None

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "RecipientSnapshot":
        return cls(
            recipient_user_id=int(row["recipient_user_id"]),
            membership_id=(int(row["membership_id"]) if row.get("membership_id") is not None else None),
            membership_version=(int(row["membership_version"]) if row.get("membership_version") is not None else None),
            resolver_policy_key=str(row["resolver_policy_key"]),
            resolver_version=str(row["resolver_version"]),
            resolution_method=str(row["resolution_method"]),
            access_assignment_id=(int(row["access_assignment_id"]) if row.get("access_assignment_id") is not None else None),
            access_scope_assignment_id=(int(row["access_scope_assignment_id"]) if row.get("access_scope_assignment_id") is not None else None),
            domain_access_grant_id=(int(row["domain_access_grant_id"]) if row.get("domain_access_grant_id") is not None else None),
            elevated_permission_grant_id=(int(row["elevated_permission_grant_id"]) if row.get("elevated_permission_grant_id") is not None else None),
            snapshot_sha256=str(row["snapshot_sha256"]),
            platform_access_grant_id=(
                str(row["platform_access_grant_id"])
                if row.get("platform_access_grant_id") is not None else None
            ),
            platform_grant_version=(
                int(row["platform_grant_version"])
                if row.get("platform_grant_version") is not None else None
            ),
        )

    @property
    def authorization_ids(self) -> tuple[int | None, int | None, int | None, int | None]:
        return (
            self.access_assignment_id,
            self.access_scope_assignment_id,
            self.domain_access_grant_id,
            self.elevated_permission_grant_id,
        )
