from __future__ import annotations

"""
Operator utility for extracting the actual installed V1 TVS scoring profile.

Run from:
    C:\PROJECTS\trading-truth-layer

Command:
    python backend/scripts/inspect_tvs_scoring.py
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
except ImportError:
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv(
        PROJECT_ROOT / ".env",
        override=False,
    )
    load_dotenv(
        BACKEND_ROOT / ".env",
        override=False,
    )

from app.services.verification_v2.scoring.parity import (
    load_v1_scoring_snapshot,
    summarize_snapshot,
)


def main() -> None:
    snapshot = load_v1_scoring_snapshot()
    print(
        summarize_snapshot(snapshot)
    )


if __name__ == "__main__":
    main()
