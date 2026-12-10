"""Dedicated Notifications V2 source-outbox projector.

This package is intentionally not imported by the FastAPI application. It is
started only by ``app.scripts.run_notifications_source_projector`` with an
explicit process identity and an explicit enable flag.
"""

__all__ = ["worker"]
