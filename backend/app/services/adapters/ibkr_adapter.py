import csv
import io
from datetime import datetime

from app.core.temporal_values import parse_temporal_value

from app.services.adapters.base import (
    NormalizedTradeRow,
)


class IBKRTradeAdapter:
    """
    Interactive Brokers Flex Query CSV adapter.
    """

    REQUIRED_COLUMNS = {
        "Symbol",
        "Buy/Sell",
        "Quantity",
        "Price",
        "Date/Time",
    }

    @staticmethod
    def _safe_float(value, default=None):
        if value is None:
            return default

        text = str(value).replace(",", "").strip()

        if text == "":
            return default

        return float(text)

    @staticmethod
    def _parse_datetime(value: str, *, source_timezone: str | None = None):
        parsed = parse_temporal_value(
            value,
            source_timezone=source_timezone,
            formats=(
                "%Y-%m-%d, %H:%M:%S",
                "%Y-%m-%d %H:%M:%S",
                "%Y%m%d  %H:%M:%S",
                "%d/%m/%Y %H:%M",
            ),
            field_name="IBKR CSV execution time",
        )
        return parsed

    def detect_format(self, fieldnames):
        if not fieldnames:
            raise ValueError(
                "IBKR CSV has no header row"
            )

        missing = (
            self.REQUIRED_COLUMNS
            - set(fieldnames)
        )

        if missing:
            raise ValueError(
                "Invalid IBKR export. Missing columns: "
                + ", ".join(sorted(missing))
            )

    def parse(
        self,
        content: bytes,
        *,
        source_timezone: str | None = None,
    ) -> tuple[list[NormalizedTradeRow], str]:

        text = content.decode(
            "utf-8",
            errors="ignore",
        )

        reader = csv.DictReader(
            io.StringIO(text)
        )

        self.detect_format(
            reader.fieldnames
        )

        rows: list[NormalizedTradeRow] = []

        for idx, row in enumerate(reader, start=2):
            try:
                symbol = (
                    row["Symbol"]
                    .strip()
                    .upper()
                )

                side = (
                    row["Buy/Sell"]
                    .strip()
                    .upper()
                )

                quantity = abs(
                    self._safe_float(
                        row["Quantity"],
                        0,
                    )
                )

                entry_price = self._safe_float(
                    row["Price"],
                    0,
                )

                opened_temporal = self._parse_datetime(
                    row["Date/Time"], source_timezone=source_timezone
                )

                currency = (
                    row.get("CurrencyPrimary", "USD")
                    .strip()
                    .upper()
                )

                net_pnl = self._safe_float(
                    row.get("Realized P/L"),
                    None,
                )

                rows.append(
                    NormalizedTradeRow(
                        member_id=999,
                        symbol=symbol,
                        side=side,
                        opened_at=opened_temporal.fingerprint_value,
                        opened_at_storage_utc=opened_temporal.storage_utc_naive,
                        temporal_provenance={
                            "schema_version": 1,
                            "parser_version": "ttl-temporal-provenance/1.0",
                            "source_system": "IBKR",
                            "events": {
                                "opened_at": opened_temporal.to_provenance(),
                                "closed_at": None,
                            },
                        },
                        entry_price=entry_price,
                        quantity=quantity,
                        currency=currency,
                        net_pnl=net_pnl,
                        strategy_tag=None,
                        source_system="IBKR",
                    )
                )

            except Exception as e:
                raise ValueError(
                    f"IBKR row {idx}: {str(e)}"
                ) from e

        return rows, "ibkr"