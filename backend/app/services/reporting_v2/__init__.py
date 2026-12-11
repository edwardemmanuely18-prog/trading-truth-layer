"""TTL V2 shared, renderer-neutral institutional reporting foundation.

This package owns report document contracts and rendering mechanics only. It does not
own domain facts, evidence payloads, approval decisions, publication rights or report
registry persistence.
"""
from .contracts import ReportDocument, ReportMetadata, ReportSection, SourceLineage

__version__ = "1.0.0"

__all__ = ["ReportDocument", "ReportMetadata", "ReportSection", "SourceLineage", "__version__"]
