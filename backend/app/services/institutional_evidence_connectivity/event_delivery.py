"""Retryable, idempotent delivery of persisted IEC events to audit and Temporal Trust.

This is an internal worker boundary; it does not create a public acquisition or
admin endpoint. A scheduled worker/command should call dispatch_pending().
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context, set_rls_context
from app.models.audit_event import AuditEvent
from app.models.institutional_evidence_connectivity import (
    IECConnectionEventModel,
    IECEventDeliveryOutboxModel,
)


class IECEventDeliveryDispatcher:
    def __init__(
        self,
        *,
        session_factory=SessionLocal,
        temporal_service_factory: Callable[[Session], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.temporal_service_factory = temporal_service_factory or self._default_temporal_service
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _default_temporal_service(db: Session):
        from app.services.temporal_trust_v2.service import TemporalTrustService
        return TemporalTrustService(db)

    @staticmethod
    def _safe_json(value: Any) -> str:
        return json.dumps(value if value is not None else {}, default=str, sort_keys=True)

    @staticmethod
    def _temporal_fields(event: IECConnectionEventModel) -> dict[str, Any]:
        metadata = dict(event.metadata_json or {})
        materiality = str(metadata.get("temporal_materiality") or "").strip().upper()
        dependency_key = str(metadata.get("temporal_dependency_key") or "").strip()
        if metadata.get("temporal_forward") is not True:
            raise ValueError("TEMPORAL_FORWARD_NOT_EXPLICIT")
        if materiality not in {"MATERIAL", "NON_MATERIAL", "UNKNOWN"} or not dependency_key:
            raise ValueError("TEMPORAL_ROUTING_METADATA_INVALID")
        # Dispatch-control flags are not needed in the downstream analytical
        # event; explicit source event identity remains for idempotency/audit.
        forwarded_metadata = {
            key: value for key, value in metadata.items()
            if key not in {"temporal_forward", "temporal_materiality", "temporal_dependency_key"}
        }
        forwarded_metadata["iec_event_id"] = event.event_id
        forwarded_metadata["iec_profile_id"] = event.institutional_profile_id
        return {
            "materiality": materiality,
            "dependency_key": dependency_key,
            "metadata": forwarded_metadata,
        }

    def dispatch_pending(self, *, workspace_id: int, limit: int = 100) -> dict[str, Any]:
        if int(workspace_id) <= 0:
            raise ValueError("workspace_id must be positive")
        limit = max(1, min(int(limit), 500))
        delivered: list[dict[str, str]] = []
        retried: list[dict[str, str]] = []
        considered = 0

        # Process one locked outbox row per transaction. Temporal Trust uses a
        # separate session so its commit cannot release this row's delivery lock.
        for _ in range(limit):
            db = self.session_factory()
            delivery = None
            try:
                set_rls_context(db, workspace_id=int(workspace_id))
                delivery = (
                    db.query(IECEventDeliveryOutboxModel)
                    .filter(
                        IECEventDeliveryOutboxModel.workspace_id == int(workspace_id),
                        IECEventDeliveryOutboxModel.status.in_(("PENDING", "RETRY")),
                    )
                    .order_by(IECEventDeliveryOutboxModel.created_at.asc(), IECEventDeliveryOutboxModel.delivery_id.asc())
                    .with_for_update(skip_locked=True)
                    .first()
                )
                if delivery is None:
                    db.rollback()
                    break
                considered += 1
                delivery.attempts = int(delivery.attempts or 0) + 1
                delivery.updated_at = self.clock()
                db.flush()

                event = db.query(IECConnectionEventModel).filter(
                    IECConnectionEventModel.event_id == delivery.event_id,
                    IECConnectionEventModel.workspace_id == delivery.workspace_id,
                    IECConnectionEventModel.institutional_profile_id == delivery.institutional_profile_id,
                ).first()
                if event is None:
                    raise RuntimeError("IEC_EVENT_SOURCE_NOT_FOUND")

                if delivery.destination == "AUDIT":
                    audit = db.query(AuditEvent).filter(
                        AuditEvent.entity_type == "IEC_CONNECTION_EVENT",
                        AuditEvent.entity_id == event.event_id,
                    ).first()
                    if audit is None:
                        db.add(AuditEvent(
                            event_type=f"IEC_{event.event_type}",
                            entity_type="IEC_CONNECTION_EVENT",
                            entity_id=event.event_id,
                            actor_id=event.actor_ref,
                            workspace_id=str(event.workspace_id),
                            provenance_scope="WORKSPACE",
                            old_state=self._safe_json(event.before_state_json),
                            new_state=self._safe_json(event.after_state_json),
                            metadata_json=self._safe_json({
                                "institutional_profile_id": event.institutional_profile_id,
                                "source_node_id": event.source_node_id,
                                "psc_id": event.psc_id,
                                "connection_id": event.connection_id,
                                "authorization_grant_ref": event.authorization_grant_ref,
                                "correlation_id": event.correlation_id,
                                "reason": event.reason,
                                "metadata": dict(event.metadata_json or {}),
                                "iec_event_id": event.event_id,
                            }),
                        ))
                    delivery.status = "DELIVERED"
                    delivery.last_error = None
                    delivery.delivered_at = self.clock()
                    db.commit()
                    delivered.append({"delivery_id": delivery.delivery_id, "destination": delivery.destination})
                    continue

                if delivery.destination == "TEMPORAL_TRUST":
                    temporal = self._temporal_fields(event)
                    # Separate session: TemporalTrustService commits internally.
                    temporal_db = self.session_factory()
                    try:
                        set_rls_context(temporal_db, workspace_id=int(workspace_id))
                        service = self.temporal_service_factory(temporal_db)
                        service.record_event(
                            workspace_id=event.workspace_id,
                            event_type=f"IEC_{event.event_type}",
                            source_type="IEC",
                            dependency_key=temporal["dependency_key"],
                            materiality=temporal["materiality"],
                            effective_at=event.occurred_at,
                            source_reference=(event.source_node_id or event.psc_id or event.connection_id or event.event_id),
                            actor_id=event.actor_ref,
                            before_state=dict(event.before_state_json or {}),
                            after_state=dict(event.after_state_json or {}),
                            metadata=temporal["metadata"],
                            idempotency_key=event.event_id,
                        )
                    finally:
                        try:
                            temporal_db.close()
                        finally:
                            clear_rls_context(temporal_db)
                    delivery.status = "DELIVERED"
                    delivery.last_error = None
                    delivery.delivered_at = self.clock()
                    db.commit()
                    delivered.append({"delivery_id": delivery.delivery_id, "destination": delivery.destination})
                    continue

                raise RuntimeError("UNSUPPORTED_IEC_EVENT_DESTINATION")

            except Exception as exc:
                db.rollback()
                try:
                    failed = db.get(IECEventDeliveryOutboxModel, delivery.delivery_id) if "delivery" in locals() and delivery is not None else None
                    if failed is not None:
                        failed.attempts = int(failed.attempts or 0) + 1
                        failed.status = "RETRY"
                        # Never persist arbitrary exception messages; they can
                        # contain SQL/connection details. Log only the class.
                        failed.last_error = f"DELIVERY_FAILED:{type(exc).__name__}"
                        failed.updated_at = self.clock()
                        db.commit()
                        retried.append({"delivery_id": failed.delivery_id, "destination": failed.destination, "error": failed.last_error})
                    else:
                        db.rollback()
                except Exception:
                    db.rollback()
                    retried.append({"delivery_id": "unknown", "destination": "unknown", "error": "DELIVERY_STATE_UPDATE_FAILED"})
                # A poisoned row must not stop processing later rows forever.
                # Return after one failure to avoid an immediate tight retry loop.
                break
            finally:
                try:
                    db.close()
                finally:
                    clear_rls_context(db)

        return {
            "workspace_id": int(workspace_id),
            "considered": considered,
            "delivered_count": len(delivered),
            "retried_count": len(retried),
            "delivered": delivered,
            "retried": retried,
        }
