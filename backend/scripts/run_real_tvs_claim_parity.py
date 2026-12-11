from __future__ import annotations

"""
Run one real TVS V1 ↔ V2 claim parity test.

From repository root:
    python backend/scripts/run_real_tvs_claim_parity.py

Specific claim:
    python backend/scripts/run_real_tvs_claim_parity.py 1
"""

import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(BACKEND_ROOT),
    )

try:
    from dotenv import load_dotenv
except ImportError as exc:
    raise SystemExit(
        "python-dotenv is required. "
        "Install with: pip install python-dotenv"
    ) from exc

load_dotenv(
    PROJECT_ROOT / ".env",
    override=False,
)
load_dotenv(
    BACKEND_ROOT / ".env",
    override=False,
)

if not os.getenv("DATABASE_URL"):
    raise SystemExit(
        "DATABASE_URL is not available. "
        "Load the project .env or set the environment variable."
    )

from app.core import db as db_module
from app.models.claim_schema import ClaimSchema

from app.services.verification_v2.parity.tvs_claim_parity_runner import (
    format_parity_report,
    run_real_tvs_claim_parity,
)


def open_db():
    session_local = getattr(
        db_module,
        "SessionLocal",
        None,
    )

    if callable(session_local):
        return session_local()

    get_db = getattr(
        db_module,
        "get_db",
        None,
    )

    if callable(get_db):
        return next(
            get_db()
        )

    session_factory = getattr(
        db_module,
        "Session",
        None,
    )

    if callable(session_factory):
        return session_factory()

    raise RuntimeError(
        "Could not discover a DB session factory in app.core.db. "
        "Expected SessionLocal, get_db or callable Session."
    )


def main() -> None:
    if len(sys.argv) > 2:
        raise SystemExit(
            "Usage: python backend/scripts/run_real_tvs_claim_parity.py [CLAIM_ID]"
        )

    requested_id = (
        int(sys.argv[1])
        if len(sys.argv) == 2
        else None
    )

    db = open_db()

    try:
        query = db.query(
            ClaimSchema
        )

        if requested_id is not None:
            claim = (
                query
                .filter(
                    ClaimSchema.id
                    == requested_id
                )
                .first()
            )
        else:
            claim = (
                query
                .order_by(
                    ClaimSchema.id.asc()
                )
                .first()
            )

        if claim is None:
            raise SystemExit(
                "No matching ClaimSchema was found."
            )

        report = run_real_tvs_claim_parity(
            db=db,
            claim=claim,
        )

        print(
            format_parity_report(
                report
            )
        )

        if not report.passed:
            raise SystemExit(2)

    finally:
        close = getattr(
            db,
            "close",
            None,
        )

        if callable(close):
            close()


if __name__ == "__main__":
    main()
