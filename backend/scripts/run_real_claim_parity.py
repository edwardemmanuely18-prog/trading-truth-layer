from __future__ import annotations

"""
Local operator script for one real-claim TPS V1 ↔ V2 parity run.

The script intentionally discovers the project's existing DB session surface
instead of assuming an `app.database.SessionLocal` module.

Supported DB surfaces:
    1. app.core.db.SessionLocal
    2. app.core.db.get_db() generator
    3. app.core.db.Session when callable

It also loads .env from both the project root and backend directory before any
application settings/models are imported.
"""

import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    from dotenv import load_dotenv
except ImportError as exc:
    raise SystemExit(
        "python-dotenv is required. Install with: pip install python-dotenv"
    ) from exc

# Load both conventional locations; later file does not overwrite an existing
# environment variable.
load_dotenv(PROJECT_ROOT / ".env", override=False)
load_dotenv(BACKEND_ROOT / ".env", override=False)

if not os.getenv("DATABASE_URL"):
    raise SystemExit(
        "DATABASE_URL is not available. "
        "Run this from the project with the correct .env file present, "
        "or set $env:DATABASE_URL before starting Python."
    )

from app.services.claim_integrity_engine import resolve_schema_trades
from app.services.currency.trade_normalization_service import (
    TradeNormalizationService,
)
from app.services.trade_metrics_service import compute_trade_metrics
from app.models.claim_schema import ClaimSchema
from app.services.performance_v2.real_parity_runner import (
    run_real_claim_parity,
)


def open_db():
    from app.core import db as db_module

    session_local = getattr(db_module, "SessionLocal", None)
    if callable(session_local):
        return session_local(), False

    get_db = getattr(db_module, "get_db", None)
    if callable(get_db):
        generator = get_db()
        return next(generator), True

    session_factory = getattr(db_module, "Session", None)
    if callable(session_factory):
        return session_factory(), False

    raise RuntimeError(
        "Could not discover a DB session factory in app.core.db. "
        "Expected SessionLocal, get_db, or callable Session."
    )


def close_db(db, via_generator: bool):
    if via_generator:
        return

    close = getattr(db, "close", None)
    if callable(close):
        close()


def choose_claim_id(db, requested_claim_id: int | None):
    if requested_claim_id is not None:
        return requested_claim_id

    claim = (
        db.query(ClaimSchema)
        .order_by(ClaimSchema.id.asc())
        .first()
    )

    if claim is None:
        raise RuntimeError("No ClaimSchema records exist in the database.")

    return int(claim.id)


def main():
    requested = None

    if len(sys.argv) > 2:
        raise SystemExit(
            "Usage: python scripts/run_real_claim_parity.py [CLAIM_ID]"
        )

    if len(sys.argv) == 2:
        try:
            requested = int(sys.argv[1])
        except ValueError as exc:
            raise SystemExit("CLAIM_ID must be an integer.") from exc

    db, via_generator = open_db()

    try:
        claim_id = choose_claim_id(db, requested)

        claim = (
            db.query(ClaimSchema)
            .filter(ClaimSchema.id == claim_id)
            .first()
        )

        if claim is None:
            raise SystemExit(
                f"ClaimSchema id={claim_id} was not found."
            )

        result = run_real_claim_parity(
            db=db,
            claim=claim,
            resolve_schema_trades=resolve_schema_trades,
            normalize_trades=TradeNormalizationService.normalize,
            compute_trade_metrics=compute_trade_metrics,
        )

        print()
        print("=" * 80)
        print("TPS V1 <-> V2 REAL CLAIM PARITY")
        print("=" * 80)
        print(f"Claim ID:             {result.claim_schema_id}")
        print(f"Workspace ID:         {result.workspace_id}")
        print(f"Raw trades:           {result.raw_trade_count}")
        print(f"Normalized trades:    {result.normalized_trade_count}")
        print(f"Parity passed:        {result.report.passed}")
        print()

        if result.report.expected_differences:
            print("EXPECTED / UNLOCKED DIFFERENCES:")
            for name in result.report.expected_differences:
                print(f"  - {name}")
            print()

        if result.report.unexpected_differences:
            print("UNEXPECTED DIFFERENCES:")
            for name in result.report.unexpected_differences:
                print(f"  - {name}")
            print()

        print("FIELD COMPARISON:")
        print("-" * 80)

        for field in result.report.fields:
            status = (
                "MATCH"
                if field.equivalent
                else (
                    "INTENTIONAL"
                    if field.intentional_difference
                    else "DIFF"
                )
            )

            print(
                f"{field.field:20} "
                f"{status:11} "
                f"V1={field.v1_value!r} "
                f"V2={field.v2_value!r}"
            )

            if field.reason:
                print(f"{'':34}{field.reason}")

        print("=" * 80)

        if not result.report.passed:
            raise SystemExit(2)

    finally:
        close_db(db, via_generator)


if __name__ == "__main__":
    main()
