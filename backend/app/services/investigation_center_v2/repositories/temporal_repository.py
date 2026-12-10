from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text


class TemporalRepository:
    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    def get_case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict[str, Any]:
        sql = "SELECT * FROM ttl_investigation_cases_v2 WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id"
        if for_update:
            sql += " FOR UPDATE"
        row = self.db.execute(text(sql), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if row is None:
            raise KeyError("Investigation not found")
        return dict(row)

    def get_scope_and_mandate(self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any]) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT s.scope_version_id, s.version_number AS scope_version_number,
                   s.scope_payload_json, s.scope_hash, s.mandate_id, s.mandate_version,
                   m.mandate_hash, m.status AS mandate_status
            FROM ttl_iis_scope_versions_v2 s
            JOIN ttl_iis_mandates_v2 m
              ON m.workspace_id=s.workspace_id AND m.investigation_id=s.investigation_id
             AND m.mandate_id=s.mandate_id AND m.mandate_version=s.mandate_version
            WHERE s.workspace_id=:workspace_id AND s.investigation_id=:investigation_id
              AND s.version_number=:scope_version AND s.status='APPROVED'
              AND m.mandate_version=:mandate_version AND m.status='APPROVED'
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "scope_version": int(case["current_scope_version"]),
            "mandate_version": int(case["current_mandate_version"]),
        }).mappings().first()
        if row is None:
            raise ValueError("Current approved mandate and scope records could not be resolved")
        return dict(row)

    def get_temporal_record(self, *, workspace_id: int, investigation_id: str, temporal_record_id: str) -> dict[str, Any]:
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_temporal_records_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND temporal_record_id=:temporal_record_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "temporal_record_id": temporal_record_id}).mappings().first()
        if row is None:
            raise KeyError("Temporal record not found")
        return dict(row)

    def list_temporal_records(self, *, workspace_id: int, investigation_id: str,
                              start_at=None, end_at=None, record_type: str | None = None,
                              limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        clauses = ["workspace_id=:workspace_id", "investigation_id=:investigation_id"]
        params: dict[str, Any] = {"workspace_id": workspace_id, "investigation_id": investigation_id,
                                  "limit": max(1, min(limit, 500)), "offset": max(0, offset)}
        if start_at is not None:
            clauses.append("COALESCE(event_occurred_at, effective_from, source_published_at, acquired_at, registered_at) >= :start_at")
            params["start_at"] = start_at
        if end_at is not None:
            clauses.append("COALESCE(event_occurred_at, effective_from, source_published_at, acquired_at, registered_at) <= :end_at")
            params["end_at"] = end_at
        if record_type:
            clauses.append("record_type=:record_type")
            params["record_type"] = record_type.upper()
        sql = (
            "SELECT * FROM ttl_iis_temporal_records_v2 WHERE " + " AND ".join(clauses) +
            " ORDER BY event_occurred_at NULLS LAST, effective_from NULLS LAST, created_at, temporal_record_id "
            "LIMIT :limit OFFSET :offset"
        )
        rows = self.db.execute(text(sql), params).mappings().all()
        return [dict(row) for row in rows]

    def evidence_availability_projection(self, *, workspace_id: int, investigation_id: str,
                                         start_at=None, end_at=None, limit: int = 500) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"workspace_id": workspace_id, "investigation_id": investigation_id,
                                  "limit": max(1, min(limit, 1000))}
        # Add optional timestamp predicates only when values are present. Keeping
        # NULL timestamps out of the SQL bind set avoids PostgreSQL's
        # AmbiguousParameter error for `:timestamp IS NULL` predicates.
        date_filters: list[str] = []
        if start_at is not None:
            date_filters.append("event_at >= :start_at")
            params["start_at"] = start_at
        if end_at is not None:
            date_filters.append("event_at <= :end_at")
            params["end_at"] = end_at
        where_clause = " AND ".join(["event_at IS NOT NULL", *date_filters])
        rows = self.db.execute(text("""
            WITH events AS (
                SELECT l.evidence_link_id AS source_record_id, l.canonical_evidence_id,
                       l.evidence_version, 'EVIDENCE_LINKED_TO_CASE'::text AS event_type,
                       l.linked_at AS event_at, 'IIS_EVIDENCE_LINK'::text AS source_domain,
                       l.evidence_hash AS source_hash
                FROM ttl_iis_evidence_links_v2 l
                WHERE l.workspace_id=:workspace_id AND l.investigation_id=:investigation_id
                UNION ALL
                SELECT l.evidence_link_id, l.canonical_evidence_id, l.evidence_version,
                       'REGISTRY_REGISTERED'::text,
                       CASE WHEN (l.registry_identity_snapshot_json->'provenance_reference'->>'registered_at')
                                  ~ '^\\d{4}-\\d{2}-\\d{2}T'
                            THEN (l.registry_identity_snapshot_json->'provenance_reference'->>'registered_at')::timestamptz
                            ELSE NULL END,
                       'EVIDENCE_REGISTRY'::text, l.evidence_hash
                FROM ttl_iis_evidence_links_v2 l
                WHERE l.workspace_id=:workspace_id AND l.investigation_id=:investigation_id
                UNION ALL
                SELECT a.acquisition_request_id, NULL::text, NULL::integer,
                       'IEC_REQUEST_SUBMITTED'::text, a.submitted_at, 'IEC_COORDINATION'::text, a.result_hash
                FROM ttl_iis_evidence_acquisition_requests_v2 a
                WHERE a.workspace_id=:workspace_id AND a.investigation_id=:investigation_id
                  AND a.submitted_at IS NOT NULL
                UNION ALL
                SELECT a.acquisition_request_id, NULL::text, NULL::integer,
                       'IEC_RESULT_RECEIVED'::text, a.completed_at, 'IEC_COORDINATION'::text, a.result_hash
                FROM ttl_iis_evidence_acquisition_requests_v2 a
                WHERE a.workspace_id=:workspace_id AND a.investigation_id=:investigation_id
                  AND a.completed_at IS NOT NULL
                UNION ALL
                SELECT p.preservation_record_id, p.canonical_evidence_id, p.evidence_version,
                       'PRESERVATION_ACTION_RECORDED'::text, p.created_at, 'IIS_PRESERVATION'::text, p.canonical_evidence_hash
                FROM ttl_iis_preservation_records_v2 p
                WHERE p.workspace_id=:workspace_id AND p.investigation_id=:investigation_id
                UNION ALL
                SELECT p.preservation_record_id, p.canonical_evidence_id, p.evidence_version,
                       'PRESERVATION_VERIFIED'::text, p.verified_at, 'IIS_PRESERVATION'::text, p.integrity_hash
                FROM ttl_iis_preservation_records_v2 p
                WHERE p.workspace_id=:workspace_id AND p.investigation_id=:investigation_id
                  AND p.verified_at IS NOT NULL
                UNION ALL
                SELECT d.derived_request_id, d.canonical_evidence_id, d.evidence_version,
                       'DERIVED_ARTIFACT_REGISTERED'::text, d.registry_linked_at, 'EVIDENCE_REGISTRY'::text, d.evidence_hash
                FROM ttl_iis_derived_artifact_requests_v2 d
                WHERE d.workspace_id=:workspace_id AND d.investigation_id=:investigation_id
                  AND d.registry_linked_at IS NOT NULL
            )
            SELECT source_record_id, canonical_evidence_id, evidence_version, event_type,
                   event_at, source_domain, source_hash
            FROM events
            WHERE __EVENT_FILTER__
            ORDER BY event_at, event_type, source_record_id
            LIMIT :limit
        """.replace("__EVENT_FILTER__", where_clause)), params).mappings().all()
        return [dict(row) for row in rows]

    def list_windows(self, *, workspace_id: int, investigation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_temporal_windows_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY starts_at, window_type LIMIT :limit
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "limit": max(1, min(limit, 500))}).mappings().all()
        return [dict(row) for row in rows]

    def list_strategy_lifecycle(self, *, workspace_id: int, investigation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_strategy_lifecycle_segments_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY starts_at, created_at LIMIT :limit
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "limit": max(1, min(limit, 500))}).mappings().all()
        return [dict(row) for row in rows]

    def list_reconstructions(self, *, workspace_id: int, investigation_id: str,
                             temporal_record_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"workspace_id": workspace_id, "investigation_id": investigation_id,
                                  "limit": max(1, min(limit, 500))}
        clause = ""
        if temporal_record_id:
            clause = " AND temporal_record_id=:temporal_record_id"
            params["temporal_record_id"] = temporal_record_id
        rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_temporal_reconstructions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """ + clause + " ORDER BY created_at DESC LIMIT :limit"), params).mappings().all()
        return [dict(row) for row in rows]

    def list_replays(self, *, workspace_id: int, investigation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        """List bounded, case-scoped replay metadata for authorized record selectors.

        Replay payloads and replay item contents remain in their owning records; this
        projection exposes only the metadata needed to identify an existing replay.
        """
        rows = self.db.execute(text("""
            SELECT replay_id, as_of_cutoff, cutoff_timezone, cutoff_granularity,
                   knowledge_basis, methodology_name, methodology_version,
                   market_context_snapshot_id, replay_status, selected_input_count,
                   eligible_input_count, excluded_input_count, unresolved_input_count,
                   snapshot_hash, created_at
            FROM ttl_iis_historical_replays_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY as_of_cutoff DESC, created_at DESC, replay_id
            LIMIT :limit
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "limit": max(1, min(limit, 500)),
        }).mappings().all()
        return [dict(row) for row in rows]

    def list_replay_items(self, *, workspace_id: int, investigation_id: str, replay_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(text("""
            SELECT * FROM ttl_iis_historical_replay_items_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND replay_id=:replay_id
            ORDER BY input_type, source_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id, "replay_id": replay_id}).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["TemporalRepository"]
