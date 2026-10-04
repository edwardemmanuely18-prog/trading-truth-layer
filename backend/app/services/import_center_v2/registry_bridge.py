from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping


class RegistryBridgeError(RuntimeError):
    pass


def register_canonical_rows(
    db,
    *,
    workspace_id: int,
    artifact_id: str,
    psc: Mapping[str, Any],
    profile: Mapping[str, Any],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Register through the existing durable V2 Evidence Registry model."""
    try:
        from app.models.evidence_registry import EvidenceRegistryModel
    except Exception as exc:  # pragma: no cover - runtime application boundary
        raise RegistryBridgeError(
            f"Canonical Evidence Registry model unavailable: {exc}"
        ) from exc

    registered = 0
    duplicates = 0
    batch = f"import:{artifact_id}"
    now = datetime.now(timezone.utc)

    for payload in rows:
        canonical_id = str(payload["identity"]["canonical_evidence_id"])
        existing = db.get(EvidenceRegistryModel, canonical_id)
        if existing is not None:
            duplicates += 1
            continue

        canonical_json = json.loads(json.dumps(payload, default=str))
        serialized = json.dumps(
            canonical_json,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        payload_hash = hashlib.sha256(serialized.encode()).hexdigest()

        order_payload = payload.get("order")
        execution_payload = payload.get("execution")
        order_payload = order_payload if isinstance(order_payload, Mapping) else {}
        execution_payload = execution_payload if isinstance(execution_payload, Mapping) else {}

        db.add(
            EvidenceRegistryModel(
                canonical_evidence_id=canonical_id,
                workspace_id=workspace_id,
                provider_id=str(psc["provider_id"]),
                evidence_type=str(payload.get("evidence_type") or profile["report_family"]),
                evidence_hash=payload_hash,
                evidence_version=1,
                lifecycle="REGISTERED",
                synchronization_batch=batch,
                synchronization_session=batch,
                registered_at=now,
                provider_name=str(psc["provider_name"]),
                provider_platform=str(psc["system_name"]),
                broker_server=None,
                broker_account_id=None,
                broker_account_name=None,
                account_state=None,
                account_currency=None,
                original_ticket_id=str(order_payload.get("ticket_id")) if order_payload.get("ticket_id") is not None else None,
                original_order_id=str(order_payload.get("order_id")) if order_payload.get("order_id") is not None else None,
                original_deal_id=str(execution_payload.get("deal_id")) if execution_payload.get("deal_id") is not None else None,
                original_position_id=None,
                original_execution_id=str(execution_payload.get("execution_id")) if execution_payload.get("execution_id") is not None else None,
                metadata_payload={
                    "import_artifact_id": artifact_id,
                    "provider_source_context_id": psc["psc_id"],
                    "provider_evidence_profile_id": profile["profile_id"],
                    "acquisition_path": "IMPORT_CENTER_V2",
                    "authenticity_posture": "UNESTABLISHED_OR_CONDITIONAL",
                },
                canonical_payload=canonical_json,
                provenance_payload=canonical_json.get("provenance"),
                payload_hash=payload_hash,
                evidence_payload_size=len(serialized.encode()),
            )
        )
        registered += 1

    db.flush()
    return {
        "registered": registered,
        "duplicates": duplicates,
        "lifecycle": "REGISTERED",
    }
