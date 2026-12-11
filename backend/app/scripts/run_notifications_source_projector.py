"""Explicit entry point for the disabled-by-default source-outbox projector.

This script is not imported by app.main and does not start as part of the API.
Set TTL_DATABASE_SERVICE=notifications_source_projector and explicitly enable
TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED only after a separate activation gate.
"""
from __future__ import annotations

from app.services.notifications_v2.source_projector.worker import main


if __name__ == "__main__":
    main()
