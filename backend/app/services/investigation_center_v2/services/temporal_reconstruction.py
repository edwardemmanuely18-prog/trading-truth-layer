from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.referral import canonical_json
from app.services.investigation_center_v2.contracts.temporal import (
    TemporalValidationError, classify_availability, normalize_reconstruction,
    normalize_replay_request, normalize_strategy_segment, normalize_temporal_record,
    normalize_windows,
)
from app.services.investigation_center_v2.domain.temporal import (
    TemporalReconstructionConflict, replay_status, temporal_event_projection,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.integrations.market_environment_temporal import (
    MarketEnvironmentTemporalAdapter, MarketEnvironmentTemporalUnavailable,
)
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.policies.temporal_policy import (
    TemporalPolicyConflict, require_authorized_temporal_case, require_no_causal_claim,
    require_same_case_scope,
)
from app.services.investigation_center_v2.repositories.temporal_repository import TemporalRepository


class TemporalReconstructionService:
    VERSION = "1.0.0"
    MAX_REPLAY_INPUTS = 1000

    def __init__(self, db, *, market_environment_adapter: MarketEnvironmentTemporalAdapter | None = None) -> None:
        self.db = db
        self.repo = TemporalRepository(db)
        self.market_environment = market_environment_adapter or MarketEnvironmentTemporalAdapter(db)

    def _access(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                action: str, purpose: str) -> dict[str, Any]:
        return require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )

    def _case_context(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=for_update)
        require_authorized_temporal_case(case)
        scope = self.repo.get_scope_and_mandate(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        return case, scope

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    @staticmethod
    def _hash(value: Any) -> str:
        return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()

    @staticmethod
    def _row(row: Mapping[str, Any]) -> dict[str, Any]:
        return dict(row)

    def create_record(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                      actor_id: str, purpose: str) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_TEMPORAL", purpose=purpose)
        require_no_causal_claim(payload)
        normalized = normalize_temporal_record(payload)
        case, scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if normalized.get("supersedes_record_id"):
            prior = self.repo.get_temporal_record(
                workspace_id=workspace_id, investigation_id=investigation_id,
                temporal_record_id=str(normalized["supersedes_record_id"]),
            )
            require_same_case_scope(prior, case)
        request_doc = {
            **{key: value for key, value in normalized.items() if key != "idempotency_key"},
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
        }
        payload_hash = self._hash(request_doc)
        existing = self.db.execute(text("""
            SELECT temporal_record_id, payload_hash FROM ttl_iis_temporal_records_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": normalized["idempotency_key"]}).mappings().first()
        if existing:
            if str(existing["payload_hash"]) != payload_hash:
                raise TemporalReconstructionConflict("Temporal record idempotency key was reused with a different payload")
            return self.repo.get_temporal_record(workspace_id=workspace_id, investigation_id=investigation_id,
                                                 temporal_record_id=str(existing["temporal_record_id"]))

        temporal_record_id = f"iis-temporal:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_temporal_records_v2 (
                temporal_record_id, workspace_id, investigation_id, mandate_id, mandate_version,
                scope_version_id, scope_version_number, record_type, title, description,
                source_domain, source_event_id, canonical_reference_json, source_timezone,
                event_time_precision, event_occurred_at, effective_from, effective_to,
                observation_period_start, observation_period_end, source_published_at,
                source_as_of_at, source_vintage_date, acquired_at, registered_at, processed_at,
                analyzed_at, epistemic_support, evidence_condition, processing_lifecycle,
                safe_context_json, supersedes_record_id, idempotency_key, payload_hash,
                created_by_user_id, created_at
            ) VALUES (
                :temporal_record_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                :scope_version_id, :scope_version_number, :record_type, :title, :description,
                :source_domain, :source_event_id, CAST(:canonical_reference_json AS JSONB), :source_timezone,
                :event_time_precision, :event_occurred_at, :effective_from, :effective_to,
                :observation_period_start, :observation_period_end, :source_published_at,
                :source_as_of_at, :source_vintage_date, :acquired_at, :registered_at, :processed_at,
                :analyzed_at, :epistemic_support, :evidence_condition, :processing_lifecycle,
                CAST(:safe_context_json AS JSONB), :supersedes_record_id, :idempotency_key, :payload_hash,
                :created_by_user_id, :created_at
            )
        """), {
            "temporal_record_id": temporal_record_id, "workspace_id": workspace_id,
            "investigation_id": investigation_id, "mandate_id": scope["mandate_id"],
            "mandate_version": int(scope["mandate_version"]), "scope_version_id": scope["scope_version_id"],
            "scope_version_number": int(scope["scope_version_number"]), "record_type": normalized["record_type"],
            "title": normalized["title"], "description": normalized["description"],
            "source_domain": normalized["source_domain"], "source_event_id": normalized["source_event_id"],
            "canonical_reference_json": self._json(normalized["canonical_reference"]),
            "source_timezone": normalized["source_timezone"], "event_time_precision": normalized["event_time_precision"],
            **{key: normalized[key] for key in (
                "event_occurred_at", "effective_from", "effective_to", "observation_period_start",
                "observation_period_end", "source_published_at", "source_as_of_at", "source_vintage_date",
                "acquired_at", "registered_at", "processed_at", "analyzed_at", "epistemic_support",
                "evidence_condition", "processing_lifecycle",
            )},
            "safe_context_json": self._json(normalized["safe_context"]),
            "supersedes_record_id": normalized["supersedes_record_id"],
            "idempotency_key": normalized["idempotency_key"], "payload_hash": payload_hash,
            "created_by_user_id": str(actor_id), "created_at": datetime.now(timezone.utc),
        })
        event = append_event(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            aggregate_type="CASE", aggregate_id=investigation_id,
            event_type="TEMPORAL_RECORD_RECORDED",
            payload={"temporal_record_id": temporal_record_id, "record_type": normalized["record_type"],
                     "payload_hash": payload_hash, "scope_version_number": int(scope["scope_version_number"]),
                     "supersedes_record_id": normalized["supersedes_record_id"]},
            actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or "") or None,
            causation_id=normalized["source_event_id"], idempotency_key=f"temporal-record:{normalized['idempotency_key']}",
        )
        self.db.commit()
        result = self.repo.get_temporal_record(workspace_id=workspace_id, investigation_id=investigation_id,
                                               temporal_record_id=temporal_record_id)
        result["event"] = event
        return result

    def create_windows(self, *, workspace_id: int, investigation_id: str, temporal_record_id: str,
                       payload: Mapping[str, Any], actor_id: str, purpose: str) -> list[dict[str, Any]]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_TEMPORAL", purpose=purpose)
        case, scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        anchor = self.repo.get_temporal_record(workspace_id=workspace_id, investigation_id=investigation_id,
                                               temporal_record_id=temporal_record_id)
        require_same_case_scope(anchor, case)
        normalized = normalize_windows(payload)
        key = str(payload.get("idempotency_key") or "").strip()
        if len(key) < 8:
            raise TemporalValidationError("idempotency_key is required for episode windows")
        request_hash = self._hash({"temporal_record_id": temporal_record_id, "windows": normalized})
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                        {"k": f"iis-temporal-windows:{workspace_id}:{investigation_id}:{temporal_record_id}"})
        replay_rows = self.db.execute(text("""
            SELECT window_id, window_type, starts_at, ends_at, timezone, calendar_code,
                   methodology_name, methodology_version, allow_overlap, overlap_reason,
                   payload_hash
            FROM ttl_iis_temporal_windows_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND temporal_record_id=:temporal_record_id AND idempotency_key LIKE :key_prefix
            ORDER BY window_type
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "temporal_record_id": temporal_record_id, "key_prefix": f"{key}:%"}).mappings().all()
        if replay_rows:
            if any(str(row.get("payload_hash") or "") != request_hash for row in replay_rows):
                raise TemporalReconstructionConflict("Episode-window idempotency key was reused with a different payload")
            return [dict(row) for row in replay_rows]
        existing = self.db.execute(text("""
            SELECT window_type, starts_at, ends_at, allow_overlap, overlap_reason
            FROM ttl_iis_temporal_windows_v2 WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id AND temporal_record_id=:temporal_record_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "temporal_record_id": temporal_record_id}).mappings().all()
        for new in normalized:
            for old in existing:
                overlaps = new["starts_at"] < old["ends_at"] and old["starts_at"] < new["ends_at"]
                if overlaps and not (new["allow_overlap"] and old["allow_overlap"] and new["overlap_reason"] and old["overlap_reason"]):
                    raise TemporalReconstructionConflict("New episode window overlaps an existing window without bilateral rationale")
        created = []
        for item in normalized:
            window_id = f"iis-window:{uuid4()}"
            self.db.execute(text("""
                INSERT INTO ttl_iis_temporal_windows_v2 (
                    window_id, workspace_id, investigation_id, temporal_record_id,
                    mandate_id, mandate_version, scope_version_id, scope_version_number,
                    window_type, starts_at, ends_at, timezone, calendar_code,
                    boundary_semantics, methodology_name, methodology_version,
                    allow_overlap, overlap_reason, idempotency_key, payload_hash, created_by_user_id, created_at
                ) VALUES (
                    :window_id, :workspace_id, :investigation_id, :temporal_record_id,
                    :mandate_id, :mandate_version, :scope_version_id, :scope_version_number,
                    :window_type, :starts_at, :ends_at, :timezone, :calendar_code,
                    'START_INCLUSIVE_END_EXCLUSIVE', :methodology_name, :methodology_version,
                    :allow_overlap, :overlap_reason, :idempotency_key, :payload_hash, :created_by_user_id, :created_at
                )
            """), {
                "window_id": window_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "temporal_record_id": temporal_record_id, "mandate_id": scope["mandate_id"],
                "mandate_version": int(scope["mandate_version"]), "scope_version_id": scope["scope_version_id"],
                "scope_version_number": int(scope["scope_version_number"]), **item,
                "idempotency_key": f"{key}:{item['window_type']}", "payload_hash": request_hash,
                "created_by_user_id": str(actor_id), "created_at": datetime.now(timezone.utc),
            })
            created.append({"window_id": window_id, **item})
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                     aggregate_type="CASE", aggregate_id=investigation_id, event_type="TEMPORAL_WINDOWS_CREATED",
                     payload={"temporal_record_id": temporal_record_id, "window_ids": [x["window_id"] for x in created],
                              "window_types": [x["window_type"] for x in created]}, actor_id=str(actor_id),
                     correlation_id=str(case.get("correlation_id") or "") or None)
        self.db.commit()
        return created

    def create_strategy_segment(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                                 actor_id: str, purpose: str) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_TEMPORAL", purpose=purpose)
        case, scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        normalized = normalize_strategy_segment(payload)
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                        {"k": f"iis-strategy-lifecycle:{workspace_id}:{investigation_id}:{self._hash(normalized['strategy_reference'])}"})
        idempotency_key = str(payload.get("idempotency_key") or "").strip()
        if len(idempotency_key) < 8:
            raise TemporalValidationError("idempotency_key is required for strategy lifecycle segments")
        reference_hash = self._hash(normalized["strategy_reference"])
        segment_hash = self._hash(normalized)
        existing_idempotent = self.db.execute(text("""
            SELECT segment_id, phase, starts_at, ends_at, strategy_reference_hash, payload_hash
            FROM ttl_iis_strategy_lifecycle_segments_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": idempotency_key}).mappings().first()
        if existing_idempotent:
            if str(existing_idempotent["payload_hash"]) != segment_hash:
                raise TemporalReconstructionConflict("Strategy lifecycle idempotency key was reused with a different payload")
            return dict(existing_idempotent)
        existing = self.db.execute(text("""
            SELECT phase, starts_at, ends_at FROM ttl_iis_strategy_lifecycle_segments_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND strategy_reference_hash=:strategy_reference_hash
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "strategy_reference_hash": reference_hash}).mappings().all()
        new_end = normalized["ends_at"] or datetime.max.replace(tzinfo=timezone.utc)
        for old in existing:
            old_end = old["ends_at"] or datetime.max.replace(tzinfo=timezone.utc)
            if normalized["starts_at"] < old_end and old["starts_at"] < new_end:
                raise TemporalReconstructionConflict("Strategy lifecycle segments for the same strategy cannot overlap")
        segment_id = f"iis-strategy-phase:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_strategy_lifecycle_segments_v2 (
                segment_id, workspace_id, investigation_id, mandate_id, mandate_version,
                scope_version_id, scope_version_number, strategy_reference_json,
                strategy_reference_hash, phase, starts_at, ends_at, timezone,
                methodology_name, methodology_version, rationale, epistemic_support,
                limitations_json, idempotency_key, payload_hash, created_by_user_id, created_at
            ) VALUES (
                :segment_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                :scope_version_id, :scope_version_number, CAST(:strategy_reference_json AS JSONB),
                :strategy_reference_hash, :phase, :starts_at, :ends_at, :timezone,
                :methodology_name, :methodology_version, :rationale, :epistemic_support,
                CAST(:limitations_json AS JSONB), :idempotency_key, :payload_hash, :created_by_user_id, :created_at
            )
        """), {
            "segment_id": segment_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
            "strategy_reference_json": self._json(normalized["strategy_reference"]),
            "strategy_reference_hash": reference_hash,
            **{key: normalized[key] for key in ("phase", "starts_at", "ends_at", "timezone", "methodology_name",
                                                "methodology_version", "rationale", "epistemic_support")},
            "limitations_json": self._json(normalized["limitations"]), "idempotency_key": idempotency_key,
            "payload_hash": segment_hash, "created_by_user_id": str(actor_id), "created_at": datetime.now(timezone.utc),
        })
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                     aggregate_type="CASE", aggregate_id=investigation_id, event_type="STRATEGY_LIFECYCLE_SEGMENT_RECORDED",
                     payload={"segment_id": segment_id, "phase": normalized["phase"],
                              "strategy_reference_hash": reference_hash}, actor_id=str(actor_id),
                     correlation_id=str(case.get("correlation_id") or "") or None)
        self.db.commit()
        return {"segment_id": segment_id, **normalized, "strategy_reference_hash": reference_hash}

    def create_reconstruction(self, *, workspace_id: int, investigation_id: str, temporal_record_id: str,
                              payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="RECONSTRUCT_TEMPORAL", purpose=purpose)
        require_no_causal_claim(payload)
        case, scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        anchor = self.repo.get_temporal_record(workspace_id=workspace_id, investigation_id=investigation_id,
                                               temporal_record_id=temporal_record_id)
        require_same_case_scope(anchor, case)
        normalized = normalize_reconstruction(payload)
        if normalized["epistemic_support"] not in {"OBSERVED_IN_SOURCE", "CALCULATED", "CORROBORATED", "INFERRED", "NOT_ESTABLISHED"}:
            raise TemporalValidationError("Unsupported reconstruction epistemic_support")
        for support_id in normalized["supporting_temporal_record_ids"]:
            support = self.repo.get_temporal_record(workspace_id=workspace_id, investigation_id=investigation_id,
                                                    temporal_record_id=support_id)
            require_same_case_scope(support, case)
        if normalized["reconstruction_type"] == "OBSERVED" and normalized["epistemic_support"] == "INFERRED":
            raise TemporalValidationError("An OBSERVED reconstruction cannot be labelled INFERRED")
        reconstruction_id = f"iis-reconstruction:{uuid4()}"
        idempotency_key = str(payload.get("idempotency_key") or "").strip()
        if len(idempotency_key) < 8:
            raise TemporalValidationError("idempotency_key is required for reconstruction artifacts")
        reconstruction_payload = {
            "temporal_record_id": temporal_record_id, **normalized,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
        }
        payload_hash = self._hash(reconstruction_payload)
        existing = self.db.execute(text("""
            SELECT reconstruction_id, payload_hash FROM ttl_iis_temporal_reconstructions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": idempotency_key}).mappings().first()
        if existing:
            if str(existing["payload_hash"]) != payload_hash:
                raise TemporalReconstructionConflict("Reconstruction idempotency key was reused with a different payload")
            return {"reconstruction_id": existing["reconstruction_id"], **normalized, "temporal_record_id": temporal_record_id}
        self.db.execute(text("""
            INSERT INTO ttl_iis_temporal_reconstructions_v2 (
                reconstruction_id, workspace_id, investigation_id, temporal_record_id,
                mandate_id, mandate_version, scope_version_id, scope_version_number,
                reconstruction_type, statement, methodology_name, methodology_version,
                assumptions_json, limitations_json, uncertainty_statement,
                supporting_temporal_record_ids_json, epistemic_support, evidence_condition,
                payload_hash, idempotency_key, created_by_user_id, created_at
            ) VALUES (
                :reconstruction_id, :workspace_id, :investigation_id, :temporal_record_id,
                :mandate_id, :mandate_version, :scope_version_id, :scope_version_number,
                :reconstruction_type, :statement, :methodology_name, :methodology_version,
                CAST(:assumptions_json AS JSONB), CAST(:limitations_json AS JSONB), :uncertainty_statement,
                CAST(:supporting_ids_json AS JSONB), :epistemic_support, :evidence_condition,
                :payload_hash, :idempotency_key, :created_by_user_id, :created_at
            )
        """), {
            "reconstruction_id": reconstruction_id, "workspace_id": workspace_id,
            "investigation_id": investigation_id, "temporal_record_id": temporal_record_id,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
            "reconstruction_type": normalized["reconstruction_type"], "statement": normalized["statement"],
            "methodology_name": normalized["methodology_name"], "methodology_version": normalized["methodology_version"],
            "assumptions_json": self._json(normalized["assumptions"]), "limitations_json": self._json(normalized["limitations"]),
            "uncertainty_statement": normalized["uncertainty_statement"],
            "supporting_ids_json": self._json(normalized["supporting_temporal_record_ids"]),
            "epistemic_support": normalized["epistemic_support"], "evidence_condition": normalized["evidence_condition"],
            "payload_hash": payload_hash, "idempotency_key": idempotency_key,
            "created_by_user_id": str(actor_id), "created_at": datetime.now(timezone.utc),
        })
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                     aggregate_type="CASE", aggregate_id=investigation_id, event_type="TEMPORAL_RECONSTRUCTION_RECORDED",
                     payload={"reconstruction_id": reconstruction_id, "temporal_record_id": temporal_record_id,
                              "reconstruction_type": normalized["reconstruction_type"], "payload_hash": payload_hash},
                     actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or "") or None)
        self.db.commit()
        return {"reconstruction_id": reconstruction_id, **normalized, "temporal_record_id": temporal_record_id,
                "payload_hash": payload_hash}

    def create_historical_replay(self, *, workspace_id: int, investigation_id: str,
                                 payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="RECONSTRUCT_TEMPORAL", purpose=purpose)
        case, scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        request = normalize_replay_request(payload)
        idempotency_key = str(payload.get("idempotency_key") or "").strip()
        if len(idempotency_key) < 8 or len(idempotency_key) > 256:
            raise TemporalValidationError("idempotency_key must contain 8 to 256 characters for historical replay")
        all_count = sum(len(request[key]) for key in ("temporal_record_ids", "evidence_link_ids", "market_observation_ids",
                                                       "market_state_snapshot_ids", "market_analytics_result_ids"))
        if all_count > self.MAX_REPLAY_INPUTS:
            raise TemporalValidationError(f"Historical replay is limited to {self.MAX_REPLAY_INPUTS} selected inputs")
        if request["temporal_record_ids"]:
            query_rows = self.db.execute(text("""
                SELECT * FROM ttl_iis_temporal_records_v2 WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id AND temporal_record_id = ANY(:ids)
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "ids": request["temporal_record_ids"]}).mappings().all()
            by_id = {str(row["temporal_record_id"]): dict(row) for row in query_rows}
            if set(request["temporal_record_ids"]) - set(by_id):
                raise TemporalReconstructionConflict("A selected temporal record is not part of this investigation")
        else:
            by_id = {}
        items: list[dict[str, Any]] = []
        cutoff = request["as_of_cutoff"]
        for record_id in request["temporal_record_ids"]:
            row = by_id[record_id]
            require_same_case_scope(row, case)
            result = classify_availability(
                knowledge_basis=request["knowledge_basis"], cutoff=cutoff,
                cutoff_granularity=request["cutoff_granularity"], cutoff_timezone=request["cutoff_timezone"],
                source_published_at=row.get("source_published_at"), source_vintage_date=row.get("source_vintage_date"),
                acquired_at=row.get("acquired_at"), registered_at=row.get("registered_at"),
                availability_basis=str((row.get("safe_context_json") or {}).get("availability_basis") or "UNKNOWN"),
            )
            canonical_reference = row.get("canonical_reference_json") or {}
            if isinstance(canonical_reference, str):
                try:
                    canonical_reference = json.loads(canonical_reference)
                except json.JSONDecodeError:
                    canonical_reference = {}
            items.append({"input_type": "IIS_TEMPORAL_RECORD", "source_id": record_id,
                          "source_version": str(canonical_reference.get("version") or canonical_reference.get("snapshot_id") or "UNKNOWN"),
                          "source_hash": str(row.get("payload_hash") or ""), **result})

        if request["evidence_link_ids"]:
            links = self.db.execute(text("""
                SELECT evidence_link_id, canonical_evidence_id, evidence_version, evidence_hash,
                       linked_at, registry_identity_snapshot_json
                FROM ttl_iis_evidence_links_v2 WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id AND evidence_link_id = ANY(:ids)
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "ids": request["evidence_link_ids"]}).mappings().all()
            link_by_id = {str(row["evidence_link_id"]): dict(row) for row in links}
            if set(request["evidence_link_ids"]) - set(link_by_id):
                raise TemporalReconstructionConflict("A selected canonical evidence link is not part of this investigation")
            for link_id in request["evidence_link_ids"]:
                row = link_by_id[link_id]
                snap = row.get("registry_identity_snapshot_json") or {}
                source_context = snap.get("source_context") if isinstance(snap, Mapping) else {}
                source_context = source_context if isinstance(source_context, Mapping) else {}
                provenance = snap.get("provenance_reference") if isinstance(snap, Mapping) else {}
                provenance = provenance if isinstance(provenance, Mapping) else {}
                published_value = source_context.get("source_published_at") or source_context.get("published_at")
                published_at = None
                if published_value:
                    try:
                        candidate = datetime.fromisoformat(str(published_value).replace("Z", "+00:00"))
                        if candidate.tzinfo is not None and candidate.utcoffset() is not None:
                            published_at = candidate
                    except (TypeError, ValueError):
                        published_at = None
                vintage = source_context.get("source_vintage_date") or source_context.get("vintage_date")
                vintage_date = None
                if vintage:
                    try:
                        from datetime import date as _date
                        vintage_date = _date.fromisoformat(str(vintage)[:10])
                    except (TypeError, ValueError):
                        vintage_date = None
                registered_at = None
                for time_value in (provenance.get("registered_at"), source_context.get("registered_at")):
                    if time_value:
                        try:
                            candidate = datetime.fromisoformat(str(time_value).replace("Z", "+00:00"))
                            if candidate.tzinfo is not None and candidate.utcoffset() is not None:
                                registered_at = candidate
                                break
                        except (TypeError, ValueError):
                            pass
                acquired_at = None
                acquired_value = source_context.get("acquired_at") or provenance.get("acquired_at")
                if acquired_value:
                    try:
                        candidate = datetime.fromisoformat(str(acquired_value).replace("Z", "+00:00"))
                        if candidate.tzinfo is not None and candidate.utcoffset() is not None:
                            acquired_at = candidate
                    except (TypeError, ValueError):
                        acquired_at = None
                result = classify_availability(
                    knowledge_basis=request["knowledge_basis"], cutoff=cutoff,
                    cutoff_granularity=request["cutoff_granularity"], cutoff_timezone=request["cutoff_timezone"],
                    source_published_at=published_at, source_vintage_date=vintage_date,
                    acquired_at=acquired_at or row["linked_at"], registered_at=registered_at,
                    availability_basis=str(source_context.get("temporal_availability_basis") or ("SOURCE_VINTAGE" if vintage_date else "UNKNOWN")),
                )
                items.append({"input_type": "IIS_CANONICAL_EVIDENCE_LINK", "source_id": link_id,
                              "source_version": int(row["evidence_version"]), "source_hash": str(row["evidence_hash"]),
                              "canonical_evidence_id": str(row["canonical_evidence_id"]), **result})

        market_snapshot = None
        if request["market_context_snapshot_id"]:
            market_snapshot = self.market_environment.require_case_context_snapshot(
                case=case, snapshot_id=request["market_context_snapshot_id"]
            )
        if request["market_observation_ids"]:
            items.extend(self.market_environment.classify_observations(
                case=case, snapshot=market_snapshot, observation_ids=request["market_observation_ids"],
                cutoff=cutoff, cutoff_granularity=request["cutoff_granularity"],
                cutoff_timezone=request["cutoff_timezone"], knowledge_basis=request["knowledge_basis"],
            ))
        if request["market_state_snapshot_ids"]:
            items.extend(self.market_environment.classify_states(
                snapshot=market_snapshot, state_snapshot_ids=request["market_state_snapshot_ids"], cutoff=cutoff,
                cutoff_granularity=request["cutoff_granularity"], cutoff_timezone=request["cutoff_timezone"],
                knowledge_basis=request["knowledge_basis"],
            ))
        if request["market_analytics_result_ids"]:
            items.extend(self.market_environment.classify_analytics_results(
                case=case, snapshot=market_snapshot, result_ids=request["market_analytics_result_ids"], cutoff=cutoff,
                cutoff_granularity=request["cutoff_granularity"], cutoff_timezone=request["cutoff_timezone"],
                knowledge_basis=request["knowledge_basis"],
            ))

        if not items:
            raise TemporalValidationError("No selected historical replay inputs could be resolved")
        status, counts = replay_status(items)
        limitations = [
            "This replay covers only the explicitly selected, authorized inputs; it does not establish that every available record at the cutoff has been enumerated.",
            "Event occurrence time does not prove that the event was known at the cutoff; eligibility is based on the separately recorded publication or institutional availability time.",
            "Date-only source vintages cannot establish intraday availability and are never promoted to exact-time eligibility.",
            "Market Environment analytics marked NOT_ASSESSED or based on CURRENT_CANONICAL_HISTORY are not eligible for strict historical point-in-time replay.",
            "Event chronology, strategy lifecycle and evidence lifecycle remain separate temporal constructs; temporal association does not establish causation.",
        ]
        if request["knowledge_basis"] == "INSTITUTIONAL_ACQUISITION":
            limitations.append("Institutional replay uses case-linked acquisition/registration availability, not assumed public availability.")
        else:
            limitations.append("Public-release replay requires a source publication timestamp or an explicitly date-granular source vintage.")
        replay_payload = {
            "investigation_id": investigation_id,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
            "as_of_cutoff": cutoff.isoformat(), "cutoff_timezone": request["cutoff_timezone"],
            "cutoff_granularity": request["cutoff_granularity"], "knowledge_basis": request["knowledge_basis"],
            "methodology_name": request["methodology_name"], "methodology_version": request["methodology_version"],
            "market_context_snapshot_id": request["market_context_snapshot_id"],
            "selected_inputs": items, "status": status, "counts": counts, "limitations": limitations,
        }
        snapshot_hash = self._hash(replay_payload)
        request_hash = self._hash({
            "as_of_cutoff": cutoff.isoformat(), "cutoff_timezone": request["cutoff_timezone"],
            "cutoff_granularity": request["cutoff_granularity"], "knowledge_basis": request["knowledge_basis"],
            "temporal_record_ids": request["temporal_record_ids"], "evidence_link_ids": request["evidence_link_ids"],
            "market_observation_ids": request["market_observation_ids"],
            "market_state_snapshot_ids": request["market_state_snapshot_ids"],
            "market_analytics_result_ids": request["market_analytics_result_ids"],
            "market_context_snapshot_id": request["market_context_snapshot_id"],
            "methodology_name": request["methodology_name"], "methodology_version": request["methodology_version"],
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
        })
        replay_id = f"iis-temporal-replay:{uuid4()}"
        existing = self.db.execute(text("""
            SELECT replay_id, request_hash, snapshot_hash, replay_status, replay_payload_json
            FROM ttl_iis_historical_replays_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": idempotency_key}).mappings().first()
        if existing:
            if str(existing["request_hash"]) != request_hash:
                raise TemporalReconstructionConflict("Historical replay idempotency key was reused with a different request")
            stored = dict(existing.get("replay_payload_json") or {})
            return {"replay_id": existing["replay_id"], "replay_status": existing["replay_status"],
                    "snapshot_hash": existing["snapshot_hash"], "selected_input_count": len(stored.get("selected_inputs", [])),
                    "counts": stored.get("counts", {}), "limitations": stored.get("limitations", []),
                    "selected_inputs": stored.get("selected_inputs", [])}
        self.db.execute(text("""
            INSERT INTO ttl_iis_historical_replays_v2 (
                replay_id, workspace_id, investigation_id, mandate_id, mandate_version,
                scope_version_id, scope_version_number, as_of_cutoff, cutoff_timezone,
                cutoff_granularity, knowledge_basis, methodology_name, methodology_version,
                market_context_snapshot_id, replay_status, selected_input_count,
                eligible_input_count, excluded_input_count, unresolved_input_count,
                snapshot_hash, request_hash, replay_payload_json, idempotency_key, created_by_user_id, created_at
            ) VALUES (
                :replay_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                :scope_version_id, :scope_version_number, :as_of_cutoff, :cutoff_timezone,
                :cutoff_granularity, :knowledge_basis, :methodology_name, :methodology_version,
                :market_context_snapshot_id, :replay_status, :selected_input_count,
                :eligible_input_count, :excluded_input_count, :unresolved_input_count,
                :snapshot_hash, :request_hash, CAST(:replay_payload_json AS JSONB), :idempotency_key, :created_by_user_id, :created_at
            )
        """), {
            "replay_id": replay_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
            "mandate_id": scope["mandate_id"], "mandate_version": int(scope["mandate_version"]),
            "scope_version_id": scope["scope_version_id"], "scope_version_number": int(scope["scope_version_number"]),
            "as_of_cutoff": cutoff, "cutoff_timezone": request["cutoff_timezone"],
            "cutoff_granularity": request["cutoff_granularity"], "knowledge_basis": request["knowledge_basis"],
            "methodology_name": request["methodology_name"], "methodology_version": request["methodology_version"],
            "market_context_snapshot_id": request["market_context_snapshot_id"], "replay_status": status,
            "selected_input_count": len(items), "eligible_input_count": counts["ELIGIBLE"] + counts["ELIGIBLE_DATE_PRECISION"],
            "excluded_input_count": counts["NOT_YET_AVAILABLE"] + counts["NOT_POINT_IN_TIME_ELIGIBLE"] + counts["SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE"],
            "unresolved_input_count": counts["UNRESOLVED"], "snapshot_hash": snapshot_hash,
            "request_hash": request_hash, "replay_payload_json": self._json(replay_payload), "idempotency_key": idempotency_key,
            "created_by_user_id": str(actor_id), "created_at": datetime.now(timezone.utc),
        })
        for item in items:
            item_id = f"iis-replay-item:{uuid4()}"
            self.db.execute(text("""
                INSERT INTO ttl_iis_historical_replay_items_v2 (
                    replay_item_id, workspace_id, investigation_id, replay_id,
                    input_type, source_id, source_version, source_hash, eligibility,
                    reason, available_at, precision, item_payload_json, created_at
                ) VALUES (
                    :replay_item_id, :workspace_id, :investigation_id, :replay_id,
                    :input_type, :source_id, :source_version, :source_hash, :eligibility,
                    :reason, :available_at, :precision, CAST(:item_payload_json AS JSONB), :created_at
                )
            """), {
                "replay_item_id": item_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
                "replay_id": replay_id, "input_type": item["input_type"], "source_id": str(item["source_id"]),
                "source_version": str(item.get("source_version") or "") or None,
                "source_hash": item.get("source_hash"), "eligibility": item["eligibility"],
                "reason": item["reason"], "available_at": item.get("available_at"),
                "precision": item.get("precision"), "item_payload_json": self._json(item),
                "created_at": datetime.now(timezone.utc),
            })
        append_event(self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                     aggregate_type="CASE", aggregate_id=investigation_id, event_type="HISTORICAL_AS_OF_REPLAY_CREATED",
                     payload={"replay_id": replay_id, "as_of_cutoff": cutoff.isoformat(),
                              "knowledge_basis": request["knowledge_basis"], "replay_status": status,
                              "selected_input_count": len(items), "snapshot_hash": snapshot_hash},
                     actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or "") or None,
                     idempotency_key=f"temporal-replay:{idempotency_key}")
        self.db.commit()
        return {"replay_id": replay_id, "replay_status": status, "snapshot_hash": snapshot_hash,
                "selected_input_count": len(items), "counts": counts, "limitations": limitations,
                "selected_inputs": items}

    def get_timeline(self, *, workspace_id: int, investigation_id: str, actor_id: str, purpose: str,
                     start_at=None, end_at=None, record_type: str | None = None,
                     market_context_snapshot_id: str | None = None, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ_TEMPORAL", purpose=purpose)
        case, _scope = self._case_context(workspace_id=workspace_id, investigation_id=investigation_id)
        if start_at is not None and (not isinstance(start_at, datetime) or start_at.tzinfo is None or start_at.utcoffset() is None):
            raise TemporalValidationError("start_at must include an explicit timezone offset")
        if end_at is not None and (not isinstance(end_at, datetime) or end_at.tzinfo is None or end_at.utcoffset() is None):
            raise TemporalValidationError("end_at must include an explicit timezone offset")
        if start_at is not None and end_at is not None and start_at >= end_at:
            raise TemporalValidationError("start_at must be earlier than end_at")
        records = self.repo.list_temporal_records(workspace_id=workspace_id, investigation_id=investigation_id,
                                                  start_at=start_at, end_at=end_at, record_type=record_type,
                                                  limit=limit, offset=offset)
        windows = self.repo.list_windows(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)
        strategy = self.repo.list_strategy_lifecycle(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)
        reconstructions = self.repo.list_reconstructions(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)
        historical_replays = self.repo.list_replays(workspace_id=workspace_id, investigation_id=investigation_id, limit=limit)
        availability = self.repo.evidence_availability_projection(workspace_id=workspace_id, investigation_id=investigation_id,
                                                                  start_at=start_at, end_at=end_at, limit=limit * 3)
        market_context = None
        if market_context_snapshot_id:
            market_context = self.market_environment.require_case_context_snapshot(case=case, snapshot_id=market_context_snapshot_id)
            market_context = {
                "snapshot_id": market_context["snapshot_id"], "snapshot_version": market_context["snapshot_version"],
                "snapshot_hash": market_context["snapshot_hash"], "context_status": market_context["context_status"],
                "market_scope_code": market_context["market_scope_code"],
                "observation_reference_count": len(market_context["observation_ids"]),
                "state_snapshot_count": len(market_context["state_snapshot_ids"]),
            }
        chronology = []
        for record in records:
            chronology.extend(temporal_event_projection(record))
        chronology.sort(key=lambda row: (row.get("occurred_at") or "", row.get("source_record_id") or ""))
        return {
            "investigation_id": investigation_id,
            "current_mandate_version": case.get("current_mandate_version"),
            "current_scope_version": case.get("current_scope_version"),
            "temporal_constructs": {
                "EVENT_CHRONOLOGY": chronology,
                "EVIDENCE_LIFECYCLE": availability,
                "STRATEGY_LIFECYCLE": strategy,
            },
            "temporal_records": records,
            "episode_windows": windows,
            "strategy_lifecycle_segments": strategy,
            "reconstruction_artifacts": reconstructions,
            "historical_replays": historical_replays,
            "market_context_reference": market_context,
            "selection": {"limit": max(1, min(limit, 500)), "offset": max(0, offset)},
            "limitations": [
                "The timeline is a synchronized read projection over case-owned records and canonical source references; it is not a duplicate source of truth.",
                "Missing intervals are gaps or unknowns and do not establish that no event occurred.",
                "Event chronology, strategy lifecycle and evidence lifecycle are separate constructs.",
                "Chronological association does not establish causation.",
            ],
        }

    def get_replay(self, *, workspace_id: int, investigation_id: str, replay_id: str,
                   actor_id: str, purpose: str) -> dict[str, Any]:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ_TEMPORAL", purpose=purpose)
        self._case_context(workspace_id=workspace_id, investigation_id=investigation_id)
        row = self.db.execute(text("""
            SELECT * FROM ttl_iis_historical_replays_v2 WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id AND replay_id=:replay_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id, "replay_id": replay_id}).mappings().first()
        if row is None:
            raise KeyError("Historical replay not found")
        items = self.repo.list_replay_items(workspace_id=workspace_id, investigation_id=investigation_id, replay_id=replay_id)
        result = dict(row)
        result["replay_items"] = items
        return result


__all__ = ["TemporalReconstructionService", "TemporalReconstructionConflict", "TemporalPolicyConflict",
           "TemporalValidationError", "MarketEnvironmentTemporalUnavailable"]
