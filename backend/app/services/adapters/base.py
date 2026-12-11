from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Protocol


@dataclass
class NormalizedTradeRow:
    member_id: int
    symbol: str
    side: str
    # Keep the source/fingerprint representation separate from the canonical
    # legacy-column value. The latter is UTC-naive only at persistence time.
    opened_at: datetime
    entry_price: float
    quantity: float
    currency: str = "USD"
    closed_at: Optional[datetime] = None
    exit_price: Optional[float] = None
    net_pnl: Optional[float] = None
    strategy_tag: Optional[str] = None
    source_system: Optional[str] = None
    opened_at_storage_utc: Optional[datetime] = None
    closed_at_storage_utc: Optional[datetime] = None
    temporal_provenance: Optional[dict[str, Any]] = None


class TradeSourceAdapter(Protocol):
    def parse(
        self,
        content: bytes,
        *,
        source_timezone: str | None = None,
    ) -> list[NormalizedTradeRow]:
        ...
