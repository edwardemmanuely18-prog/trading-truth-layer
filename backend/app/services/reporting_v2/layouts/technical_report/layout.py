from ..base import BaseReportLayout


class TechnicalReportLayout(BaseReportLayout):
    layout_id = "technical_report"
    body_class = "layout-technical_report"
    description = "Technical report optimized for charts, dense tables and methodology."

    def _layout_contract(self) -> str:
        return self.description
