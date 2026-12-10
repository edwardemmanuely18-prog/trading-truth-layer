"""Ordered report sections composed from typed report blocks."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .report_blocks import ReportBlock


class ReportSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    section_id: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=1000)
    blocks: tuple[ReportBlock, ...] = Field(min_length=1, max_length=500)
    include_in_contents: bool = True
    page_break_before: bool = False
