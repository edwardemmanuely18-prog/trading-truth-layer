import csv
import io
from typing import Any

from app.core.temporal_values import (
    TemporalValueError,
    parse_temporal_value,
)
from app.services.adapters.base import NormalizedTradeRow


class CSVTradeAdapter:
    STANDARD_REQUIRED = {
        "member_id",
        "symbol",
        "side",
        "opened_at",
        "entry_price",
        "quantity",
        "currency",
    }

    AURUM_EXTENDED = {
        "member_id",
        "symbol",
        "side",
        "opened_at",
        "entry_price",
        "quantity",
        "currency",
        "net_pnl",
        "strategy_tag",
        "source_system",
    }

    @staticmethod
    def _parse_optional_float(value: Any):
        if value is None:
            return None
        text = str(value).strip()
        if text == "":
            return None
        return float(text)

    @staticmethod
    def _compute_net_pnl(side: str, entry_price: float, exit_price: float | None, quantity: float):
        if exit_price is None:
            return None
        normalized_side = side.strip().upper()
        if normalized_side == "BUY":
            return (exit_price - entry_price) * quantity
        if normalized_side == "SELL":
            return (entry_price - exit_price) * quantity
        return None

    def detect_format(self, fieldnames: list[str] | None) -> str:
        if not fieldnames:
            raise ValueError("CSV file has no header row")
        fieldnames_set = set(fieldnames)
        if not self.STANDARD_REQUIRED.issubset(fieldnames_set):
            missing = self.STANDARD_REQUIRED - fieldnames_set
            raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")
        if self.AURUM_EXTENDED.issubset(fieldnames_set):
            return "aurum_extended"
        return "standard"

    def parse(
        self,
        content: bytes,
        *,
        source_timezone: str | None = None,
    ) -> tuple[list[NormalizedTradeRow], str]:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        format_type = self.detect_format(reader.fieldnames)
        rows: list[NormalizedTradeRow] = []

        for idx, row in enumerate(reader, start=2):
            try:
                side = row["side"].strip().upper()
                row_source_timezone = (
                    str(row.get("source_timezone") or row.get("timezone") or source_timezone or "").strip()
                    or None
                )
                opened = parse_temporal_value(
                    row.get("opened_at"),
                    source_timezone=row_source_timezone,
                    field_name="opened_at",
                )
                closed_raw = row.get("closed_at")
                closed = (
                    parse_temporal_value(
                        closed_raw,
                        source_timezone=row_source_timezone,
                        field_name="closed_at",
                    )
                    if closed_raw not in (None, "")
                    else None
                )

                entry_price = float(row["entry_price"])
                quantity = float(row["quantity"])
                exit_price = self._parse_optional_float(row.get("exit_price"))
                supplied_net_pnl = self._parse_optional_float(row.get("net_pnl"))
                computed_net_pnl = self._compute_net_pnl(
                    side=side,
                    entry_price=entry_price,
                    exit_price=exit_price,
                    quantity=quantity,
                )

                rows.append(
                    NormalizedTradeRow(
                        member_id=int(row["member_id"]),
                        symbol=row["symbol"].strip().upper(),
                        side=side,
                        # Fingerprint input remains source-representation exact.
                        opened_at=opened.fingerprint_value,
                        entry_price=entry_price,
                        quantity=quantity,
                        currency=row["currency"].strip().upper(),
                        closed_at=closed.fingerprint_value if closed else None,
                        exit_price=exit_price,
                        net_pnl=supplied_net_pnl if supplied_net_pnl is not None else computed_net_pnl,
                        strategy_tag=(row.get("strategy_tag") or "").strip() or None,
                        source_system=(row.get("source_system") or "CSV").strip() or "CSV",
                        opened_at_storage_utc=opened.storage_utc_naive,
                        closed_at_storage_utc=closed.storage_utc_naive if closed else None,
                        temporal_provenance={
                            "schema_version": 1,
                            "parser_version": "ttl-temporal-provenance/1.0",
                            "source_system": (row.get("source_system") or "CSV").strip().upper() or "CSV",
                            "events": {
                                "opened_at": opened.to_provenance(),
                                "closed_at": closed.to_provenance() if closed else None,
                            },
                        },
                    )
                )
            except (ValueError, TypeError, TemporalValueError) as exc:
                raise ValueError(f"Row {idx}: {exc}") from exc

        return rows, format_type
