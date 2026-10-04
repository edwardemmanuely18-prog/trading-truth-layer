from __future__ import annotations

from typing import Any


class ReportingTranslationBoundary:
    """
    Explicit translation boundary kept thin.

    Provider-specific semantics remain in report adapters/mappers; this class
    only provides a stable seam for future integrations with existing UEA
    translation conventions.
    """

    def translate(self, value: Any) -> Any:
        return value
