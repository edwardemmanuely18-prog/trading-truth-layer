"""Read-only provider preflight for TTL's AWS Object Lock and signing providers."""
from __future__ import annotations

import json
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.core.db import SessionLocal
from app.services.artifact_integrity_v2.aws_provider_factory import (
    AwsArtifactIntegrityProviderFactory,
)


def main() -> int:
    factory = None
    try:
        factory = AwsArtifactIntegrityProviderFactory.from_environment()
        result = factory.preflight(SessionLocal)
        print(json.dumps({"status": "READY", **result}, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({
            "status": "BLOCKED",
            "error_type": type(exc).__name__,
            "message": str(exc),
        }, indent=2, sort_keys=True), file=sys.stderr)
        return 1
    finally:
        if factory is not None:
            factory.close()


if __name__ == "__main__":
    raise SystemExit(main())
