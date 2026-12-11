from __future__ import annotations

import argparse
import json
import os
import sys

from app.core.config import settings
from app.services.billing_v2.processor.worker import run_batch


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one controlled TTL Billing V2 processor batch.")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args()

    if str(getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "")).lower() != "production":
        raise SystemExit("BATCH4_GUARD_FAILED: Paddle V2 environment must be production for LIVE acceptance.")
    if str(getattr(settings, "PADDLE_V2_API_BASE_URL", "")).rstrip("/") != "https://api.paddle.com":
        raise SystemExit("BATCH4_GUARD_FAILED: Paddle V2 API host is not the official LIVE host.")
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise SystemExit("BATCH4_GUARD_FAILED: TTL_BILLING_V2_ENABLED is false.")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise SystemExit("BATCH4_GUARD_FAILED: TTL_BILLING_PROCESSOR_ENABLED is false.")
    if not os.environ.get("TTL_DATABASE_SERVICE", "").lower() == "billing_processor":
        raise SystemExit("BATCH4_GUARD_FAILED: run through the billing_processor database target.")

    result = run_batch(max_items=max(1, min(args.batch_size, 100)))
    safe = {key: int(value) if isinstance(value, (int, bool)) else str(value) for key, value in result.items()}
    print("BATCH4_LIVE_PROCESSOR_RESULT=" + json.dumps(safe, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
