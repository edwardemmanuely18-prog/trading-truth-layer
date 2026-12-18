from __future__ import annotations

"""Workspace-scoped persistence for Canonical Event Intelligence V2.

This repository is deliberately transaction-neutral: it never commits, changes
RLS context, opens a new Session, or executes DDL. The calling route/service owns
authorization, verified RLS context, transaction boundaries and disclosure.
"""

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.schemas.event_intelligence_v2 import (
    CanonicalEventIdentity,
    EventIdentityAdjudication,
    EventRelationship,
    EventSourceObservation,
)


class EventIntelligencePersistenceError(RuntimeError):
    """Base persistence error for canonical Event Intelligence."""


class EventIntelligenceNotFound(EventIntelligencePersistenceError):
    """Raised when an exact workspace-scoped event reference does not exist."""


class EventIntelligenceConflict(EventIntelligencePersistenceError):
    """Raised when an idempotency identity is reused with a different payload."""


class EventIntelligenceUnsupportedOperation(EventIntelligencePersistenceError):
    """Raised when a write has no safe persistence contract yet."""


def _uuid(value: Any, name: str) -> str:
    try:
        parsed = UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{name} must be a canonical UUID.") from exc
    if str(parsed) != str(value).lower():
        raise ValueError(f"{name} must be a canonical UUID.")
    return str(parsed)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _value(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    return getattr(row, key, default)


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return dict(left) == dict(right)
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return list(left) == list(right)
    return left == right


class EventIntelligenceRepository:
    """Append-only, workspace-scoped persistence adapter for event intelligence."""

    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _workspace(workspace_id: int) -> int:
        if isinstance(workspace_id, bool):
            raise ValueError("workspace_id must be a positive integer.")
        parsed = int(workspace_id)
        if parsed < 1 or str(parsed) != str(workspace_id):
            raise ValueError("workspace_id must be a positive integer.")
        return parsed

    def _fetchone(self, sql: str, params: Mapping[str, Any]) -> dict[str, Any] | None:
        row = self.db.execute(text(sql), dict(params)).mappings().first()
        return dict(row) if row is not None else None

    def _fetchall(self, sql: str, params: Mapping[str, Any]) -> list[dict[str, Any]]:
        rows = self.db.execute(text(sql), dict(params)).mappings().all()
        return [dict(row) for row in rows]

    def create_event(self, *, workspace_id: int, event: CanonicalEventIdentity) -> dict[str, Any]:
        """Insert one exact source-native canonical event idempotently.

        Cross-source equivalence is persisted through append-only adjudication
        rows over already-existing source-native events. The repository does
        not silently mint a replacement identity or rewrite an existing event.
        """
        workspace_id = self._workspace(workspace_id)
        if event.workspace_id != workspace_id:
            raise ValueError("Event workspace does not match repository workspace.")
        if event.identity_basis != "SOURCE_NATIVE_ID" or not event.identity_fingerprint:
            raise EventIntelligenceUnsupportedOperation(
                "Canonical event creation currently requires SOURCE_NATIVE_ID and its exact-source fingerprint. "
                "Use explicit adjudication to relate existing source-native events."
            )

        event_id = _uuid(event.event_reference.canonical_id, "event_reference.canonical_id")
        params = {
            "event_id": event_id,
            "workspace_id": workspace_id,
            "event_type": event.event_type,
            "title": event.title,
            "description": event.description,
            "occurrence_status": event.occurrence_status,
            "identity_basis": event.identity_basis,
            "identity_state": event.identity_state,
            "identity_fingerprint": event.identity_fingerprint,
            "identity_adjudication_id": (
                _uuid(event.identity_adjudication_reference.canonical_id, "identity_adjudication_reference.canonical_id")
                if event.identity_adjudication_reference else None
            ),
            "time_precision": event.time_precision,
            "occurred_at": event.occurred_at,
            "occurrence_date": event.occurrence_date,
            "period_start": event.period_start,
            "period_end": event.period_end,
            "source_timezone": event.source_timezone,
            "created_at": event.created_at,
            "updated_at": event.updated_at,
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_canonical_events_v2 (
                event_id, workspace_id, event_type, title, description,
                occurrence_status, identity_basis, identity_state,
                identity_fingerprint, identity_adjudication_id, time_precision,
                occurred_at, occurrence_date, period_start, period_end,
                source_timezone, created_at, updated_at
            ) VALUES (
                :event_id, :workspace_id, :event_type, :title, :description,
                :occurrence_status, :identity_basis, :identity_state,
                :identity_fingerprint, :identity_adjudication_id, :time_precision,
                :occurred_at, :occurrence_date, :period_start, :period_end,
                :source_timezone, :created_at, :updated_at
            )
            ON CONFLICT (workspace_id, identity_fingerprint) DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted

        existing = self._fetchone(
            """
            SELECT * FROM ttl_canonical_events_v2
            WHERE workspace_id=:workspace_id AND identity_fingerprint=:identity_fingerprint
            """,
            {"workspace_id": workspace_id, "identity_fingerprint": event.identity_fingerprint},
        )
        if existing is None:
            raise EventIntelligenceConflict("Event fingerprint conflict could not be resolved inside the workspace.")
        comparable_fields = (
            "event_id", "event_type", "title", "description", "occurrence_status",
            "identity_basis", "identity_state", "time_precision", "occurred_at",
            "occurrence_date", "period_start", "period_end", "source_timezone",
        )
        for field in comparable_fields:
            expected = params[field]
            actual = existing.get(field)
            if not _same(actual, expected):
                raise EventIntelligenceConflict(
                    "Source event fingerprint was reused with a different canonical event payload."
                )
        return existing

    def create_source_observation(
        self, *, workspace_id: int, observation: EventSourceObservation
    ) -> dict[str, Any]:
        """Append one immutable source observation; exact retry returns prior row."""
        workspace_id = self._workspace(workspace_id)
        if observation.workspace_id != workspace_id:
            raise ValueError("Observation workspace does not match repository workspace.")
        event_id = _uuid(observation.event_reference.canonical_id, "event_reference.canonical_id")
        observation_id = str(observation.observation_id)
        source_ref = observation.source_reference
        params = {
            "observation_id": observation_id,
            "workspace_id": workspace_id,
            "event_id": event_id,
            "source_owner_domain": source_ref.owner_domain,
            "source_object_type": source_ref.object_type,
            "source_canonical_id": source_ref.canonical_id,
            "source_version": source_ref.version,
            "source_snapshot_id": source_ref.snapshot_id,
            "source_domain": observation.source_domain,
            "source_event_id": observation.source_event_id,
            "observation_idempotency_key": observation.observation_idempotency_key,
            "observation_fingerprint": observation.observation_fingerprint,
            "source_identity_fingerprint": observation.source_identity_fingerprint,
            "event_type": observation.event_type,
            "epistemic_status": observation.epistemic_status,
            "time_precision": observation.time_precision,
            "source_event_time": observation.source_event_time,
            "source_event_date": observation.source_event_date,
            "source_period_start": observation.source_period_start,
            "source_period_end": observation.source_period_end,
            "source_timezone": observation.source_timezone,
            "source_published_at": observation.source_published_at,
            "source_available_at": observation.source_available_at,
            "source_observed_at": observation.source_observed_at,
            "source_vintage": observation.source_vintage,
            "source_vintage_date": observation.source_vintage_date,
            "acquired_at": observation.acquired_at,
            "ingested_at": observation.ingested_at,
            "source_hash": observation.source_hash.lower() if observation.source_hash else None,
            "limitations": list(observation.limitations),
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_event_source_observations_v2 (
                observation_id, workspace_id, event_id,
                source_owner_domain, source_object_type, source_canonical_id,
                source_version, source_snapshot_id, source_domain, source_event_id,
                observation_idempotency_key, observation_fingerprint,
                source_identity_fingerprint, event_type, epistemic_status, time_precision,
                source_event_time, source_event_date, source_period_start, source_period_end,
                source_timezone, source_published_at, source_available_at, source_observed_at,
                source_vintage, source_vintage_date, acquired_at, ingested_at, source_hash, limitations
            ) VALUES (
                :observation_id, :workspace_id, :event_id,
                :source_owner_domain, :source_object_type, :source_canonical_id,
                :source_version, :source_snapshot_id, :source_domain, :source_event_id,
                :observation_idempotency_key, :observation_fingerprint,
                :source_identity_fingerprint, :event_type, :epistemic_status, :time_precision,
                :source_event_time, :source_event_date, :source_period_start, :source_period_end,
                :source_timezone, :source_published_at, :source_available_at, :source_observed_at,
                :source_vintage, :source_vintage_date, :acquired_at, :ingested_at, :source_hash,
                CAST(:limitations AS text[])
            )
            ON CONFLICT (workspace_id, observation_fingerprint) DO NOTHING
            RETURNING *
            """,
            {**params, "limitations": params["limitations"]},
        )
        if inserted is not None:
            return inserted

        existing = self._fetchone(
            """
            SELECT * FROM ttl_event_source_observations_v2
            WHERE workspace_id=:workspace_id AND observation_fingerprint=:observation_fingerprint
            """,
            {"workspace_id": workspace_id, "observation_fingerprint": observation.observation_fingerprint},
        )
        if existing is None:
            raise EventIntelligenceConflict("Observation fingerprint conflict could not be resolved.")
        comparable_fields = tuple(params.keys()) - {
            "observation_id", "ingested_at", "observation_fingerprint",
        }
        for field in comparable_fields:
            if not _same(existing.get(field), params[field]):
                raise EventIntelligenceConflict(
                    "Observation idempotency key was reused with a different source observation payload."
                )
        return existing

    def create_relationship(
        self, *, workspace_id: int, relationship: EventRelationship
    ) -> dict[str, Any]:
        """Append one effective-dated relationship between an event and a typed target."""
        workspace_id = self._workspace(workspace_id)
        if relationship.workspace_id != workspace_id:
            raise ValueError("Relationship workspace does not match repository workspace.")
        event_id = _uuid(relationship.event_reference.canonical_id, "event_reference.canonical_id")
        target = relationship.target_reference
        related_event_id = (
            _uuid(target.canonical_id, "related event canonical_id")
            if relationship.relationship_type == "RELATED_TO_EVENT" else None
        )
        source = relationship.source_reference
        params = {
            "relationship_id": str(relationship.relationship_id),
            "workspace_id": workspace_id,
            "event_id": event_id,
            "relationship_type": relationship.relationship_type,
            "target_owner_domain": target.owner_domain,
            "target_object_type": target.object_type,
            "target_canonical_id": target.canonical_id,
            "target_version": target.version,
            "target_snapshot_id": target.snapshot_id,
            "related_event_id": related_event_id,
            "relationship_state": relationship.relationship_state,
            "effective_from": relationship.effective_from,
            "effective_to": relationship.effective_to,
            "basis": relationship.basis,
            "source_owner_domain": source.owner_domain if source else None,
            "source_object_type": source.object_type if source else None,
            "source_canonical_id": source.canonical_id if source else None,
            "source_version": source.version if source else None,
            "source_snapshot_id": source.snapshot_id if source else None,
            "limitations": list(relationship.limitations),
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_event_relationships_v2 (
                relationship_id, workspace_id, event_id, relationship_type,
                target_owner_domain, target_object_type, target_canonical_id,
                target_version, target_snapshot_id, related_event_id,
                relationship_state, effective_from, effective_to, basis,
                source_owner_domain, source_object_type, source_canonical_id,
                source_version, source_snapshot_id, limitations
            ) VALUES (
                :relationship_id, :workspace_id, :event_id, :relationship_type,
                :target_owner_domain, :target_object_type, :target_canonical_id,
                :target_version, :target_snapshot_id, :related_event_id,
                :relationship_state, :effective_from, :effective_to, :basis,
                :source_owner_domain, :source_object_type, :source_canonical_id,
                :source_version, :source_snapshot_id, CAST(:limitations AS text[])
            )
            ON CONFLICT (
                workspace_id, event_id, relationship_type,
                target_owner_domain, target_object_type, target_canonical_id,
                effective_from, basis
            ) DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted
        existing = self._fetchone(
            """
            SELECT * FROM ttl_event_relationships_v2
            WHERE workspace_id=:workspace_id AND event_id=:event_id
              AND relationship_type=:relationship_type
              AND target_owner_domain=:target_owner_domain
              AND target_object_type=:target_object_type
              AND target_canonical_id=:target_canonical_id
              AND effective_from=:effective_from AND basis=:basis
            """,
            params,
        )
        if existing is None:
            raise EventIntelligenceConflict("Relationship uniqueness conflict could not be resolved.")
        for field, expected in params.items():
            if field == "relationship_id":
                continue
            if not _same(existing.get(field), expected):
                raise EventIntelligenceConflict(
                    "The same event relationship identity was reused with different relationship attributes."
                )
        return existing

    def create_identity_adjudication(
        self, *, workspace_id: int, adjudication: EventIdentityAdjudication
    ) -> dict[str, Any]:
        """Append an explicit decision about two source-native event identities."""
        workspace_id = self._workspace(workspace_id)
        if adjudication.workspace_id != workspace_id:
            raise ValueError("Adjudication workspace does not match repository workspace.")
        left_id = _uuid(adjudication.left_event_reference.canonical_id, "left_event_reference.canonical_id")
        right_id = _uuid(adjudication.right_event_reference.canonical_id, "right_event_reference.canonical_id")
        left_id, right_id = sorted((left_id, right_id))
        canonical_id = (
            _uuid(adjudication.canonical_event_reference.canonical_id, "canonical_event_reference.canonical_id")
            if adjudication.canonical_event_reference else None
        )
        actor = adjudication.adjudicator_reference
        params = {
            "adjudication_id": str(adjudication.adjudication_id),
            "workspace_id": workspace_id,
            "left_event_id": left_id,
            "right_event_id": right_id,
            "decision": adjudication.decision,
            "decision_state": adjudication.decision_state,
            "canonical_event_id": canonical_id,
            "basis": adjudication.basis,
            "rationale": adjudication.rationale,
            "decided_at": adjudication.decided_at,
            "adjudicator_owner_domain": actor.owner_domain if actor else None,
            "adjudicator_object_type": actor.object_type if actor else None,
            "adjudicator_canonical_id": actor.canonical_id if actor else None,
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_event_identity_adjudications_v2 (
                adjudication_id, workspace_id, left_event_id, right_event_id,
                decision, decision_state, canonical_event_id, basis, rationale,
                decided_at, adjudicator_owner_domain, adjudicator_object_type,
                adjudicator_canonical_id
            ) VALUES (
                :adjudication_id, :workspace_id, :left_event_id, :right_event_id,
                :decision, :decision_state, :canonical_event_id, :basis, :rationale,
                :decided_at, :adjudicator_owner_domain, :adjudicator_object_type,
                :adjudicator_canonical_id
            )
            ON CONFLICT (
                workspace_id, left_event_id, right_event_id, decision, basis
            ) DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted
        existing = self._fetchone(
            """
            SELECT * FROM ttl_event_identity_adjudications_v2
            WHERE workspace_id=:workspace_id AND left_event_id=:left_event_id
              AND right_event_id=:right_event_id AND decision=:decision AND basis=:basis
            """,
            params,
        )
        if existing is None:
            raise EventIntelligenceConflict("Identity adjudication uniqueness conflict could not be resolved.")
        for field, expected in params.items():
            if field == "adjudication_id":
                continue
            if not _same(existing.get(field), expected):
                raise EventIntelligenceConflict(
                    "An event identity decision already exists with different adjudication attributes."
                )
        return existing

    def get_event(self, *, workspace_id: int, event_id: str) -> dict[str, Any]:
        workspace_id = self._workspace(workspace_id)
        event_id = _uuid(event_id, "event_id")
        row = self._fetchone(
            """
            SELECT * FROM ttl_canonical_events_v2
            WHERE workspace_id=:workspace_id AND event_id=:event_id
            """,
            {"workspace_id": workspace_id, "event_id": event_id},
        )
        if row is None:
            raise EventIntelligenceNotFound("Canonical event not found in this workspace.")
        return row

    def list_events(
        self, *, workspace_id: int, limit: int = 100, offset: int = 0,
        event_type: str | None = None, start_at=None, end_at=None,
    ) -> list[dict[str, Any]]:
        workspace_id = self._workspace(workspace_id)
        bounded_limit = max(1, min(int(limit), 500))
        bounded_offset = max(0, int(offset))
        clauses = ["workspace_id=:workspace_id"]
        params: dict[str, Any] = {
            "workspace_id": workspace_id,
            "limit": bounded_limit,
            "offset": bounded_offset,
        }
        if event_type:
            clauses.append("event_type=:event_type")
            params["event_type"] = str(event_type).strip().upper()
        if start_at is not None:
            clauses.append("COALESCE(occurred_at, period_start) >= :start_at")
            params["start_at"] = start_at
        if end_at is not None:
            clauses.append("COALESCE(occurred_at, period_end) <= :end_at")
            params["end_at"] = end_at
        return self._fetchall(
            """
            SELECT * FROM ttl_canonical_events_v2
            WHERE """ + " AND ".join(clauses) + """
            ORDER BY occurred_at NULLS LAST, period_start NULLS LAST, created_at DESC, event_id
            LIMIT :limit OFFSET :offset
            """,
            params,
        )

    def list_source_observations(
        self, *, workspace_id: int, event_id: str, limit: int = 200, offset: int = 0
    ) -> list[dict[str, Any]]:
        workspace_id = self._workspace(workspace_id)
        event_id = _uuid(event_id, "event_id")
        return self._fetchall(
            """
            SELECT * FROM ttl_event_source_observations_v2
            WHERE workspace_id=:workspace_id AND event_id=:event_id
            ORDER BY ingested_at DESC, observation_id
            LIMIT :limit OFFSET :offset
            """,
            {
                "workspace_id": workspace_id,
                "event_id": event_id,
                "limit": max(1, min(int(limit), 500)),
                "offset": max(0, int(offset)),
            },
        )

    def list_relationships(
        self, *, workspace_id: int, event_id: str, limit: int = 200, offset: int = 0
    ) -> list[dict[str, Any]]:
        workspace_id = self._workspace(workspace_id)
        event_id = _uuid(event_id, "event_id")
        return self._fetchall(
            """
            SELECT * FROM ttl_event_relationships_v2
            WHERE workspace_id=:workspace_id AND event_id=:event_id
            ORDER BY effective_from DESC, relationship_id
            LIMIT :limit OFFSET :offset
            """,
            {
                "workspace_id": workspace_id,
                "event_id": event_id,
                "limit": max(1, min(int(limit), 500)),
                "offset": max(0, int(offset)),
            },
        )

    def resolve_same_occurrence_adjudication(
        self, *, workspace_id: int, left_event_id: str, right_event_id: str
    ) -> dict[str, Any] | None:
        """Return an approved exact-pair identity decision; never infer transitivity."""
        workspace_id = self._workspace(workspace_id)
        left_id, right_id = sorted((
            _uuid(left_event_id, "left_event_id"),
            _uuid(right_event_id, "right_event_id"),
        ))
        return self._fetchone(
            """
            SELECT * FROM ttl_event_identity_adjudications_v2
            WHERE workspace_id=:workspace_id
              AND left_event_id=:left_event_id AND right_event_id=:right_event_id
              AND decision='SAME_OCCURRENCE' AND decision_state='APPROVED'
            ORDER BY decided_at DESC, created_at DESC
            LIMIT 1
            """,
            {"workspace_id": workspace_id, "left_event_id": left_id, "right_event_id": right_id},
        )


__all__ = [
    "EventIntelligencePersistenceError",
    "EventIntelligenceNotFound",
    "EventIntelligenceConflict",
    "EventIntelligenceUnsupportedOperation",
    "EventIntelligenceRepository",
]
