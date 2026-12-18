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
from app.services.event_intelligence_v2.identity import (
    source_event_identity_fingerprint,
    source_observation_fingerprint,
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
    if isinstance(left, (UUID,)) or isinstance(right, (UUID,)):
        return str(left) == str(right)
    if hasattr(left, "isoformat") and hasattr(right, "isoformat"):
        return left == right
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
        """Insert one immutable source-native event idempotently.

        Repeated observations for the same native event do not rewrite this row;
        changed source facts belong in the append-only source-observation ledger.
        """
        workspace_id = self._workspace(workspace_id)
        if event.workspace_id != workspace_id:
            raise ValueError("Event workspace does not match repository workspace.")

        event_id = _uuid(event.event_reference.canonical_id, "event_reference.canonical_id")
        source_ref = event.source_identity_reference
        source_event_id = str(event.source_event_id).strip()
        source_owner_domain = str(source_ref.owner_domain).strip().upper()
        source_object_type = str(source_ref.object_type).strip().upper()
        source_canonical_id = str(source_ref.canonical_id).strip()
        fingerprint = source_event_identity_fingerprint(
            workspace_id=workspace_id,
            source_reference={
                "workspace_id": workspace_id,
                "owner_domain": source_owner_domain,
                "object_type": source_object_type,
                "canonical_id": source_canonical_id,
            },
            source_event_id=source_event_id,
        )
        params = {
            "event_id": event_id,
            "workspace_id": workspace_id,
            "event_type": str(event.event_type).strip().upper(),
            "title": event.title,
            "description": event.description,
            "occurrence_status": event.occurrence_status,
            "identity_basis": event.identity_basis,
            "identity_state": event.identity_state,
            "source_owner_domain": source_owner_domain,
            "source_object_type": source_object_type,
            "source_canonical_id": source_canonical_id,
            "source_event_id": source_event_id,
            "identity_fingerprint": fingerprint,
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
                source_owner_domain, source_object_type, source_canonical_id,
                source_event_id, identity_fingerprint, time_precision,
                occurred_at, occurrence_date, period_start, period_end,
                source_timezone, created_at, updated_at
            ) VALUES (
                :event_id, :workspace_id, :event_type, :title, :description,
                :occurrence_status, :identity_basis, :identity_state,
                :source_owner_domain, :source_object_type, :source_canonical_id,
                :source_event_id, :identity_fingerprint, :time_precision,
                :occurred_at, :occurrence_date, :period_start, :period_end,
                :source_timezone, :created_at, :updated_at
            )
            ON CONFLICT DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted

        existing = self._fetchone(
            """
            SELECT * FROM ttl_canonical_events_v2
            WHERE workspace_id=:workspace_id
              AND source_owner_domain=:source_owner_domain
              AND source_object_type=:source_object_type
              AND source_canonical_id=:source_canonical_id
              AND source_event_id=:source_event_id
            """,
            {
                "workspace_id": workspace_id,
                "source_owner_domain": source_owner_domain,
                "source_object_type": source_object_type,
                "source_canonical_id": source_canonical_id,
                "source_event_id": source_event_id,
            },
        )
        if existing is None:
            raise EventIntelligenceConflict(
                "Event fingerprint conflict could not be resolved inside the workspace."
            )
        identity_fields = (
            "workspace_id", "identity_basis", "source_owner_domain",
            "source_object_type", "source_canonical_id", "source_event_id",
            "identity_fingerprint",
        )
        for field in identity_fields:
            if not _same(existing.get(field), params[field]):
                raise EventIntelligenceConflict(
                    "Source-native event identity fingerprint collided with a different identity."
                )
        return existing

    def create_source_observation(
        self, *, workspace_id: int, observation: EventSourceObservation
    ) -> dict[str, Any]:
        """Append one source observation; exact retry returns the prior row."""
        workspace_id = self._workspace(workspace_id)
        if observation.workspace_id != workspace_id:
            raise ValueError("Observation workspace does not match repository workspace.")

        event_id = _uuid(observation.event_reference.canonical_id, "event_reference.canonical_id")
        observation_id = str(observation.observation_id)
        source_ref = observation.source_reference
        source_owner_domain = str(source_ref.owner_domain).strip().upper()
        source_object_type = str(source_ref.object_type).strip().upper()
        source_canonical_id = str(source_ref.canonical_id).strip()
        source_event_id = str(observation.source_event_id).strip() if observation.source_event_id else None
        observation_key = str(observation.observation_idempotency_key).strip()
        source_version = (str(source_ref.version).strip() or None) if source_ref.version is not None else None
        source_snapshot_id = (str(source_ref.snapshot_id).strip() or None) if source_ref.snapshot_id is not None else None
        source_fingerprint_reference = {
            "workspace_id": workspace_id,
            "owner_domain": source_owner_domain,
            "object_type": source_object_type,
            "canonical_id": source_canonical_id,
            "version": source_version,
            "snapshot_id": source_snapshot_id,
        }
        observation_fingerprint = source_observation_fingerprint(
            workspace_id=workspace_id,
            source_reference=source_fingerprint_reference,
            observation_idempotency_key=observation_key,
        )
        source_identity_fingerprint = (
            source_event_identity_fingerprint(
                workspace_id=workspace_id,
                source_reference=source_fingerprint_reference,
                source_event_id=source_event_id,
            )
            if source_event_id else None
        )
        params = {
            "observation_id": observation_id,
            "workspace_id": workspace_id,
            "event_id": event_id,
            "source_owner_domain": source_owner_domain,
            "source_object_type": source_object_type,
            "source_canonical_id": source_canonical_id,
            "source_version": source_version,
            "source_snapshot_id": source_snapshot_id,
            "source_domain": str(observation.source_domain).strip().upper(),
            "source_event_id": source_event_id,
            "observation_idempotency_key": observation_key,
            "observation_fingerprint": observation_fingerprint,
            "source_identity_fingerprint": source_identity_fingerprint,
            "event_type": str(observation.event_type).strip().upper(),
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
            ON CONFLICT DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted

        existing = self._fetchone(
            """
            SELECT * FROM ttl_event_source_observations_v2
            WHERE workspace_id=:workspace_id
              AND source_owner_domain=:source_owner_domain
              AND source_object_type=:source_object_type
              AND source_canonical_id=:source_canonical_id
              AND source_version IS NOT DISTINCT FROM :source_version
              AND source_snapshot_id IS NOT DISTINCT FROM :source_snapshot_id
              AND observation_idempotency_key=:observation_idempotency_key
            """,
            {
                "workspace_id": workspace_id,
                "source_owner_domain": source_owner_domain,
                "source_object_type": source_object_type,
                "source_canonical_id": source_canonical_id,
                "source_version": source_version,
                "source_snapshot_id": source_snapshot_id,
                "observation_idempotency_key": observation_key,
            },
        )
        if existing is None:
            raise EventIntelligenceConflict("Observation fingerprint conflict could not be resolved.")
        identity_fields = tuple(
            field for field in params
            if field not in {"observation_id", "ingested_at"}
        )
        for field in identity_fields:
            if not _same(existing.get(field), params[field]):
                raise EventIntelligenceConflict(
                    "Observation idempotency key was reused with a different source identity."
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
        target_owner_domain = str(target.owner_domain).strip().upper()
        target_object_type = str(target.object_type).strip().upper()
        target_canonical_id = str(target.canonical_id).strip()
        target_version = (str(target.version).strip() or None) if target.version is not None else None
        target_snapshot_id = (str(target.snapshot_id).strip() or None) if target.snapshot_id is not None else None
        related_event_id = (
            _uuid(target_canonical_id, "related event canonical_id")
            if relationship.relationship_type == "RELATED_TO_EVENT" else None
        )
        source = relationship.source_reference
        source_owner_domain = str(source.owner_domain).strip().upper() if source else None
        source_object_type = str(source.object_type).strip().upper() if source else None
        source_canonical_id = str(source.canonical_id).strip() if source else None
        source_version = (
            (str(source.version).strip() or None) if source.version is not None else None
        ) if source else None
        source_snapshot_id = (
            (str(source.snapshot_id).strip() or None) if source.snapshot_id is not None else None
        ) if source else None
        params = {
            "relationship_id": str(relationship.relationship_id),
            "supersedes_relationship_id": (
                str(relationship.supersedes_relationship_id)
                if relationship.supersedes_relationship_id else None
            ),
            "workspace_id": workspace_id,
            "event_id": event_id,
            "relationship_type": relationship.relationship_type,
            "target_owner_domain": target_owner_domain,
            "target_object_type": target_object_type,
            "target_canonical_id": target_canonical_id,
            "target_version": target_version,
            "target_snapshot_id": target_snapshot_id,
            "related_event_id": related_event_id,
            "relationship_state": relationship.relationship_state,
            "effective_from": relationship.effective_from,
            "effective_to": relationship.effective_to,
            "basis": str(relationship.basis).strip().upper(),
            "source_owner_domain": source_owner_domain,
            "source_object_type": source_object_type,
            "source_canonical_id": source_canonical_id,
            "source_version": source_version,
            "source_snapshot_id": source_snapshot_id,
            "limitations": list(relationship.limitations),
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_event_relationships_v2 (
                relationship_id, supersedes_relationship_id, workspace_id, event_id, relationship_type,
                target_owner_domain, target_object_type, target_canonical_id,
                target_version, target_snapshot_id, related_event_id,
                relationship_state, effective_from, effective_to, basis,
                source_owner_domain, source_object_type, source_canonical_id,
                source_version, source_snapshot_id, limitations
            ) VALUES (
                :relationship_id, :supersedes_relationship_id, :workspace_id, :event_id, :relationship_type,
                :target_owner_domain, :target_object_type, :target_canonical_id,
                :target_version, :target_snapshot_id, :related_event_id,
                :relationship_state, :effective_from, :effective_to, :basis,
                :source_owner_domain, :source_object_type, :source_canonical_id,
                :source_version, :source_snapshot_id, CAST(:limitations AS text[])
            )
            ON CONFLICT DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted
        if params["supersedes_relationship_id"] is not None:
            existing = self._fetchone(
                """
                SELECT * FROM ttl_event_relationships_v2
                WHERE workspace_id=:workspace_id
                  AND supersedes_relationship_id=:supersedes_relationship_id
                """,
                params,
            )
        else:
            existing = self._fetchone(
                """
                SELECT * FROM ttl_event_relationships_v2
                WHERE workspace_id=:workspace_id
                  AND supersedes_relationship_id IS NULL
                  AND event_id=:event_id
                  AND relationship_type=:relationship_type
                  AND target_owner_domain=:target_owner_domain
                  AND target_object_type=:target_object_type
                  AND target_canonical_id=:target_canonical_id
                  AND target_version IS NOT DISTINCT FROM :target_version
                  AND target_snapshot_id IS NOT DISTINCT FROM :target_snapshot_id
                  AND effective_from=:effective_from
                  AND basis=:basis
                  AND source_owner_domain IS NOT DISTINCT FROM :source_owner_domain
                  AND source_object_type IS NOT DISTINCT FROM :source_object_type
                  AND source_canonical_id IS NOT DISTINCT FROM :source_canonical_id
                  AND source_version IS NOT DISTINCT FROM :source_version
                  AND source_snapshot_id IS NOT DISTINCT FROM :source_snapshot_id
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
                    "Relationship semantic identity was reused with different attributes."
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
        actor_owner_domain = str(actor.owner_domain).strip().upper() if actor else None
        actor_object_type = str(actor.object_type).strip().upper() if actor else None
        actor_canonical_id = str(actor.canonical_id).strip() if actor else None
        params = {
            "adjudication_id": str(adjudication.adjudication_id),
            "supersedes_adjudication_id": (
                str(adjudication.supersedes_adjudication_id)
                if adjudication.supersedes_adjudication_id else None
            ),
            "workspace_id": workspace_id,
            "left_event_id": left_id,
            "right_event_id": right_id,
            "decision": adjudication.decision,
            "decision_state": adjudication.decision_state,
            "canonical_event_id": canonical_id,
            "basis": adjudication.basis,
            "rationale": adjudication.rationale,
            "decided_at": adjudication.decided_at,
            "adjudicator_owner_domain": actor_owner_domain,
            "adjudicator_object_type": actor_object_type,
            "adjudicator_canonical_id": actor_canonical_id,
        }
        inserted = self._fetchone(
            """
            INSERT INTO ttl_event_identity_adjudications_v2 (
                adjudication_id, supersedes_adjudication_id, workspace_id, left_event_id, right_event_id,
                decision, decision_state, canonical_event_id, basis, rationale,
                decided_at, adjudicator_owner_domain, adjudicator_object_type,
                adjudicator_canonical_id
            ) VALUES (
                :adjudication_id, :supersedes_adjudication_id, :workspace_id, :left_event_id, :right_event_id,
                :decision, :decision_state, :canonical_event_id, :basis, :rationale,
                :decided_at, :adjudicator_owner_domain, :adjudicator_object_type,
                :adjudicator_canonical_id
            )
            ON CONFLICT DO NOTHING
            RETURNING *
            """,
            params,
        )
        if inserted is not None:
            return inserted
        if params["supersedes_adjudication_id"] is not None:
            existing = self._fetchone(
                """
                SELECT * FROM ttl_event_identity_adjudications_v2
                WHERE workspace_id=:workspace_id
                  AND supersedes_adjudication_id=:supersedes_adjudication_id
                """,
                params,
            )
        else:
            existing = self._fetchone(
                """
                SELECT * FROM ttl_event_identity_adjudications_v2
                WHERE workspace_id=:workspace_id
                  AND supersedes_adjudication_id IS NULL
                  AND left_event_id=:left_event_id
                  AND right_event_id=:right_event_id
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
                    "Adjudication event pair was reused with different decision attributes."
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
        self, *, workspace_id: int, event_id: str, limit: int = 200, offset: int = 0,
        include_history: bool = False,
    ) -> list[dict[str, Any]]:
        """List current relationship heads by default, or the immutable revision history."""
        workspace_id = self._workspace(workspace_id)
        event_id = _uuid(event_id, "event_id")
        head_filter = ""
        if not include_history:
            head_filter = """
              AND NOT EXISTS (
                  SELECT 1
                  FROM ttl_event_relationships_v2 AS successor
                  WHERE successor.workspace_id=ttl_event_relationships_v2.workspace_id
                    AND successor.supersedes_relationship_id=ttl_event_relationships_v2.relationship_id
              )
            """
        return self._fetchall(
            """
            SELECT * FROM ttl_event_relationships_v2
            WHERE workspace_id=:workspace_id AND event_id=:event_id
            """ + head_filter + """
            ORDER BY effective_from DESC, created_at DESC, relationship_id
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
            SELECT head.*
            FROM ttl_event_identity_adjudications_v2 AS head
            WHERE head.workspace_id=:workspace_id
              AND head.left_event_id=:left_event_id
              AND head.right_event_id=:right_event_id
              AND NOT EXISTS (
                  SELECT 1
                  FROM ttl_event_identity_adjudications_v2 AS successor
                  WHERE successor.workspace_id=head.workspace_id
                    AND successor.supersedes_adjudication_id=head.adjudication_id
              )
              AND head.decision='SAME_OCCURRENCE'
              AND head.decision_state='APPROVED'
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
