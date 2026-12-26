from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import text

from .events.case_event_handlers import append_event
from .policies.access_policy import require_case_access
from .policies.lifecycle_policy import validate_iis01_transition
from .repositories.case_repository import CaseRepository
from .services.intake_triage import IntakeTriageService
from .models import InvestigationCase


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (dict, list, tuple, set)):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, set):
        values = [_jsonable(item) for item in value]
        return sorted(values, key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.isoformat()
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _trigger_key(
    *,
    workspace_id: int,
    claim_id: int | None,
    version_number: int | None,
    conflicts: list[Mapping[str, Any]],
    calculation_run_id: str | None,
) -> str:
    """Retain the deterministic legacy helper imported by application startup/tests."""
    payload = {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "calculation_run_id": calculation_run_id,
        "conflicts": conflicts,
    }
    raw = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class InvestigationCenterError(RuntimeError):
    """IIS persistence/governance failure."""


class InvestigationCenterService:
    """Compatibility facade for the modular IIS V2 service package.

    New cases must enter through a governed referral/intake/triage operation.
    The historic automatic materialization hook remains import-compatible but
    deliberately no longer manufactures investigations or findings.
    """

    VERSION = "2.1.0"

    def __init__(self, db) -> None:
        self.db = db
        self.cases = CaseRepository(db)
        self.intake_triage = IntakeTriageService(db)

    def open_from_reasoning(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
        calculation_run_id: str | None,
        reasoning_context: Any,
        actor_id: str | None = None,
    ) -> list[InvestigationCase]:
        raise InvestigationCenterError(
            "Automatic investigation creation from reasoning/materialization is disabled. "
            "Submit a governed IIS referral, create an intake and complete triage instead."
        )

    def get(self, *, workspace_id: int, investigation_id: str) -> InvestigationCase:
        row = self.cases.get_case(workspace_id=workspace_id, investigation_id=investigation_id)
        return InvestigationCase(
            investigation_id=str(row["investigation_id"]),
            workspace_id=int(row["workspace_id"]),
            claim_id=row.get("claim_id"),
            version_number=row.get("version_number"),
            calculation_run_id=row.get("calculation_run_id"),
            case_type=row["case_type"],
            status=row["status"],
            materiality=row["materiality"],
            trigger_source=row["trigger_source"],
            trigger_key=row["trigger_key"],
            title=row["title"],
            summary=row["summary"],
            detected_at=_iso(row["detected_at"]),
            actor_id=row.get("actor_id"),
            metadata=row.get("metadata_json") or {},
        )

    def list(
        self,
        *,
        workspace_id: int,
        status: str | None = None,
        claim_id: int | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Unscoped legacy reads are intentionally unavailable; use list_accessible."""
        raise InvestigationCenterError("Use list_accessible with the authenticated principal")

    def list_accessible(
        self,
        *,
        workspace_id: int,
        principal_id: str,
        status: str | None = None,
        claim_id: int | None = None,
        limit: int = 50,
        subject_reference: dict[str, Any] | None = None,
        version_number: int | None = None,
    ) -> list[dict[str, Any]]:
        return self.cases.list_accessible(
            workspace_id=workspace_id,
            principal_id=principal_id,
            status=status,
            claim_id=claim_id,
            limit=limit,
            subject_reference=subject_reference,
            version_number=version_number,
        )

    def set_status(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        status: str,
        actor_id: str | None = None,
        principal_id: str | None = None,
        purpose: str,
    ) -> dict[str, Any]:
        if not principal_id:
            raise InvestigationCenterError("Authenticated principal is required for case lifecycle changes")
        require_case_access(
            self.db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(principal_id),
            action="MANAGE_CASE",
            purpose=purpose,
        )
        # Lock and validate against the current state to prevent concurrent
        # requests from both applying a transition from the same old state.
        current = self.cases.get_case(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            for_update=True,
        )
        before, after = validate_iis01_transition(str(current["status"]), status)
        updated = self.cases.update_status(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            expected_status=before,
            status=after,
            actor_user_id=actor_id or principal_id,
        )
        append_event(
            self.db,
            workspace_id=workspace_id,
            aggregate_type="CASE",
            aggregate_id=investigation_id,
            investigation_id=investigation_id,
            event_type="CASE_LIFECYCLE_CHANGED",
            payload={"before": before, "after": after},
            actor_id=str(actor_id or principal_id),
            correlation_id=current.get("correlation_id"),
            causation_id=None,
        )
        self.db.commit()
        return updated

    def get_case_detail(self, *, workspace_id: int, investigation_id: str) -> dict[str, Any]:
        case = self.cases.get_case(workspace_id=workspace_id, investigation_id=investigation_id)
        findings = self.db.execute(
            text("""
                SELECT f.* FROM ttl_investigation_findings_v2 f
                JOIN ttl_investigation_cases_v2 c
                  ON c.investigation_id=f.investigation_id
                WHERE c.workspace_id=:workspace_id AND f.investigation_id=:id
                ORDER BY f.detected_at
            """),
            {"workspace_id": workspace_id, "id": investigation_id},
        ).mappings().all()
        remediations = self.db.execute(
            text("""
                SELECT r.* FROM ttl_investigation_remediations_v2 r
                JOIN ttl_investigation_cases_v2 c
                  ON c.investigation_id=r.investigation_id
                WHERE c.workspace_id=:workspace_id AND r.investigation_id=:id
                ORDER BY r.due_at NULLS LAST
            """),
            {"workspace_id": workspace_id, "id": investigation_id},
        ).mappings().all()
        events = self.db.execute(
            text("""
                SELECT * FROM ttl_investigation_events_v2
                WHERE workspace_id=:workspace_id AND aggregate_type='CASE' AND aggregate_id=:id
                ORDER BY event_sequence
            """),
            {"workspace_id": workspace_id, "id": investigation_id},
        ).mappings().all()
        return {
            "case": case,
            "findings": [dict(row) for row in findings],
            "remediations": [dict(row) for row in remediations],
            "events": [dict(row) for row in events],
        }
