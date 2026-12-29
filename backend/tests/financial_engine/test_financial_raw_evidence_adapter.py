"""
Trading Truth Layer (TTL)

Financial Infrastructure Engine

Financial -> UEA RawEvidence Adapter Tests
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.evidence_acquisition.financial_engine.models import (
    CashBalanceEvidence,
    Currency,
    FinancialAccount,
    FinancialAccountType,
    FinancialInstitution,
    FinancialProvider,
    FinancialEvidencePackage,
)

from app.services.evidence_acquisition.financial_engine.raw_evidence_adapter import (
    FinancialPackageRawEvidenceAdapter,
)

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceType,
)


def build_account() -> FinancialAccount:
    institution = FinancialInstitution(
        institution_id="INST-001",
        provider=FinancialProvider.SWIFT,
        legal_name="TTL Test Institution",
        bic="TESTXXMMXXX",
        country="TZ",
    )

    return FinancialAccount(
        account_id="ACC-001",
        institution=institution,
        account_number="TEST-ACCOUNT-001",
        account_name="TTL Test Account",
        account_type=FinancialAccountType.CURRENT,
        currency=Currency(code="USD"),
    )


def test_cash_balance_adapts_to_balance_raw_evidence():
    observed = datetime(
        2026,
        9,
        2,
        10,
        0,
        tzinfo=timezone.utc,
    )
    synchronized = datetime(
        2026,
        9,
        2,
        10,
        5,
        tzinfo=timezone.utc,
    )

    account = build_account()

    balance = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        evidence_type="cash_balance",
        acquired_at=observed,
        synchronized_at=synchronized,
        account=account,
        source_reference="SWIFT-BAL-001",
        available_balance=Decimal("1000.25"),
        ledger_balance=Decimal("1050.25"),
        booked_balance=Decimal("1050.25"),
        pending_balance=Decimal("50.00"),
        currency=Currency(code="USD"),
        value_date=datetime(
            2026,
            9,
            1,
            0,
            0,
            tzinfo=timezone.utc,
        ),
    )

    raw = FinancialPackageRawEvidenceAdapter().adapt_evidence(
        balance,
        workspace_id=42,
        provider_id="pc-fin-001",
    )

    assert raw.evidence_type is EvidenceType.BALANCE
    assert raw.provider_name == "SWIFT"
    assert raw.provider_platform == "Financial Infrastructure"
    assert raw.broker_account_id == "ACC-001"
    assert raw.provider_ids.external_id == "SWIFT-BAL-001"

    assert raw.trading.cash == 1000.25
    assert raw.trading.balance == 1050.25
    assert raw.trading.current_balance == 1050.25
    assert raw.trading.available_cash == 50.0
    assert raw.trading.currency == "USD"

    assert raw.observation_time == observed
    assert raw.timing.synchronized_at == synchronized
    assert raw.observation_time != raw.timing.synchronized_at
    assert raw.custom_fields["provider_value_date"] == "2026-09-01T00:00:00+00:00"
    assert raw.custom_fields["source_observation_basis"] == (
        "FINANCIAL_ACQUISITION_RESULT_CAPTURE"
    )
    assert raw.metadata.additional_metadata["source_engine"] == "FINANCIAL_ENGINE"
    assert raw.metadata.additional_metadata["acquisition_method"] == "provider_api"

    assert raw.evidence_hash is not None
    assert raw.validate() == []


def test_provider_reference_is_preserved_from_source_reference():
    account = build_account()

    balance = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        account=account,
        source_reference="NATIVE-REFERENCE-001",
        currency=Currency(code="USD"),
    )

    raw = FinancialPackageRawEvidenceAdapter().adapt_evidence(
        balance,
    )

    assert raw.provider_ids.external_id == "NATIVE-REFERENCE-001"
    assert raw.custom_fields["provider_reference"] == "NATIVE-REFERENCE-001"
    assert (
        raw.metadata.additional_metadata["provider_reference"]
        == "NATIVE-REFERENCE-001"
    )


def test_package_adaptation_preserves_evidence_order_and_ids():
    account = build_account()

    first = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        account=account,
        source_reference="REF-001",
        currency=Currency(code="USD"),
    )

    second = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        account=account,
        source_reference="REF-002",
        currency=Currency(code="USD"),
    )

    package = FinancialEvidencePackage(
        account=account,
        cash_balances=[first, second],
    )

    result = FinancialPackageRawEvidenceAdapter().adapt_package(
        package,
        workspace_id=42,
    )

    assert [item.provider_ids.external_id for item in result] == [
        "REF-001",
        "REF-002",
    ]

    assert [
        item.metadata.synchronization.synchronization_sequence
        for item in result
    ] == [1, 2]


def test_accountless_evidence_requires_explicit_account_scope():
    evidence = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        source_reference="REF-NO-ACCOUNT",
        currency=Currency(code="USD"),
    )

    with pytest.raises(ValueError, match="account identity"):
        FinancialPackageRawEvidenceAdapter().adapt_evidence(
            evidence,
        )



def test_financial_point_in_time_snapshot_without_provider_observation_gets_capture_basis():
    account = build_account()
    balance = CashBalanceEvidence(
        provider=FinancialProvider.SWIFT,
        evidence_type="cash_balance",
        account=account,
        source_reference="SWIFT-BAL-CAPTURE-001",
        available_balance=Decimal("1000.25"),
        ledger_balance=Decimal("1050.25"),
        currency=Currency(code="USD"),
    )

    raw = FinancialPackageRawEvidenceAdapter().adapt_evidence(
        balance,
        workspace_id=42,
        provider_id="pc-fin-001",
    )

    assert raw.evidence_type is EvidenceType.BALANCE
    assert raw.timing.observed_at is not None
    assert raw.custom_fields["source_observation_basis"] == (
        "FINANCIAL_ACQUISITION_RESULT_CAPTURE"
    )
    assert raw.custom_fields["observation_capture_version"] == (
        "UEA_POINT_IN_TIME_CAPTURE_V1"
    )
    assert raw.metadata.transport.payload_hash
    assert raw.metadata.transport.evidence_hash
