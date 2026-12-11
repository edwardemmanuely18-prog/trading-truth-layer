"""One-shot IEC event outbox dispatcher for a workspace.

Run from a protected worker/terminal after configuring DATABASE_URL. This is
not a public endpoint. Enable explicitly with IEC_EVENT_DELIVERY_ENABLED=true.
"""
from __future__ import annotations

import argparse
import json
import os
import sys



def main() -> int:
    if os.getenv("IEC_EVENT_DELIVERY_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        print("IEC_EVENT_DELIVERY_BLOCKED: set IEC_EVENT_DELIVERY_ENABLED=true explicitly")
        return 2

    from app.core.config import settings
    if str(getattr(settings, "TTL_DATABASE_SERVICE", "api")).strip().lower() != "iec_dispatcher":
        print("IEC_EVENT_DELIVERY_BLOCKED: set TTL_DATABASE_SERVICE=iec_dispatcher")
        return 2

    # Import only after the explicit process identity check; importing event_delivery
    # initializes the one-process SQLAlchemy engine and its PostgreSQL role guard.
    from app.services.institutional_evidence_connectivity.event_delivery import IECEventDeliveryDispatcher

    parser = argparse.ArgumentParser(description="Dispatch pending IEC event deliveries for one workspace")
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()

    if args.workspace_id <= 0:
        parser.error("--workspace-id must be positive")

    result = IECEventDeliveryDispatcher().dispatch_pending(
        workspace_id=args.workspace_id,
        limit=args.limit,
    )
    print(json.dumps(result, sort_keys=True, default=str))
    return 1 if result.get("retried_count", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
