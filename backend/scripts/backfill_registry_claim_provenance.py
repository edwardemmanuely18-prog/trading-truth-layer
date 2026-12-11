from __future__ import annotations

"""
One-time V2 Evidence Registry provenance repair.

Purpose
-------
Repair durable registry records created before the canonical claim-eligibility
provenance contract was added.

This script:
- sets evidence_origin/origin to ACQUISITION when absent;
- classifies known desktop provider platforms as DESKTOP_TRADING_ENGINE;
- preserves any already-present canonical/provenance event timestamps;
- never uses registered_at as an evidence-event timestamp;
- reports remaining timestamp gaps instead of fabricating them.

It intentionally does NOT:
- change evidence hashes;
- change canonical evidence IDs;
- delete/recreate evidence;
- fabricate order/position/trade timestamps;
- modify claim eligibility rules.
"""

import argparse
from collections import Counter
from typing import Any

from app.core.db import SessionLocal
from app.models.evidence_registry import EvidenceRegistryModel


DESKTOP_PROVIDER_PLATFORMS = {
    "sierra_chart",
    "ninjatrader",
    "ctrader",
    "c_trader",
    "metatrader4",
    "metatrader_4",
    "metatrader 4",
    "metatrader5",
    "metatrader_5",
    "metatrader 5",
    "motivewave",
}


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _engine_for_model(model: EvidenceRegistryModel) -> str | None:
    provider_platform = str(model.provider_platform or "").strip().lower()
    if provider_platform in DESKTOP_PROVIDER_PLATFORMS:
        return "DESKTOP_TRADING_ENGINE"

    metadata = _mapping(model.metadata_payload)
    method = str(
        metadata.get("synchronization_method")
        or ""
    ).strip().lower()
    if method.startswith("desktop"):
        return "DESKTOP_TRADING_ENGINE"

    return None


def _existing_timestamp(model: EvidenceRegistryModel) -> str | None:
    metadata = _mapping(model.metadata_payload)
    canonical = _mapping(model.canonical_payload)
    provenance = _mapping(model.provenance_payload)
    execution = _mapping(canonical.get("execution"))
    canonical_provenance = _mapping(canonical.get("provenance"))

    merged = {}
    merged.update(provenance)
    merged.update(canonical_provenance)
    merged.update(metadata)

    evidence_type = str(model.evidence_type or "").upper()

    candidates: list[Any]
    if evidence_type == "EXECUTION":
        candidates = [
            merged.get("executed_at"),
            execution.get("executed_at"),
            merged.get("execution_time"),
        ]
    elif evidence_type == "ORDER":
        candidates = [
            merged.get("created_at"),
            merged.get("event_time"),
            merged.get("timestamp"),
        ]
    elif evidence_type in {"POSITION", "TRADE"}:
        candidates = [
            merged.get("opened_at"),
            merged.get("event_time"),
            merged.get("timestamp"),
        ]
    else:
        candidates = [
            merged.get("timestamp"),
            merged.get("event_time"),
            merged.get("occurred_at"),
            merged.get("executed_at"),
            merged.get("opened_at"),
            merged.get("created_at"),
        ]

    for value in candidates:
        if value:
            return str(value)
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        rows = (
            db.query(EvidenceRegistryModel)
            .filter(EvidenceRegistryModel.workspace_id == args.workspace_id)
            .all()
        )

        updated = 0
        engine_counts = Counter()
        timestamp_counts = Counter()
        remaining_missing = Counter()

        for model in rows:
            metadata = _mapping(model.metadata_payload)
            before = dict(metadata)

            engine = (
                metadata.get("source_engine")
                or metadata.get("engine")
                or metadata.get("source_system")
                or metadata.get("origin_engine")
                or _engine_for_model(model)
            )
            if engine:
                metadata["source_engine"] = engine
                engine_counts[str(engine)] += 1

            metadata.setdefault("evidence_origin", "ACQUISITION")
            metadata.setdefault("origin", "ACQUISITION")

            timestamp = _existing_timestamp(model)
            if timestamp:
                metadata.setdefault("timestamp", timestamp)
                timestamp_counts[str(model.evidence_type).upper()] += 1
            else:
                remaining_missing[str(model.evidence_type).upper()] += 1

            if metadata != before:
                updated += 1
                if args.apply:
                    model.metadata_payload = metadata

        if args.apply:
            db.commit()
        else:
            db.rollback()

        print("=== V2 REGISTRY PROVENANCE BACKFILL ===")
        print("workspace_id:", args.workspace_id)
        print("records:", len(rows))
        print("records_needing_metadata_update:", updated)
        print("source_engine:", dict(engine_counts))
        print("timestamp_present_or_recovered:", dict(timestamp_counts))
        print("timestamp_still_missing:", dict(remaining_missing))
        print("applied:", args.apply)
        print("========================================")

        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
