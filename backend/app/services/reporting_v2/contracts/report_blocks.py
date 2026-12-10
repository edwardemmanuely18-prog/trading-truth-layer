"""Typed, renderer-neutral report content blocks."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class BlockBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    block_id: str = Field(min_length=2, max_length=96)


class HeadingBlock(BlockBase):
    kind: Literal["heading"] = "heading"
    text: str = Field(min_length=1, max_length=240)
    level: Literal[2, 3, 4] = 2


class ParagraphBlock(BlockBase):
    kind: Literal["paragraph"] = "paragraph"
    text: str = Field(min_length=1, max_length=12000)
    emphasis: bool = False


class MarkdownBlock(BlockBase):
    """Safe Markdown source for a report narrative rendered as semantic HTML."""

    kind: Literal["markdown"] = "markdown"
    content: str = Field(min_length=1, max_length=12000)


class BulletListBlock(BlockBase):
    kind: Literal["bullet_list"] = "bullet_list"
    items: tuple[str, ...] = Field(min_length=1, max_length=100)
    ordered: bool = False

    @field_validator("items")
    @classmethod
    def reject_blank_items(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in values):
            raise ValueError("list items cannot be blank")
        return values


class CalloutTone(str, Enum):
    INFORMATION = "information"
    SUCCESS = "success"
    WARNING = "warning"
    RISK = "risk"


class CalloutBlock(BlockBase):
    kind: Literal["callout"] = "callout"
    title: str = Field(min_length=1, max_length=180)
    text: str = Field(min_length=1, max_length=4000)
    tone: CalloutTone = CalloutTone.INFORMATION


class SemanticCodeValue(BaseModel):
    """An explicitly typed enum/status code whose canonical value is retained.

    Use this for semantic codes in metrics and table cells. The renderer formats
    only the display label; ``code`` remains unchanged in the document contract.
    Opaque IDs and free-form text must remain ordinary strings.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    kind: Literal["semantic_code"] = "semantic_code"
    code: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*$")


class MetricValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    label: str = Field(min_length=1, max_length=96)
    value: Union[SemanticCodeValue, str, int, float]
    unit: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=240)

    @model_validator(mode="after")
    def finite_numeric_value(self) -> "MetricValue":
        if isinstance(self.value, float) and (self.value != self.value or self.value in (float("inf"), float("-inf"))):
            raise ValueError("metric value must be finite")
        return self


class MetricGridBlock(BlockBase):
    kind: Literal["metric_grid"] = "metric_grid"
    metrics: tuple[MetricValue, ...] = Field(min_length=1, max_length=12)


class TableBlock(BlockBase):
    kind: Literal["table"] = "table"
    title: Optional[str] = Field(default=None, max_length=200)
    columns: tuple[str, ...] = Field(min_length=1, max_length=24)
    rows: tuple[tuple[Optional[Union[SemanticCodeValue, str, int, float, bool, datetime]], ...], ...] = Field(min_length=1, max_length=500)
    note: Optional[str] = Field(default=None, max_length=1000)
    repeat_header: bool = True

    @model_validator(mode="after")
    def validate_row_width(self) -> "TableBlock":
        width = len(self.columns)
        for index, row in enumerate(self.rows):
            if len(row) != width:
                raise ValueError(f"table row {index + 1} has {len(row)} cells; expected {width}")
            for cell in row:
                if isinstance(cell, float) and (cell != cell or cell in (float("inf"), float("-inf"))):
                    raise ValueError("table values must be finite")
        return self


class ChartType(str, Enum):
    BAR = "bar"
    LINE = "line"


class ChartSeries(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=96)
    values: tuple[float, ...] = Field(min_length=1, max_length=48)

    @field_validator("values")
    @classmethod
    def finite_values(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        if any(value != value or value in (float("inf"), float("-inf")) for value in values):
            raise ValueError("chart values must be finite")
        return values


class ChartBlock(BlockBase):
    kind: Literal["chart"] = "chart"
    title: str = Field(min_length=1, max_length=200)
    chart_type: ChartType
    labels: tuple[str, ...] = Field(min_length=1, max_length=48)
    series: tuple[ChartSeries, ...] = Field(min_length=1, max_length=8)
    unit_label: Optional[str] = Field(default=None, max_length=48)
    note: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def align_series(self) -> "ChartBlock":
        for item in self.series:
            if len(item.values) != len(self.labels):
                raise ValueError(f"chart series '{item.name}' length must match labels")
        return self


class TimelineEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    occurred_at: datetime
    title: str = Field(min_length=1, max_length=180)
    detail: Optional[str] = Field(default=None, max_length=2000)
    state: Optional[str] = Field(default=None, max_length=64)

    @field_validator("occurred_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timeline timestamps must be timezone-aware")
        return value


class TimelineBlock(BlockBase):
    kind: Literal["timeline"] = "timeline"
    title: Optional[str] = Field(default=None, max_length=200)
    events: tuple[TimelineEvent, ...] = Field(min_length=1, max_length=250)

    @model_validator(mode="after")
    def chronological(self) -> "TimelineBlock":
        stamps = [event.occurred_at for event in self.events]
        if stamps != sorted(stamps):
            raise ValueError("timeline events must be ordered chronologically")
        return self


class FindingBlock(BlockBase):
    kind: Literal["finding"] = "finding"
    finding_ref: str = Field(min_length=2, max_length=160)
    title: str = Field(min_length=1, max_length=240)
    status: str = Field(min_length=1, max_length=64)
    materiality: Optional[str] = Field(default=None, max_length=64)
    narrative: str = Field(min_length=1, max_length=8000)
    limitations: tuple[str, ...] = Field(default_factory=tuple, max_length=40)


class MethodologyBlock(BlockBase):
    kind: Literal["methodology"] = "methodology"
    title: str = Field(default="Methodology", min_length=1, max_length=200)
    method_ref: Optional[str] = Field(default=None, max_length=300)
    method_version: Optional[str] = Field(default=None, max_length=96)
    description: str = Field(min_length=1, max_length=8000)
    assumptions: tuple[str, ...] = Field(default_factory=tuple, max_length=60)
    exclusions: tuple[str, ...] = Field(default_factory=tuple, max_length=60)


class AppendixBlock(BlockBase):
    kind: Literal["appendix"] = "appendix"
    title: str = Field(min_length=1, max_length=200)
    paragraphs: tuple[str, ...] = Field(min_length=1, max_length=100, description="Appendix text paragraphs")
    references: tuple[str, ...] = Field(default_factory=tuple, max_length=100)


class DividerBlock(BlockBase):
    kind: Literal["divider"] = "divider"


ReportBlock = Annotated[
    Union[
        HeadingBlock,
        ParagraphBlock,
        MarkdownBlock,
        BulletListBlock,
        CalloutBlock,
        MetricGridBlock,
        TableBlock,
        ChartBlock,
        TimelineBlock,
        FindingBlock,
        MethodologyBlock,
        AppendixBlock,
        DividerBlock,
    ],
    Field(discriminator="kind"),
]
