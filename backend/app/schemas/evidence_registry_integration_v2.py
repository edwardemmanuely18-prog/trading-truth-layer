from __future__ import annotations

from pydantic import BaseModel, Field


class RegistryDiagnosticsResponse(BaseModel):
    source: str
    workspace_id: int
    records_read: int
    records_mapped: int
    records_rejected: int
    pages_read: int
    complete: bool
    warnings: tuple[str, ...] = ()
    metadata: dict[str, object] = Field(default_factory=dict)
