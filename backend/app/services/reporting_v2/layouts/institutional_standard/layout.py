from ..base import BaseReportLayout


class InstitutionalStandardLayout(BaseReportLayout):
    layout_id = "institutional_standard"
    body_class = "layout-institutional_standard"
    description = "Full institutional report with cover, contents and detailed sections."

    def _layout_contract(self) -> str:
        return self.description
