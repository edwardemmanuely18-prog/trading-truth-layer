from ..base import BaseReportLayout


class ExecutiveBriefLayout(BaseReportLayout):
    layout_id = "executive_brief"
    body_class = "layout-executive_brief"
    description = "Condensed executive report emphasizing decisions and material outcomes."

    def _layout_contract(self) -> str:
        return self.description
