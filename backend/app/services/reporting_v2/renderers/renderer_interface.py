"""Renderer-neutral interfaces and immutable rendered-artifact metadata."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from ..contracts.report_document import ReportDocument


@dataclass(frozen=True, slots=True)
class RenderedArtifact:
    content: bytes
    media_type: str
    file_name: str
    sha256: str
    byte_length: int
    report_id: str
    report_version: str
    layout_id: str
    layout_version: str
    renderer_id: str
    renderer_version: str
    engine_version: str
    rendered_at: datetime

    @classmethod
    def create(
        cls, *, content: bytes, media_type: str, file_name: str, document: ReportDocument,
        renderer_id: str = "unspecified", renderer_version: str = "unspecified", engine_version: str = "unspecified",
    ) -> "RenderedArtifact":
        if not isinstance(content, bytes) or not content:
            raise ValueError("rendered artifact content must be non-empty bytes")
        digest = sha256(content).hexdigest()
        return cls(
            content=content,
            media_type=media_type,
            file_name=file_name,
            sha256=digest,
            byte_length=len(content),
            report_id=document.metadata.report_id,
            report_version=document.metadata.version,
            layout_id=document.layout_id,
            layout_version=document.layout_version,
            renderer_id=renderer_id,
            renderer_version=renderer_version,
            engine_version=engine_version,
            rendered_at=datetime.now(timezone.utc),
        )


@runtime_checkable
class ReportRenderer(Protocol):
    def render(self, document: ReportDocument) -> RenderedArtifact:
        """Render a validated report document to a binary artifact."""
        ...
