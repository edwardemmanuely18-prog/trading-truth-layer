from __future__ import annotations

import argparse
import json
import logging
import sys

from app.core.config import settings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the isolated TTL Billing V2 Paddle processor worker."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process one bounded batch and exit.",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=int(getattr(settings, "TTL_BILLING_PROCESSOR_BATCH_SIZE", 10)),
        help="Maximum queue items to process in a one-shot batch (1-100).",
    )
    parser.add_argument(
        "--worker-id",
        default=None,
        help="Optional non-secret worker identifier used for queue lease diagnostics.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    if not 1 <= int(args.max_items) <= 100:
        _parser().error("--max-items must be between 1 and 100")
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "billing_processor":
        raise RuntimeError("Set TTL_DATABASE_SERVICE=billing_processor in the worker environment.")
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise RuntimeError("TTL_BILLING_V2_ENABLED must be true in the isolated worker environment.")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise RuntimeError("TTL_BILLING_PROCESSOR_ENABLED must be true in the isolated worker environment.")

    # Import after validating the process identity and independent feature gates.
    from app.services.billing_v2.processor.worker import run_batch, run_forever

    if args.once:
        result = run_batch(worker_id=args.worker_id, max_items=args.max_items)
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0
    try:
        run_forever(worker_id=args.worker_id)
    except KeyboardInterrupt:
        logging.getLogger("ttl.billing_v2.processor").info("Billing processor stopped by operator.")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
