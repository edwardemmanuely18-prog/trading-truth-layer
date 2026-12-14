"""SQLAlchemy mapping for the TTL Batch 1B effective-state database view.

This mapping intentionally uses a private registry rather than the application's
shared declarative metadata: the relation is a database VIEW created by the
additive SQL migration and must not be materialized as a table by create_all().
"""

from sqlalchemy import BigInteger, Column, DateTime, Integer, MetaData, String, Table, Text
from sqlalchemy.orm import registry

_effective_registry = registry(metadata=MetaData())

_effective_table = Table(
    "ttl_integrity_alert_effective_v2",
    _effective_registry.metadata,
    Column("id", Integer, primary_key=True),
    Column("workspace_id", Integer, nullable=False),
    Column("severity", String, nullable=False),
    Column("alert_type", String, nullable=False),
    Column("entity_type", String, nullable=False),
    Column("entity_id", String, nullable=False),
    Column("message", Text, nullable=False),
    Column("summary", Text, nullable=True),
    Column("status", String, nullable=False),
    Column("acknowledged_at", DateTime(timezone=True), nullable=True),
    Column("acknowledged_by", String, nullable=True),
    Column("investigation_notes", Text, nullable=True),
    Column("resolution_notes", Text, nullable=True),
    Column("resolved_by", String, nullable=True),
    Column("resolved_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=False), nullable=True),
    Column("state_version", BigInteger, nullable=True),
    Column("last_transition_id", BigInteger, nullable=True),
    Column("last_transition_at", DateTime(timezone=True), nullable=True),
    info={"is_view": True, "managed_by": "TTL_BATCH1B"},
)


class IntegrityAlertEffectiveState:
    """Read-only effective status and compatibility projection for an alert."""


_effective_registry.map_imperatively(IntegrityAlertEffectiveState, _effective_table)

__all__ = ["IntegrityAlertEffectiveState"]
