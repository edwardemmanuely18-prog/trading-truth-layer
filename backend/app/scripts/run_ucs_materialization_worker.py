"""Entrypoint for the isolated UCS V2 materialization worker."""
from __future__ import annotations

import os


def main() -> int:
    service = str(os.environ.get("TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "ucs_materialization_worker":
        print("UCS_MATERIALIZATION_WORKER_BLOCKED: set TTL_DATABASE_SERVICE=ucs_materialization_worker")
        return 2

    from app.services.claim_operations_v2.materialization_worker import main as run_worker

    return run_worker()


if __name__ == "__main__":
    raise SystemExit(main())
