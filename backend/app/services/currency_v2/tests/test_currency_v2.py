from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.app.services.currency_v2 import (
    CurrencyNormalizationContextStatus,
    CurrencyNormalizationEngine,
    CurrencyNormalizationMode,
    CurrencyNormalizationService,
    CurrencyNormalizationStatus,
    CurrencyRate,
    CurrencyRateResolver,
    CurrencyRateCache,
    RateConflictError,
    RateStaleError,
    UnsupportedCurrencyError,
)
from backend.app.services.currency_v2.registry_adapter import CurrencyEvidenceRegistryAdapter


class FakeHistoricalProvider:
    def __init__(self, rates: dict[tuple[str, str], CurrencyRate | None]):
        self.rates = rates
        self.calls = 0

    def get_rate(self, *, from_currency, to_currency, rate_date, rate_timestamp):
        self.calls += 1
        return self.rates.get((from_currency, to_currency))


class FakeLiveProvider:
    def __init__(self, rate: CurrencyRate | None):
        self.rate = rate
        self.calls = 0

    def get_rate(self, *, from_currency, to_currency, rate_date, rate_timestamp):
        self.calls += 1
        if (from_currency, to_currency) == (self.rate.from_currency, self.rate.to_currency):
            return self.rate
        return None


def test_multi_currency_normalization_preserves_native_values_and_field_identity():
    provider = FakeHistoricalProvider(
        {
            ("GBP", "USD"): CurrencyRate(
                from_currency="GBP",
                to_currency="USD",
                rate=Decimal("1.25"),
                rate_date=date(2026, 9, 1),
                provider="TEST-FX",
                source="historical-fixture",
                rate_id="fx-1",
            ),
        }
    )
    resolver = CurrencyRateResolver(historical_provider=provider)
    service = CurrencyNormalizationService(resolver=resolver)

    evidence = [
        {
            "evidence_id": "E-001",
            "currency": "USD",
            "balance": Decimal("100000"),
            "observed_at": "2026-09-01T12:00:00+00:00",
            "provider": "BROKER-A",
            "provider_reference": "A-001",
        },
        {
            "evidence_id": "E-002",
            "currency": "GBP",
            "amount": Decimal("80000"),
            "observed_at": "2026-09-01T12:00:00+00:00",
            "provider": "BROKER-B",
            "provider_reference": "B-001",
            "raw_payload_hash": "sha256:B",
        },
    ]
    original = [dict(item) for item in evidence]

    context, projections = service.normalize_claim_evidence(
        workspace_id=7,
        claim_id=11,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        evidence=evidence,
    )

    assert context.status is CurrencyNormalizationContextStatus.COMPLETE
    assert len(projections) == 2
    assert projections[0].field == "balance"
    assert projections[0].normalized_amount == Decimal("100000")
    assert projections[1].field == "amount"
    assert projections[1].native_amount == Decimal("80000")
    assert projections[1].normalized_amount == Decimal("100000.00")
    assert projections[1].rate_provider == "TEST-FX"
    assert projections[1].metadata["source_reference"] == "B-001"
    assert projections[1].metadata["source_integrity_hash"] == "sha256:B"
    assert projections[1].metadata["normalization_id"] == context.normalization_id
    assert all(entry.normalization_id == context.normalization_id for entry in context.entries)
    assert evidence == original


def test_multiple_monetary_fields_same_evidence_have_distinct_observation_keys():
    adapter = CurrencyEvidenceRegistryAdapter(monetary_fields=("balance", "equity", "net_pnl"))
    observations = adapter.extract_observations(
        [
            {
                "evidence_id": "E-10",
                "currency": "USD",
                "balance": "100",
                "equity": "110",
                "net_pnl": "10",
            }
        ]
    )
    assert [o["field"] for o in observations] == ["balance", "equity", "net_pnl"]
    assert [f"{o['evidence_id']}:{o['field']}" for o in observations] == [
        "E-10:balance",
        "E-10:equity",
        "E-10:net_pnl",
    ]


