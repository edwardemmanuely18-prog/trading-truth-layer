"""Top-level versioned report document contract."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .report_metadata import ReportMetadata
from .report_sections import ReportSection
from .source_lineage import SourceLineage


# Allocator reports can contain up to 25 selected exact claim versions. Each claim
# contributes at most 12 governed sections (4 core + 2 evidence + 1 TI + 1
# history + 4 analytical); the allocator adds 8 subject/profile sections.
# 25 * 12 + 8 = 308, so keep a small bounded allowance above that maximum.
MAX_REPORT_SECTIONS = 320


LayoutId = Literal[
    "institutional_standard",
    "executive_brief",
    "technical_report",
    "evidence_report",
]


class ReportDocument(BaseModel):
    """Renderer-neutral report input. It does not confer approval or publication rights."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["1.0"] = "1.0"
    metadata: ReportMetadata
    source_lineage: SourceLineage
    layout_id: LayoutId = "institutional_standard"
    layout_version: str = Field(default="1.0.0", min_length=1, max_length=32, pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._+-]{0,30}[A-Za-z0-9])?$")
    sections: tuple[ReportSection, ...] = Field(min_length=1, max_length=MAX_REPORT_SECTIONS)
    include_cover: bool = True
    include_contents: bool = True
    footer_note: str | None = Field(default=None, max_length=500)

    def to_contract_dict(self) -> dict:
        """Return a JSON-compatible immutable-contract representation."""
        return self.model_dump(mode="json")
