from __future__ import annotations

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

from app.services.verification_v2.acceptance.acceptance_cases import (
    build_acceptance_cases,
)
from app.services.verification_v2.acceptance.runner import (
    format_suite_report,
    run_acceptance_suite,
)


def main() -> None:
    cases = build_acceptance_cases()

    suite = run_acceptance_suite(
        cases=cases
    )

    print(
        format_suite_report(
            suite
        )
    )

    if not suite.passed:
        print(
            "",
        )
        print(
            "Acceptance suite failed. "
            "Do not lock TVS V2 yet."
        )
        raise SystemExit(2)


if __name__ == "__main__":
    main()
