from ..base import BaseReportLayout


class EvidenceReportLayout(BaseReportLayout):
    layout_id = "evidence_report"
    body_class = "layout-evidence_report"
    description = "Evidence-led report optimized for registers, provenance and audit tables."

    def _layout_contract(self) -> str:
        return self.description
