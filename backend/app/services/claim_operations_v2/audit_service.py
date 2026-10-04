from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from typing import Any, Mapping

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.ucs_audit_event import UCSAuditEvent

try:
    from app.models.audit_event import AuditEvent
except ImportError:  # pragma: no cover - compatibility for stripped test environments
    AuditEvent = None  # type: ignore[assignment,misc]


EVENT_CATEGORIES = {
    "CLAIM",
    "MATERIALIZATION",
    "LIFECYCLE",
    "GOVERNANCE",
    "VERIFICATION",
    "EVIDENCE",
    "INTEGRITY",
    "INVESTIGATION",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def serialize_v2_audit_event(event: UCSAuditEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "event_category": event.event_category,
        "event_type": event.event_type,
        "workspace_id": event.workspace_id,
        "claim_id": event.claim_id,
        "version_number": event.version_number,
        "root_claim_id": event.root_claim_id,
        "parent_claim_id": event.parent_claim_id,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "actor_id": event.actor_id,
        "actor_type": event.actor_type,
        "old_state": event.old_state,
        "new_state": event.new_state,
        "old_visibility": event.old_visibility,
        "new_visibility": event.new_visibility,
        "claim_hash": event.claim_hash,
        "previous_claim_hash": event.previous_claim_hash,
        "reason": event.reason,
        "summary": event.summary,
        "correlation_id": event.correlation_id,
        "causation_id": event.causation_id,
        "source_system": event.source_system,
        "source_event_id": event.source_event_id,
        "metadata": event.metadata_json or {},
        "occurred_at": _as_iso(event.occurred_at),
        "created_at": _as_iso(event.created_at),
        "audit_stream": "UCS_AUDIT_LEDGER",
        "audit_source": "CANONICAL_UCS_AUDIT",
    }


def _parse_legacy_metadata(value: Any) -> dict[str, Any]:
    """Safely decode the legacy AuditEvent metadata JSON payload."""
    if isinstance(value, Mapping):
        return dict(value)
    if value is None:
        return {}
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return dict(decoded) if isinstance(decoded, Mapping) else {}
    return {}


def _legacy_event_category(event_type: Any, entity_type: Any) -> str:
    """Map legacy audit names onto the canonical UCS audit categories."""
    event = str(event_type or "").strip().lower()
    entity = str(entity_type or "").strip().lower()

    if "material" in event:
        return "MATERIALIZATION"
    if "verification" in event or event.startswith("verify_"):
        return "VERIFICATION"
    if "lifecycle" in event:
        return "LIFECYCLE"
    if event.startswith(("claim_", "claim-schema", "claim_schema")) or "claim" in entity:
        return "CLAIM"
    if event.startswith("governance_") or any(token in entity for token in ("governance", "approval", "review", "challenge", "dispute")):
        return "GOVERNANCE"
    if "integrity" in event or "integrity" in entity:
        return "INTEGRITY"
    if "investigation" in event or "investigation" in entity:
        return "INVESTIGATION"
    if any(token in event for token in ("import", "ingest", "evidence", "sync")):
        return "EVIDENCE"
    return "EVIDENCE"


def _claim_id_tokens(value: Any) -> set[str]:
    """Extract exact alphanumeric tokens from composite identifiers."""
    text = str(value or "").strip()
    if not text:
        return set()
    return {part for part in re.split(r"[^A-Za-z0-9]+", text) if part}


def _legacy_references_claim(
    event: Any,
    *,
    claim_id: int,
    version_number: int | None,
) -> bool:
    """Return True only when a legacy event is structurally attributable to the claim."""
    claim_text = str(int(claim_id))
    entity_type = str(getattr(event, "entity_type", "") or "").strip().lower()
    entity_id = str(getattr(event, "entity_id", "") or "").strip()
    event_type = str(getattr(event, "event_type", "") or "").strip().lower()
    metadata = _parse_legacy_metadata(getattr(event, "metadata_json", None))

    entity_match = entity_id == claim_text and (
        "claim" in entity_type
        or entity_type in {"claim", "claim_schema", "ucs_claim", "claim_operation"}
    )

    composite_entity_match = (
        claim_text in _claim_id_tokens(entity_id)
        and (
            "claim" in entity_type
            or "claim" in event_type
            or event_type in {
                "claim_created",
                "claim_materialized",
                "claim_updated",
                "claim_verified",
                "claim_published",
                "claim_locked",
                "verification_created",
                "materialization_completed",
            }
        )
    )

    referenced_ids = {
        str(metadata.get(key)).strip()
        for key in (
            "claim_id", "claimId", "ucs_claim_id", "ucsClaimId",
            "claim_schema_id", "claimSchemaId", "root_claim_id", "rootClaimId",
            "parent_claim_id", "parentClaimId",
        )
        if metadata.get(key) is not None
    }
    metadata_match = claim_text in referenced_ids

    if not (entity_match or composite_entity_match or metadata_match):
        return False

    explicit_version = None
    for key in ("version_number", "versionNumber", "claim_version", "claimVersion"):
        if metadata.get(key) is not None:
            explicit_version = metadata.get(key)
            break

    if explicit_version is None and composite_entity_match:
        parts = re.split(r"[^A-Za-z0-9]+", entity_id)
        for idx, part in enumerate(parts):
            if part == claim_text and idx + 1 < len(parts) and parts[idx + 1].isdigit():
                explicit_version = parts[idx + 1]
                break

    if explicit_version is None or version_number is None:
        return True
    try:
        return int(explicit_version) == int(version_number)
    except (TypeError, ValueError):
        return str(explicit_version).strip() == str(version_number)

def _legacy_event_row(event: Any, *, claim_id: int | None, version_number: int | None) -> dict[str, Any]:
    """Translate one legacy AuditEvent into the canonical read-model shape."""
    metadata = _parse_legacy_metadata(getattr(event, "metadata_json", None))
    resolved_version = metadata.get("version_number") or metadata.get("versionNumber")
    try:
        resolved_version = int(resolved_version) if resolved_version is not None else version_number
    except (TypeError, ValueError):
        resolved_version = version_number

    event_id = getattr(event, "id", None)
    event_type = str(getattr(event, "event_type", "legacy_audit_event") or "legacy_audit_event").strip().lower()
    occurred_at = getattr(event, "created_at", None)
    actor_id = getattr(event, "actor_id", None)
    workspace_id = getattr(event, "workspace_id", None)
    try:
        workspace_id = int(workspace_id) if workspace_id is not None else None
    except (TypeError, ValueError):
        pass

    return {
        "id": event_id,
        "event_category": _legacy_event_category(event_type, getattr(event, "entity_type", None)),
        "event_type": event_type,
        "workspace_id": workspace_id,
        "claim_id": int(claim_id) if claim_id is not None else None,
        "version_number": resolved_version,
        "root_claim_id": metadata.get("root_claim_id") or metadata.get("rootClaimId"),
        "parent_claim_id": metadata.get("parent_claim_id") or metadata.get("parentClaimId"),
        "entity_type": getattr(event, "entity_type", None),
        "entity_id": str(getattr(event, "entity_id", "")) or None,
        "actor_id": str(actor_id) if actor_id is not None else None,
        "actor_type": metadata.get("actor_type") or metadata.get("actorType") or "LEGACY",
        "old_state": _parse_legacy_state(getattr(event, "old_state", None)),
        "new_state": _parse_legacy_state(getattr(event, "new_state", None)),
        "old_visibility": metadata.get("old_visibility") or metadata.get("oldVisibility"),
        "new_visibility": metadata.get("new_visibility") or metadata.get("newVisibility"),
        "claim_hash": metadata.get("claim_hash") or metadata.get("claimHash"),
        "previous_claim_hash": metadata.get("previous_claim_hash") or metadata.get("previousClaimHash"),
        "reason": metadata.get("reason"),
        "summary": metadata.get("summary") or f"{event_type.replace('_', ' ').capitalize()}.",
        "correlation_id": metadata.get("correlation_id") or metadata.get("correlationId"),
        "causation_id": metadata.get("causation_id") or metadata.get("causationId"),
        "source_system": "LEGACY_AUDIT_EVENTS",
        "source_event_id": f"legacy-audit:{event_id}" if event_id is not None else None,
        "metadata": {
            **metadata,
            "legacy_audit_event_id": event_id,
        },
        "occurred_at": _as_iso(occurred_at),
        "created_at": _as_iso(occurred_at),
        "audit_stream": "LEGACY_AUDIT_EVENTS",
        "audit_source": "LEGACY_WORKSPACE_AUDIT",
        "evidence_type": "audit_event",
        "origin": "REGISTRY_DERIVED",
        "source_engine": "LEGACY_AUDIT_EVENTS",
    }


def _parse_legacy_state(value: Any) -> Any:
    """Preserve structured legacy states when possible; otherwise keep the raw value."""
    if value is None:
        return None
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return value
        return parsed
    return value


def _sort_datetime_key(value: Any) -> float:
    """Create a stable comparable timestamp key for aware/naive ISO values."""
    if value is None:
        return 0.0
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).timestamp()


