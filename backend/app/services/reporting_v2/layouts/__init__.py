from .base import BaseReportLayout
from .evidence_report.layout import EvidenceReportLayout
from .executive_brief.layout import ExecutiveBriefLayout
from .institutional_standard.layout import InstitutionalStandardLayout
from .technical_report.layout import TechnicalReportLayout

LAYOUTS: dict[str, BaseReportLayout] = {
    "institutional_standard": InstitutionalStandardLayout(),
    "executive_brief": ExecutiveBriefLayout(),
    "technical_report": TechnicalReportLayout(),
    "evidence_report": EvidenceReportLayout(),
}

__all__ = ["BaseReportLayout", "LAYOUTS", "EvidenceReportLayout", "ExecutiveBriefLayout", "InstitutionalStandardLayout", "TechnicalReportLayout"]
