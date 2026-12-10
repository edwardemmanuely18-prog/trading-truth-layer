from __future__ import annotations

from typing import Any


class ReportingEvidenceSynchronizer:
    """
    Boundary into the already-established Universal Evidence Adapter.

    Reporting Engine must never write the Evidence Registry directly.
    """

    def __init__(self, uea_synchronizer: Any | None = None) -> None:
        self._uea = uea_synchronizer

    def synchronize(self, raw_evidence):
        synchronizer = self._uea
        if synchronizer is None:
            try:
                from app.services.universal_evidence_adapter.synchronization.synchronizer import (
                    UniversalEvidenceSynchronizer,
                )
                synchronizer = UniversalEvidenceSynchronizer()
            except Exception as exc:
                raise RuntimeError(
                    "Unable to initialize Universal Evidence Adapter "
                    "synchronizer."
                ) from exc

        if hasattr(synchronizer, "synchronize_batch"):
            return synchronizer.synchronize_batch(raw_evidence)

        if hasattr(synchronizer, "synchronize"):
            return synchronizer.synchronize(raw_evidence)

        raise TypeError(
            "Injected UEA synchronizer must expose "
            "synchronize_batch() or synchronize()."
        )
