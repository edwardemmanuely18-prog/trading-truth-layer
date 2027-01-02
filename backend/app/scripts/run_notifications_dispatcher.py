"""Run the dedicated Notifications V2 email dispatcher process.

This entrypoint is separate from app.main and is only used by the Render worker.
"""
from __future__ import annotations

from app.services.notifications_v2.dispatcher.worker import main


if __name__ == "__main__":
    main()