class UCSSAuditService:
    """Persistence/read boundary for canonical UCS V2 audit events."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def record_event(
        self,
        *,
        event_category: str,
        event_type: str,
        workspace_id: int,
        claim_id: int | None = None,
        version_number: int | None = None,
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        entity_type: str | None = None,
        entity_id: str | int | None = None,
        actor_id: str | int | None = None,
        actor_type: str | None = None,
        old_state: Any = None,
        new_state: Any = None,
        old_visibility: Any = None,
        new_visibility: Any = None,
        claim_hash: str | None = None,
        previous_claim_hash: str | None = None,
        reason: str | None = None,
        summary: str | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
        source_system: str | None = "TTL_UCS_V2",
        source_event_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        occurred_at: datetime | str | None = None,
        commit: bool = False,
    ) -> UCSAuditEvent:
        category = str(event_category).strip().upper()
        if category not in EVENT_CATEGORIES:
            raise ValueError(f"Unsupported UCS V2 audit category: {category}")

        if source_event_id is not None:
            existing = (
                self.db.query(UCSAuditEvent)
                .filter(
                    UCSAuditEvent.workspace_id == int(workspace_id),
                    UCSAuditEvent.source_system == source_system,
                    UCSAuditEvent.source_event_id == str(source_event_id),
                )
                .order_by(UCSAuditEvent.id.asc())
                .first()
            )
            if existing is not None:
                return existing

        event = UCSAuditEvent(
            event_category=category,
            event_type=str(event_type).strip().lower(),
            workspace_id=int(workspace_id),
            claim_id=claim_id,
            version_number=version_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            actor_id=str(actor_id) if actor_id is not None else None,
            actor_type=actor_type,
            old_state=_enum_value(old_state),
            new_state=_enum_value(new_state),
            old_visibility=_enum_value(old_visibility),
            new_visibility=_enum_value(new_visibility),
            claim_hash=claim_hash,
            previous_claim_hash=previous_claim_hash,
            reason=reason,
            summary=summary,
            correlation_id=correlation_id,
            causation_id=causation_id,
            source_system=source_system,
            source_event_id=str(source_event_id) if source_event_id is not None else None,
            metadata_json=dict(metadata or {}),
            occurred_at=self._normalize_datetime(occurred_at),
        )
        self.db.add(event)
        self.db.flush()
        if commit:
            self.db.commit()
        return event

    def record_claim_operation_event(
        self,
        *,
        event: Any,
        event_category: str,
        version_number: int,
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        entity_type: str = "ucs_claim",
        entity_id: str | int | None = None,
        actor_type: str | None = "USER",
        source_system: str = "TTL_UCS_V2",
        source_event_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        commit: bool = False,
    ) -> UCSAuditEvent:
        """
        Persist an existing domain ClaimAuditEvent in the canonical
        UCS V2 audit ledger.

        This method performs translation only. It does not create,
        validate, or mutate the domain event itself.
        """
        event_metadata = dict(
            getattr(event, "metadata", {}) or {}
        )

        if metadata:
            event_metadata.update(metadata)

        previous_claim_hash = (
            event_metadata.get("previous_claim_hash")
            or getattr(event, "previous_claim_hash", None)
        )

        resolved_claim_id = (
            getattr(event, "claim_id", None)
            if entity_id is None
            else entity_id
        )

        return self.record_event(
            event_category=event_category,
            event_type=str(
                getattr(event, "event_type", "")
            ),
            workspace_id=int(
                getattr(event, "workspace_id")
            ),
            claim_id=(
                int(getattr(event, "claim_id"))
                if getattr(event, "claim_id", None) is not None
                else None
            ),
            version_number=version_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            entity_type=entity_type,
            entity_id=resolved_claim_id,
            actor_id=getattr(event, "actor_id", None),
            actor_type=actor_type,
            old_state=getattr(event, "old_state", None),
            new_state=getattr(event, "new_state", None),
            old_visibility=getattr(
                event,
                "old_visibility",
                None,
            ),
            new_visibility=getattr(
                event,
                "new_visibility",
                None,
            ),
            claim_hash=getattr(
                event,
                "claim_hash",
                None,
            ),
            previous_claim_hash=previous_claim_hash,
            reason=getattr(
                event,
                "reason",
                None,
            ),
            summary=(
                f"{getattr(event, 'event_type', 'claim_event')} "
                f"for claim "
                f"{getattr(event, 'claim_id', 'unknown')}."
            ),
            source_system=source_system,
            source_event_id=source_event_id,
            metadata=event_metadata,
            commit=commit,
        )

    @staticmethod
    def _row_references_claim(
        row: Mapping[str, Any],
        *,
        claim_id: int,
        version_number: int | None,
    ) -> bool:
        """Claim attribution for canonical rows lacking a dedicated claim_id."""
        claim_text = str(int(claim_id))
        for field in ("claim_id", "root_claim_id", "parent_claim_id"):
            value = row.get(field)
            if value is not None:
                try:
                    if int(value) == int(claim_id):
                        row_version = row.get("version_number")
                        return version_number is None or row_version in (None, version_number)
                except (TypeError, ValueError):
                    pass

        metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        for key in (
            "claim_id", "claimId", "ucs_claim_id", "ucsClaimId",
            "root_claim_id", "rootClaimId", "parent_claim_id", "parentClaimId",
        ):
            if metadata.get(key) is not None and str(metadata.get(key)).strip() == claim_text:
                mv = metadata.get("version_number")
                return version_number is None or mv in (None, version_number, str(version_number))

        entity_type = str(row.get("entity_type") or "").lower()
        event_type = str(row.get("event_type") or "").lower()
        entity_id = str(row.get("entity_id") or "")
        tokens = _claim_id_tokens(entity_id)
        if claim_text not in tokens or ("claim" not in entity_type and "claim" not in event_type):
            return False

        if version_number is None:
            return True
        parts = re.split(r"[^A-Za-z0-9]+", entity_id)
        for idx, part in enumerate(parts):
            if part == claim_text and idx + 1 < len(parts) and parts[idx + 1].isdigit():
                return int(parts[idx + 1]) == int(version_number)
        return True


    def list_events(
        self,
        *,
        workspace_id: int,
        claim_id: int | None = None,
        version_number: int | None = None,
        event_category: str | None = None,
        event_type: str | None = None,
        limit: int = 100,
        before_id: int | None = None,
        include_legacy: bool = True,
    ) -> list[dict[str, Any]]:
        """Read the canonical UCSA ledger and, for claim-scoped reads, compatible legacy audit history.

        The merge is deliberately bounded and claim-scoped. Legacy workspace-wide events are
        never pulled into a claim merely because they occurred in the same workspace; a legacy
        event must explicitly reference the claim through its entity or metadata.
        """
        limit = max(1, min(int(limit), 500))
        workspace = int(workspace_id)
        category_filter = str(event_category).strip().upper() if event_category else None
        type_filter = str(event_type).strip().lower() if event_type else None

        query = self.db.query(UCSAuditEvent).filter(
            UCSAuditEvent.workspace_id == workspace
        )
        if claim_id is not None:
            query = query.filter(UCSAuditEvent.claim_id == int(claim_id))
        if version_number is not None:
            query = query.filter(UCSAuditEvent.version_number == int(version_number))
        if category_filter:
            query = query.filter(UCSAuditEvent.event_category == category_filter)
        if type_filter:
            query = query.filter(UCSAuditEvent.event_type == type_filter)
        if before_id is not None:
            query = query.filter(UCSAuditEvent.id < int(before_id))

        # Fetch enough rows from each source to merge by recency before applying the final limit.
        fetch_limit = max(limit * 2, limit)
        canonical_rows = query.order_by(
            desc(UCSAuditEvent.occurred_at), desc(UCSAuditEvent.id)
        ).limit(fetch_limit).all()

        # Compatibility path for legacy V2 rows where claim_id was not populated
        # but the claim/version is explicitly carried by the entity or metadata.
        if claim_id is not None:
            existing_ids = {int(getattr(row, "id", 0)) for row in canonical_rows}
            fallback_rows = (
                self.db.query(UCSAuditEvent)
                .filter(UCSAuditEvent.workspace_id == workspace)
                .order_by(desc(UCSAuditEvent.occurred_at), desc(UCSAuditEvent.id))
                .limit(min(max(fetch_limit * 4, 100), 2000))
                .all()
            )
            for row in fallback_rows:
                if int(getattr(row, "id", 0)) in existing_ids or row.claim_id is not None:
                    continue
                payload = serialize_v2_audit_event(row)
                if self._row_references_claim(payload, claim_id=int(claim_id), version_number=version_number):
                    canonical_rows.append(row)
                    existing_ids.add(int(getattr(row, "id", 0)))
                if len(canonical_rows) >= fetch_limit:
                    break

        merged: list[dict[str, Any]] = []
        for row in canonical_rows:
            payload = serialize_v2_audit_event(row)
            payload.update(
                {
                    "audit_stream": "UCS_AUDIT_LEDGER",
                    "audit_source": "CANONICAL_UCS_AUDIT",
                    "evidence_type": "audit_event",
                    "origin": "REGISTRY_DERIVED",
                    "source_engine": "UCS_AUDIT_LEDGER",
                }
            )
            merged.append(payload)

        if include_legacy and AuditEvent is not None:
            legacy_query = self.db.query(AuditEvent).filter(
                AuditEvent.workspace_id == str(workspace)
            )

            # A claim-scoped transparency read must never hydrate unrelated workspace history.
            if claim_id is not None:
                legacy_candidates = legacy_query.order_by(desc(AuditEvent.created_at), desc(AuditEvent.id)).limit(fetch_limit * 2).all()
                for legacy_event in legacy_candidates:
                    if not _legacy_references_claim(
                        legacy_event,
                        claim_id=int(claim_id),
                        version_number=version_number,
                    ):
                        continue
                    payload = _legacy_event_row(
                        legacy_event,
                        claim_id=int(claim_id),
                        version_number=version_number,
                    )
                    if category_filter and payload["event_category"] != category_filter:
                        continue
                    if type_filter and payload["event_type"] != type_filter:
                        continue
                    merged.append(payload)
            else:
                # Workspace-level consumers are allowed to see the complete legacy workspace stream.
                for legacy_event in legacy_query.order_by(
                    desc(AuditEvent.created_at), desc(AuditEvent.id)
                ).limit(fetch_limit).all():
                    payload = _legacy_event_row(
                        legacy_event,
                        claim_id=None,
                        version_number=version_number,
                    )
                    if category_filter and payload["event_category"] != category_filter:
                        continue
                    if type_filter and payload["event_type"] != type_filter:
                        continue
                    payload["claim_id"] = None
                    payload["version_number"] = None
                    merged.append(payload)

        # Stable merge and source-aware deduplication. IDs from the two physical ledgers are
        # independent, so the source stream is part of the identity key.
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for payload in sorted(
            merged,
            key=lambda item: (_sort_datetime_key(item.get("occurred_at")), int(item.get("id") or 0)),
            reverse=True,
        ):
            source = str(payload.get("audit_stream") or payload.get("source_system") or "UNKNOWN")
            event_key = payload.get("source_event_id") or payload.get("id") or repr(payload)
            key = f"{source}:{event_key}"
            if key in seen:
                continue
            seen.add(key)
            deduped.append(payload)
            if len(deduped) >= limit:
                break

        return deduped

    def list_claim_audit_streams(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
        limit: int = 500,
    ) -> Mapping[str, list[dict[str, Any]]]:
        """Return the two claim-scoped audit streams without collapsing their semantics."""
        rows = self.list_events(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            limit=limit,
            include_legacy=True,
        )
        return {
            "UCS_AUDIT_LEDGER": [
                row for row in rows if row.get("audit_stream") == "UCS_AUDIT_LEDGER"
            ],
            "LEGACY_AUDIT_EVENTS": [
                row for row in rows if row.get("audit_stream") == "LEGACY_AUDIT_EVENTS"
            ],
        }

    def get_event(self, *, workspace_id: int, event_id: int) -> dict[str, Any] | None:
        row = (
            self.db.query(UCSAuditEvent)
            .filter(
                UCSAuditEvent.id == int(event_id),
                UCSAuditEvent.workspace_id == int(workspace_id),
            )
            .first()
        )
        if row is not None:
            payload = serialize_v2_audit_event(row)
            payload.update(
                {
                    "audit_stream": "UCS_AUDIT_LEDGER",
                    "audit_source": "CANONICAL_UCS_AUDIT",
                    "evidence_type": "audit_event",
                    "origin": "REGISTRY_DERIVED",
                    "source_engine": "UCS_AUDIT_LEDGER",
                }
            )
            return payload

        if AuditEvent is not None:
            legacy = (
                self.db.query(AuditEvent)
                .filter(
                    AuditEvent.id == int(event_id),
                    AuditEvent.workspace_id == str(int(workspace_id)),
                )
                .first()
            )
            if legacy is not None:
                return _legacy_event_row(
                    legacy,
                    claim_id=None,
                    version_number=None,
                )

        return None

    @staticmethod
    def _normalize_datetime(value: datetime | str | None) -> datetime:
        if value is None:
            return _utcnow()
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)


# Stable alias matching the surrounding service naming convention.
AuditService = UCSSAuditService
