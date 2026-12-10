"""Read-only deployment preflight for the dedicated Notifications source projector."""
from __future__ import annotations

from app.services.notifications_v2.source_projector.deployment_preflight import main


if __name__ == "__main__":
    raise SystemExit(main())
