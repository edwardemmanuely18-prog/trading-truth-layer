"""One-shot Market Environment queue worker.

Run as a dedicated process with TTL_DATABASE_SERVICE=market_environment_worker and a
DATABASE_URL authenticated as ttl_market_environment_worker.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from app.core.config import settings


def main() -> int:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api")).strip().lower()
    if service != "market_environment_worker":
        print("MARKET_ENVIRONMENT_WORKER_BLOCKED: set TTL_DATABASE_SERVICE=market_environment_worker")
        return 2

    parser = argparse.ArgumentParser(description="Execute one pending Market Environment acquisition run")
    parser.add_argument("--worker-id", default=f"market-environment-{os.getpid()}")
    parser.add_argument("--once", action="store_true", help="Execute at most one queued run (default behavior)")
    args = parser.parse_args()

    from app.services.market_environment.tasks.worker import execute_next

    result = execute_next(worker_id=args.worker_id)
    if result is None:
        print(json.dumps({"status": "IDLE", "processed": False}))
        return 0
    print(json.dumps({"status": getattr(result, "status", "UNKNOWN"), "run_id": getattr(result, "id", None)}, sort_keys=True, default=str))
    return 0 if getattr(result, "status", None) == "SUCCEEDED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
