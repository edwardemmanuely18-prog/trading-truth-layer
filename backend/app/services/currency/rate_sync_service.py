import requests

from decimal import Decimal
from datetime import date, datetime
from sqlalchemy.orm import Session

import xml.etree.ElementTree as ET

from app.models.currency_rate import CurrencyRate


ECB_DAILY_XML_URL = (
    "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
)


class CurrencyRateSyncService:

    @staticmethod
    def sync(
        db: Session,
    ) -> int:

        response = requests.get(
            ECB_DAILY_XML_URL,
            timeout=30,
        )

        response.raise_for_status()

        xml_data = response.text

        rate_date, rates = CurrencyRateSyncService._extract_snapshot(xml_data)

        CurrencyRateSyncService._persist_rates(
            db=db,
            rates=rates,
            rate_date=rate_date,
        )

        return len(
            rates,
        )

    @staticmethod
    def _extract_snapshot(xml_data: str) -> tuple[date, dict[str, Decimal]]:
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
                try:
                    value = Decimal(raw_rate)
                except Exception as exc:
                    raise ValueError(f"Invalid ECB rate for {currency}") from exc
                if value <= 0 or not value.is_finite():
                    raise ValueError(f"Non-positive or non-finite ECB rate for {currency}")
                rates[currency.upper()] = value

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
    def _extract_rates(xml_data: str) -> dict[str, Decimal]:
        """Backward-compatible quote-only parser backed by the validated snapshot parser."""
        return CurrencyRateSyncService._extract_snapshot(xml_data)[1]

    @staticmethod
    def _persist_rates(
        db: Session,
        rates: dict[str, Decimal],
        rate_date: date,
    ) -> None:
        if not isinstance(rate_date, date):
            raise ValueError("An explicit ECB publication date is required.")

        #
        # ECB publishes EUR as the canonical
        # reference currency.
        #
        BASE_CURRENCY = "EUR"

        for currency, rate in rates.items():

            existing = (
                db.query(
                    CurrencyRate,
                )
                .filter(
                    CurrencyRate.from_currency == BASE_CURRENCY,
                    CurrencyRate.to_currency == currency,
                    CurrencyRate.rate_date == rate_date,
                )
                .first()
            )

            if existing:
                if str(existing.provider or "").upper() != "ECB":
                    raise ValueError(
                        f"Currency-rate provenance conflict for {BASE_CURRENCY}/{currency} "
                        f"on {rate_date}: existing provider is {existing.provider!r}, not ECB."
                    )
                existing.exchange_rate = float(rate)

            else:

                db.add(
                    CurrencyRate(

                        from_currency=BASE_CURRENCY,

                        to_currency=currency,

                        exchange_rate=float(
                            rate,
                        ),

                        provider="ECB",

                        rate_date=rate_date,

                    )
                )

        db.commit()