def test_inverse_rate_preserves_provider_provenance():
    provider = FakeHistoricalProvider(
        {
            ("USD", "GBP"): CurrencyRate(
                from_currency="USD",
                to_currency="GBP",
                rate=Decimal("0.8"),
                rate_date=date(2026, 9, 1),
                provider="TEST-FX",
                source="inverse-source",
                rate_id="fx-inverse",
            ),
        }
    )
    resolver = CurrencyRateResolver(historical_provider=provider)
    rate = resolver.resolve(
        from_currency="GBP",
        to_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        rate_date=date(2026, 9, 1),
    )
    assert rate.rate == Decimal("1.25")
    assert rate.provider == "TEST-FX"
    assert rate.source == "inverse-source"
    assert rate.metadata["derived_from_inverse"] is True
    assert rate.rate_id == "inverse:fx-inverse"


def test_context_is_partial_when_some_observations_fail():
    provider = FakeHistoricalProvider({})
    engine = CurrencyNormalizationEngine(resolver=CurrencyRateResolver(historical_provider=provider))
    context, projections = engine.normalize_observations(
        workspace_id=1,
        claim_id=2,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        observations=[
            {"evidence_id": "E-1", "field": "amount", "amount": "100", "currency": "USD"},
            {"evidence_id": "E-2", "field": "amount", "amount": "100", "currency": "GBP"},
        ],
    )
    assert context.status is CurrencyNormalizationContextStatus.PARTIAL
    assert len(context.successful_entries) == 1
    assert len(context.failed_entries) == 1
    assert projections[1].status is CurrencyNormalizationStatus.RATE_UNAVAILABLE


def test_context_is_inconclusive_when_all_observations_fail():
    engine = CurrencyNormalizationEngine(resolver=CurrencyRateResolver())
    context, projections = engine.normalize_observations(
        workspace_id=1,
        claim_id=2,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        observations=[
            {"evidence_id": "E-1", "field": "amount", "amount": "100", "currency": "GBP"},
            {"evidence_id": "E-2", "field": "amount", "amount": "bad", "currency": "EUR"},
        ],
    )
    assert context.status is CurrencyNormalizationContextStatus.INCONCLUSIVE
    assert {p.status for p in projections} == {
        CurrencyNormalizationStatus.RATE_UNAVAILABLE,
        CurrencyNormalizationStatus.INVALID_AMOUNT,
    }


def test_invalid_amount_is_not_collapsed_into_rate_unavailable():
    engine = CurrencyNormalizationEngine(resolver=CurrencyRateResolver())
    context, projections = engine.normalize_observations(
        workspace_id=1,
        claim_id=None,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        observations=[
            {"evidence_id": "E-1", "field": "amount", "amount": "not-a-number", "currency": "EUR"},
        ],
    )
    assert context.entries[0].status is CurrencyNormalizationStatus.INVALID_AMOUNT
    assert projections[0].status is CurrencyNormalizationStatus.INVALID_AMOUNT


def test_live_cached_stale_rate_is_rejected():
    now = datetime.now(timezone.utc)
    stale_rate = CurrencyRate(
        from_currency="GBP",
        to_currency="USD",
        rate=Decimal("1.25"),
        rate_timestamp=now - timedelta(hours=2),
        provider="TEST-LIVE",
    )
    cache = CurrencyRateCache()
    cache.set(stale_rate, mode=CurrencyNormalizationMode.LIVE)
    resolver = CurrencyRateResolver(max_live_age_seconds=60)
    engine = CurrencyNormalizationEngine(resolver=resolver, cache=cache)
    context, projections = engine.normalize_observations(
        workspace_id=1,
        claim_id=None,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.LIVE,
        observations=[
            {"evidence_id": "E-1", "field": "amount", "amount": "100", "currency": "GBP"},
        ],
    )
    assert context.status is CurrencyNormalizationContextStatus.INCONCLUSIVE
    assert projections[0].status is CurrencyNormalizationStatus.RATE_STALE
    assert projections[0].normalized_amount is None


def test_unsupported_currency_has_explicit_status():
    resolver = CurrencyRateResolver(supported_currencies={"USD", "GBP"})
    engine = CurrencyNormalizationEngine(resolver=resolver)
    context, projections = engine.normalize_observations(
        workspace_id=1,
        claim_id=None,
        reporting_currency="USD",
        mode=CurrencyNormalizationMode.HISTORICAL,
        observations=[
            {"evidence_id": "E-1", "field": "amount", "amount": "100", "currency": "EUR"},
        ],
    )
    assert projections[0].status is CurrencyNormalizationStatus.UNSUPPORTED_CURRENCY
    assert context.status is CurrencyNormalizationContextStatus.INCONCLUSIVE
