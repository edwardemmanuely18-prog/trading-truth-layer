from datetime import date, datetime
from pydantic import BaseModel
from typing import Any

class ClaimContextRead(BaseModel):
    id: str
    workspace_id: int
    claim_id: int
    version_number: int
    snapshot_version: int
    scope_period_start: date | None
    scope_period_end: date | None
    market_scope_code: str
    context_status: str
    relevance_basis: dict[str, Any]
    dimension_codes: list[str]
    context_payload: dict[str, Any]
    snapshot_hash: str
    created_at: datetime
