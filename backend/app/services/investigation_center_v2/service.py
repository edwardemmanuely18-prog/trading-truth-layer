from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from .models import InvestigationCase


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (dict, list, tuple, set)):
        try:
            return value.value
        except Exception:
            pass
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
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
    payload = {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "calculation_run_id": calculation_run_id,
        "conflicts": conflicts,
    }
    raw = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class InvestigationCenterError(RuntimeError):
    """IIS persistence/governance failure."""


class InvestigationCenterService:
    """V2 IIS control plane for unexplained evidence variance.

    IIS records observations, investigation state, findings and remediation.
    It never labels an anomaly as fraud and never mutates source evidence.
    """

    VERSION = "2.0"

    def __init__(self, db) -> None:
        self.db = db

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
        reconciliation = _value(reasoning_context, "reconciliation_context", default=None)
        conflicts = list(_value(reconciliation, "conflicts", default=()) or ())

        candidates: list[dict[str, Any]] = []
        for conflict in conflicts:
            status = str(_value(conflict, "status", default="UNRESOLVED") or "UNRESOLVED").upper()
            materiality = str(_value(conflict, "materiality", default="UNKNOWN") or "UNKNOWN").upper()
            if status not in {"UNRESOLVED", "OPEN", "UNKNOWN"}:
                continue
            if materiality not in {"MATERIAL", "UNKNOWN"}:
                continue
            candidates.append(
                {
                    "conflict_id": str(_value(conflict, "conflict_id", default=f"conflict:{uuid4()}")),
                    "evidence_ids": [str(x) for x in (_value(conflict, "evidence_ids", default=()) or ())],
                    "dimension": str(_value(conflict, "dimension", default="UNKNOWN")),
                    "status": status,
                    "materiality": materiality,
                    "details": _jsonable(_value(conflict, "details", default={}) or {}),
                }
            )

        if not candidates:
            return []

        trigger_key = _trigger_key(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            conflicts=candidates,
            calculation_run_id=calculation_run_id,
        )

        existing = self.db.execute(
            text("""
                SELECT investigation_id
                FROM ttl_investigation_cases_v2
                WHERE workspace_id=:workspace_id AND trigger_key=:trigger_key
                LIMIT 1
            """),
            {"workspace_id": workspace_id, "trigger_key": trigger_key},
        ).mappings().first()
        if existing:
            return [
                self.get(
                    workspace_id=workspace_id,
                    investigation_id=str(existing["investigation_id"]),
                )
            ]

        now = _utc()
        investigation_id = f"iis:{uuid4()}"
        materiality = "MATERIAL" if any(
            item["materiality"] == "MATERIAL" for item in candidates
        ) else "UNKNOWN"
        title = "Unexplained evidence variance requires investigation"
        summary = (
            f"{len(candidates)} unresolved reconciliation conflict(s) were observed during "
            "claim materialization. IIS records the observation for triage; it does not infer "
            "misconduct or fraud."
        )

        self.db.execute(
            text("""
                INSERT INTO ttl_investigation_cases_v2
                (investigation_id, workspace_id, claim_id, version_number,
                 calculation_run_id, case_type, status, materiality, trigger_source,
                 trigger_key, title, summary, detected_at, actor_id, metadata_json)
                VALUES
                (:id, :workspace_id, :claim_id, :version_number,
                 :calculation_run_id, 'EVIDENCE_VARIANCE', 'TRIAGE', :materiality,
                 'EVIDENCE_REASONING', :trigger_key, :title, :summary,
                 :detected_at, :actor_id, :metadata)
            """),
            {
                "id": investigation_id,
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "calculation_run_id": calculation_run_id,
                "materiality": materiality,
                "trigger_key": trigger_key,
                "title": title,
                "summary": summary,
                "detected_at": now,
                "actor_id": actor_id,
                "metadata": json.dumps({"conflicts": candidates}),
            },
        )

        for conflict in candidates:
            finding_id = f"finding:{uuid4()}"
            details = conflict["details"] if isinstance(conflict["details"], Mapping) else {}
            statement = (
                f"Unreconciled {conflict['dimension']} variance between evidence records "
                f"{', '.join(conflict['evidence_ids'])}. The observation remains unresolved "
                "pending investigation."
            )
            self.db.execute(
                text("""
                    INSERT INTO ttl_investigation_findings_v2
                    (finding_id, investigation_id, finding_type, status, materiality,
                     statement, evidence_refs_json, detected_at, metadata_json)
                    VALUES
                    (:id, :investigation_id, 'RECONCILIATION_VARIANCE', 'OPEN',
                     :materiality, :statement, :evidence_refs, :detected_at, :metadata)
                """),
                {
                    "id": finding_id,
                    "investigation_id": investigation_id,
                    "materiality": conflict["materiality"],
                    "statement": statement,
                    "evidence_refs": json.dumps(conflict["evidence_ids"]),
                    "detected_at": now,
                    "metadata": json.dumps(
                        {
                            "conflict_id": conflict["conflict_id"],
                            "dimension": conflict["dimension"],
                            "details": details,
                        }
                    ),
                },
            )

        self._event(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            event_type="INVESTIGATION_OPENED",
            payload={"trigger_key": trigger_key, "candidate_count": len(candidates)},
            actor_id=actor_id,
        )
        self.db.commit()
        return [self.get(workspace_id=workspace_id, investigation_id=investigation_id)]

    def _event(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        event_type: str,
        payload: Mapping[str, Any],
        actor_id: str | None,
    ) -> None:
        self.db.execute(
            text("""
                INSERT INTO ttl_investigation_events_v2
                (event_id, workspace_id, investigation_id, event_type,
                 actor_id, payload_json, occurred_at)
                VALUES
                (:event_id, :workspace_id, :investigation_id, :event_type,
                 :actor_id, :payload, :occurred_at)
            """),
            {
                "event_id": f"iis-event:{uuid4()}",
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "event_type": event_type,
                "actor_id": actor_id,
                "payload": json.dumps(_jsonable(dict(payload))),
                "occurred_at": _utc(),
            },
        )

    def get(self, *, workspace_id: int, investigation_id: str) -> InvestigationCase:
        row = self.db.execute(
            text("SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id"),
            {"workspace_id": workspace_id, "investigation_id": investigation_id},
        ).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return InvestigationCase(
            investigation_id=str(row["investigation_id"]),
            workspace_id=int(row["workspace_id"]),
            claim_id=row["claim_id"],
            version_number=row["version_number"],
            calculation_run_id=row["calculation_run_id"],
            case_type=row["case_type"],
            status=row["status"],
            materiality=row["materiality"],
            trigger_source=row["trigger_source"],
            trigger_key=row["trigger_key"],
            title=row["title"],
            summary=row["summary"],
            detected_at=_iso(row["detected_at"]),
            actor_id=row["actor_id"],
            metadata=row["metadata_json"] or {},
        )

    def list(
        self,
        *,
        workspace_id: int,
        status: str | None = None,
        claim_id: int | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses = ["workspace_id=:workspace_id"]
        params: dict[str, Any] = {
            "workspace_id": workspace_id,
            "limit": max(1, min(limit, 200)),
        }
        if status:
            clauses.append("status=:status")
            params["status"] = status.upper()
        if claim_id is not None:
            clauses.append("claim_id=:claim_id")
            params["claim_id"] = claim_id
        rows = self.db.execute(
            text(
                f"SELECT * FROM ttl_investigation_cases_v2 WHERE {' AND '.join(clauses)} "
                "ORDER BY detected_at DESC LIMIT :limit"
            ),
            params,
        ).mappings().all()
        return [dict(row) for row in rows]

    def set_status(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        status: str,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        allowed = {"OPEN", "TRIAGE", "IN_REVIEW", "REMEDIATION", "RESOLVED", "CLOSED", "REOPENED"}
        target = status.upper()
        if target not in allowed:
            raise ValueError("Unsupported investigation status")
        current = self.get(workspace_id=workspace_id, investigation_id=investigation_id)
        self.db.execute(
            text("""
                UPDATE ttl_investigation_cases_v2
                SET status=:status, updated_at=:updated_at
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            """),
            {
                "status": target,
                "updated_at": _utc(),
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
            },
        )
        self._event(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            event_type="STATUS_CHANGED",
            payload={"before": current.status, "after": target},
            actor_id=actor_id,
        )
        self.db.commit()
        row = self.db.execute(
            text("SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id"),
            {"workspace_id": workspace_id, "investigation_id": investigation_id},
        ).mappings().first()
        return dict(row)
