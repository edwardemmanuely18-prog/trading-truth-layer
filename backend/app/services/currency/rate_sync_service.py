from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Mapping

import requests
from sqlalchemy.orm import Session

from app.models.currency_rate import CurrencyRate
from app.services.currency.currency_publication_calendar import (
    latest_expected_ecb_publication_date,
)

ECB_DAILY_XML_URL = (
    "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
)
ECB_HIST_90D_XML_URL = (
    "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
)
# The current ECB reference-rate snapshot comprises 30 rows, including EUR.
# Incomplete expected-day snapshots must never be accepted as successful refreshes.
MIN_COMPLETE_ECB_SNAPSHOT_ROWS = 30


@dataclass(frozen=True, slots=True)
class CurrencySyncSummary:
    expected_publication_date: date
    latest_publication_date: date
    publication_dates_seen: int
    rows_received: int
    rows_inserted: int
    rows_updated: int
    rows_unchanged: int


class ECBPublicationMissingError(RuntimeError):
    """The ECB history feed has not published the date expected by the calendar."""


class CurrencyRateSyncService:

    @staticmethod
    def sync(
        db: Session,
        *,
        now: datetime | None = None,
        commit: bool = True,
    ) -> int:
        """Synchronize the recoverable ECB 90-day history window.

        The operation is idempotent and repairs missed publication dates rather
        than relying only on the latest daily snapshot.
        """
        summary = CurrencyRateSyncService.sync_history(
            db=db,
            now=now,
            commit=commit,
        )
        return summary.rows_received

    @staticmethod
    def sync_history(
        db: Session,
        *,
        now: datetime | None = None,
        commit: bool = False,
    ) -> CurrencySyncSummary:
        response = requests.get(
            ECB_HIST_90D_XML_URL,
            timeout=60,
            headers={"Accept": "application/xml, text/xml"},
        )
        response.raise_for_status()

        snapshots = CurrencyRateSyncService._extract_history(response.content)
        if not snapshots:
            raise ValueError("ECB 90-day history XML contained no publication snapshots.")

        expected_date = latest_expected_ecb_publication_date(now)
        if expected_date not in snapshots:
            latest_seen = max(snapshots)
            raise ECBPublicationMissingError(
                "ECB history feed does not contain the latest publication expected "
                f"by the TARGET calendar (expected={expected_date.isoformat()}, "
                f"latest_seen={latest_seen.isoformat()})."
            )
        expected_snapshot_rows = len(snapshots[expected_date])
        if expected_snapshot_rows < MIN_COMPLETE_ECB_SNAPSHOT_ROWS:
            raise ValueError(
                "ECB expected publication snapshot is incomplete: "
                f"publication_date={expected_date.isoformat()}, "
                f"rows={expected_snapshot_rows}, "
                f"minimum={MIN_COMPLETE_ECB_SNAPSHOT_ROWS}."
            )

        rows_received = sum(len(rates) for rates in snapshots.values())
        inserted, updated, unchanged = CurrencyRateSyncService._persist_history(
            db=db,
            snapshots=snapshots,
        )
        if commit:
            db.commit()

        return CurrencySyncSummary(
            expected_publication_date=expected_date,
            latest_publication_date=max(snapshots),
            publication_dates_seen=len(snapshots),
            rows_received=rows_received,
            rows_inserted=inserted,
            rows_updated=updated,
            rows_unchanged=unchanged,
        )

    @staticmethod
    def _parse_quote(currency: str, raw_rate: str) -> Decimal:
        try:
            value = Decimal(raw_rate)
        except Exception as exc:
            raise ValueError(f"Invalid ECB rate for {currency}") from exc
        if value <= 0 or not value.is_finite():
            raise ValueError(f"Non-positive or non-finite ECB rate for {currency}")
        return value

    @staticmethod
    def _extract_snapshot(xml_data: str | bytes) -> tuple[date, dict[str, Decimal]]:
        """Parse the ECB quote set and its actual publication date."""
        root = ET.fromstring(xml_data)
        publication_dates: set[date] = set()
        rates: dict[str, Decimal] = {"EUR": Decimal("1.0")}

        for element in root.iter():
            raw_date = element.attrib.get("time")
            if raw_date:
                try:
                    publication_dates.add(date.fromisoformat(raw_date))
                except ValueError as exc:
                    raise ValueError(f"Invalid ECB publication date: {raw_date}") from exc

            currency = element.attrib.get("currency")
            raw_rate = element.attrib.get("rate")
            if currency and raw_rate:
                code = currency.upper()
                if code in rates:
                    raise ValueError(f"Duplicate ECB currency quotation: {code}")
                rates[code] = CurrencyRateSyncService._parse_quote(code, raw_rate)

        if len(publication_dates) != 1:
            raise ValueError(
                "ECB daily XML must contain exactly one publication date; "
                f"found {len(publication_dates)}."
            )
        publication_date = next(iter(publication_dates))
        if len(rates) < 2:
            raise ValueError("ECB daily XML contained no currency quotations.")
        return publication_date, rates

    @staticmethod
    def _extract_rates(xml_data: str | bytes) -> dict[str, Decimal]:
        """Backward-compatible quote-only parser backed by the validated snapshot parser."""
        return CurrencyRateSyncService._extract_snapshot(xml_data)[1]

    @staticmethod
    def _extract_history(
        xml_data: str | bytes,
    ) -> dict[date, dict[str, Decimal]]:
        """Parse each independent dated ECB Cube in the rolling 90-day feed."""
        root = ET.fromstring(xml_data)
        snapshots: dict[date, dict[str, Decimal]] = {}

        for day_element in root.iter():
            raw_date = day_element.attrib.get("time")
            if not raw_date:
                continue
            try:
                publication_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise ValueError(f"Invalid ECB publication date: {raw_date}") from exc
            if publication_date in snapshots:
                raise ValueError(
                    f"ECB history contains duplicate publication date: {raw_date}"
                )

            rates: dict[str, Decimal] = {"EUR": Decimal("1.0")}
            for quote_element in day_element.iter():
                currency = quote_element.attrib.get("currency")
                raw_rate = quote_element.attrib.get("rate")
                if not currency or not raw_rate:
                    continue
                code = currency.upper()
                if code in rates:
                    raise ValueError(
                        f"Duplicate ECB currency quotation: {code} on {raw_date}"
                    )
                rates[code] = CurrencyRateSyncService._parse_quote(code, raw_rate)

            if len(rates) < 2:
                raise ValueError(
                    f"ECB publication snapshot {raw_date} contained no currency quotations."
                )
            snapshots[publication_date] = rates

        return dict(sorted(snapshots.items()))

    @staticmethod
    def _persist_history(
        *,
        db: Session,
        snapshots: Mapping[date, Mapping[str, Decimal]],
    ) -> tuple[int, int, int]:
        """Upsert ECB snapshots without overwriting another provider's rows."""
        publication_dates = sorted(snapshots)
        currency_codes = sorted(
            {currency for rates in snapshots.values() for currency in rates}
        )
        existing_rows = (
            db.query(CurrencyRate)
            .filter(
                CurrencyRate.from_currency == "EUR",
                CurrencyRate.to_currency.in_(currency_codes),
                CurrencyRate.rate_date.in_(publication_dates),
            )
            .all()
        )
        existing_by_key: dict[tuple[date, str], CurrencyRate] = {}
        for row in existing_rows:
            key = (row.rate_date, str(row.to_currency).upper())
            if key in existing_by_key:
                raise ValueError(
                    "Duplicate persisted ECB currency-rate rows for "
                    f"EUR/{key[1]} on {key[0]}."
                )
            existing_by_key[key] = row

        inserted = 0
        updated = 0
        unchanged = 0
        new_rows: list[CurrencyRate] = []

        for publication_date, rates in snapshots.items():
            for currency, rate in rates.items():
                existing = existing_by_key.get((publication_date, currency))
                if existing is None:
                    new_rows.append(
                        CurrencyRate(
                            from_currency="EUR",
                            to_currency=currency,
                            exchange_rate=float(rate),
                            provider="ECB",
                            rate_date=publication_date,
                        )
                    )
                    inserted += 1
                    continue

                if str(existing.provider or "").upper() != "ECB":
                    raise ValueError(
                        "Currency-rate provenance conflict for EUR/"
                        f"{currency} on {publication_date}: existing provider is "
                        f"{existing.provider!r}, not ECB."
                    )

                existing_value = Decimal(str(existing.exchange_rate))
                if existing_value == rate:
                    unchanged += 1
                else:
                    existing.exchange_rate = float(rate)
                    updated += 1

        if new_rows:
            db.add_all(new_rows)
        db.flush()
        return inserted, updated, unchanged

    @staticmethod
    def _persist_rates(
        db: Session,
        rates: dict[str, Decimal],
        rate_date: date,
    ) -> None:
        """Backward-compatible single-publication persistence helper."""
        CurrencyRateSyncService._persist_history(
            db=db,
            snapshots={rate_date: rates},
        )
        db.commit()
