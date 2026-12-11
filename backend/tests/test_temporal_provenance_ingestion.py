from datetime import datetime, timezone
import hashlib
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.core.temporal_values import (
    TemporalValueError,
    build_trade_temporal_provenance,
    parse_epoch_timestamp,
    parse_temporal_value,
    restore_trade_temporal_provenance,
    serialize_temporal_event,
)
from app.services.adapters.csv_adapter import CSVTradeAdapter
from app.services.provider_reporting_engine.normalizer import ReportNormalizer
from app.services.trade_import import (
    build_trade_fingerprint,
    build_stream_event_payload,
    parse_datetime as package_parse_datetime,
    process_import_rows,
)
from app.services.adapters.ibkr_adapter import IBKRTradeAdapter


def test_explicit_offset_is_normalized_to_utc_and_source_offset_preserved():
    parsed = parse_temporal_value("2026-11-21T12:00:00+03:00")

    assert parsed.canonical_utc == "2026-11-21T09:00:00Z"
    assert parsed.storage_utc_naive == datetime(2026, 11, 21, 9, 0)
    assert parsed.source_offset_seconds == 10_800
    assert parsed.time_basis == "EXPLICIT_OFFSET"
    assert parsed.source_value == "2026-11-21T12:00:00+03:00"


def test_naive_timestamp_requires_declared_iana_timezone():
    with pytest.raises(TemporalValueError, match="no UTC offset or declared source timezone"):
        parse_temporal_value("2026-11-21 12:00:00")


def test_declared_source_timezone_preserves_fingerprint_wall_time():
    parsed = parse_temporal_value(
        "2026-11-21 12:00:00",
        source_timezone="Africa/Dar_es_Salaam",
    )

    assert parsed.canonical_utc == "2026-11-21T09:00:00Z"
    assert parsed.storage_utc_naive == datetime(2026, 11, 21, 9, 0)
    assert parsed.fingerprint_value == datetime(2026, 11, 21, 12, 0)
    assert parsed.source_timezone == "Africa/Dar_es_Salaam"
    assert parsed.time_basis == "SOURCE_TIMEZONE"


def test_unknown_timezone_is_rejected():
    with pytest.raises(TemporalValueError, match="Unknown IANA source timezone"):
        parse_temporal_value("2026-11-21 12:00:00", source_timezone="Mars/Olympus_Mons")


def test_dst_ambiguous_and_nonexistent_wall_times_are_rejected():
    with pytest.raises(TemporalValueError, match="ambiguous"):
        parse_temporal_value(
            "2026-11-01 01:30:00",
            source_timezone="America/New_York",
        )

    with pytest.raises(TemporalValueError, match="does not exist"):
        parse_temporal_value(
            "2026-03-08 02:30:00",
            source_timezone="America/New_York",
        )


def test_explicit_offset_is_authoritative_over_form_level_timezone_fallback():
    parsed = parse_temporal_value(
        "2026-11-21T12:00:00+00:00",
        source_timezone="Africa/Dar_es_Salaam",
    )
    assert parsed.canonical_utc == "2026-11-21T12:00:00Z"
    assert parsed.time_basis == "EXPLICIT_OFFSET"
    assert parsed.source_timezone is None


def test_date_only_is_not_an_instant():
    with pytest.raises(TemporalValueError, match="calendar date"):
        parse_temporal_value("2026-11-21")


def test_epoch_unit_must_be_explicit_and_seconds_are_utc():
    with pytest.raises(TemporalValueError, match="epoch unit"):
        parse_temporal_value(1_795_258_800)

    parsed = parse_epoch_timestamp(
        1_795_258_800,
        epoch_unit="seconds",
        source_system="MT5",
    )
    assert parsed.time_basis == "UNIX_EPOCH_UTC"
    assert parsed.source_timezone == "UTC"
    assert parsed.instant_utc.tzinfo is timezone.utc


def test_epoch_milliseconds_are_not_guessed_as_seconds():
    seconds = parse_epoch_timestamp(
        1_795_258_800,
        epoch_unit="seconds",
        source_system="MT5",
    )
    milliseconds = parse_epoch_timestamp(
        1_795_258_800_000,
        epoch_unit="milliseconds",
        source_system="MT5",
    )
    assert seconds.instant_utc == milliseconds.instant_utc
    assert milliseconds.precision == "millisecond"


def test_precision_beyond_python_microseconds_is_rejected():
    with pytest.raises(TemporalValueError, match="exceeds Python's microsecond resolution"):
        parse_temporal_value("2026-11-21T12:00:00.123456789Z")


def test_trade_provenance_round_trip_preserves_fingerprint_identity():
    opened = parse_temporal_value(
        "2026-11-21 12:00:00",
        source_timezone="Africa/Dar_es_Salaam",
    )
    closed = parse_temporal_value(
        "2026-11-21 12:30:00",
        source_timezone="Africa/Dar_es_Salaam",
    )
    provenance = build_trade_temporal_provenance(
        source_system="CSV",
        opened_at=opened,
        closed_at=closed,
        ingested_at=datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc),
    )

    restored_opened, restored_closed = restore_trade_temporal_provenance(provenance)
    assert restored_opened is not None
    assert restored_closed is not None
    assert restored_opened.fingerprint_value == datetime(2026, 11, 21, 12, 0)
    assert restored_opened.canonical_utc == "2026-11-21T09:00:00Z"
    assert restored_closed.canonical_utc == "2026-11-21T09:30:00Z"
    assert provenance["ingested_at_utc"] == "2026-11-21T10:00:00Z"


def test_legacy_trade_serializer_does_not_invent_utc():
    event = serialize_temporal_event(None, "opened_at")
    assert event["status"] == "LEGACY_UNVERIFIED"
    assert event["canonical_utc"] is None
    assert event["time_basis"] == "NOT_ESTABLISHED"


def test_csv_adapter_requires_timezone_for_naive_values_and_keeps_source_fields():
    content = (
        b"member_id,symbol,side,opened_at,entry_price,quantity,currency\n"
        b"7,EURUSD,BUY,2026-11-21 12:00:00,1.05,1.0,USD\n"
    )
    adapter = CSVTradeAdapter()

    with pytest.raises(ValueError, match="source timezone"):
        adapter.parse(content)

    rows, _ = adapter.parse(content, source_timezone="Africa/Dar_es_Salaam")
    row = rows[0]
    assert row.opened_at == datetime(2026, 11, 21, 12, 0)
    assert row.opened_at_storage_utc == datetime(2026, 11, 21, 9, 0)
    assert row.temporal_provenance["events"]["opened_at"]["canonical_utc"] == "2026-11-21T09:00:00Z"


def test_provider_normalizer_does_not_label_naive_datetime_as_utc():
    normalizer = ReportNormalizer()
    naive = datetime(2026, 11, 21, 12, 0)
    aware = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)

    assert normalizer._normalize_value(naive) == "2026-11-21T12:00:00"
    assert normalizer._normalize_value(aware) == "2026-11-21T12:00:00Z"


def test_csv_adapter_uses_row_level_source_timezone_when_no_upload_timezone():
    content = (
        b"member_id,symbol,side,opened_at,entry_price,quantity,currency,source_timezone\n"
        b"7,EURUSD,BUY,2026-11-21 12:00:00,1.05,1.0,USD,Africa/Dar_es_Salaam\n"
    )
    rows, _ = CSVTradeAdapter().parse(content)
    assert rows[0].opened_at_storage_utc == datetime(2026, 11, 21, 9, 0)
    assert rows[0].temporal_provenance["events"]["opened_at"]["source_timezone"] == "Africa/Dar_es_Salaam"


def _stub_optional_broker_detection_dependency(monkeypatch):
    # The source-snapshot test workspace intentionally omits this non-temporal
    # helper. Explicit CSV calls do not invoke it; provide a deterministic stub
    # so the canonical import bridge can still be exercised here.
    module = ModuleType("app.services.broker_detection_service")
    module.detect_source_from_headers = lambda _headers: "csv"
    monkeypatch.setitem(sys.modules, "app.services.broker_detection_service", module)
    strategy = ModuleType("app.services.strategy_classifier")
    strategy.classify_symbol = lambda _symbol: "unclassified"
    monkeypatch.setitem(sys.modules, "app.services.strategy_classifier", strategy)


def test_public_import_package_preserves_fingerprint_and_preview_round_trip(monkeypatch):
    _stub_optional_broker_detection_dependency(monkeypatch)
    original_wall_time = datetime(2026, 11, 21, 12, 0)
    # The canonical legacy importer formats numeric inputs to eight decimal
    # places. Assert that exact pre-existing fingerprint contract, not a new
    # UTC-derived fingerprint.
    expected_fingerprint = hashlib.sha256(
        "22|7|EURUSD|BUY|2026-11-21T12:00:00|1.05000000|1.00000000".encode("utf-8")
    ).hexdigest()
    result = process_import_rows(
        [
            {
                "workspace_id": 22,
                "member_id": 7,
                "symbol": "EURUSD",
                "side": "BUY",
                "quantity": 1.0,
                "entry_price": 1.05,
                "opened_at": "2026-11-21 12:00:00",
                "source_type": "csv",
            }
        ],
        source_type="csv",
        source_timezone="Africa/Dar_es_Salaam",
    )
    assert result["stats"]["accepted"] == 1
    normalized = result["normalized"][0]
    assert normalized["fingerprint"] == expected_fingerprint
    assert normalized["opened_at"] == "2026-11-21T09:00:00Z"
    assert normalized["temporal_provenance"]["events"]["opened_at"]["source_timezone"] == "Africa/Dar_es_Salaam"

    restored_payload = json.loads(json.dumps(normalized))
    restored_opened, restored_closed = restore_trade_temporal_provenance(
        restored_payload["temporal_provenance"]
    )
    assert restored_opened is not None
    assert restored_opened.storage_utc_naive == datetime(2026, 11, 21, 9, 0)
    assert restored_opened.fingerprint_value == original_wall_time
    assert restored_closed is None


def test_package_parse_datetime_is_strict_but_preserves_offset_representation():
    with pytest.raises(TemporalValueError):
        package_parse_datetime("2026-11-21 12:00:00")
    parsed = package_parse_datetime(
        "2026-11-21 12:00:00",
        source_timezone="Africa/Dar_es_Salaam",
    )
    assert parsed == datetime(2026, 11, 21, 12, 0)


def test_stream_event_public_helper_accepts_source_timezone_and_emits_utc_ingestion_time(monkeypatch):
    _stub_optional_broker_detection_dependency(monkeypatch)
    result = build_stream_event_payload(
        22,
        "webhook",
        {
            "member_id": 7,
            "symbol": "EURUSD",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 1.05,
            "opened_at": "2026-11-21 12:00:00",
        },
        source_timezone="Africa/Dar_es_Salaam",
    )
    assert result["trade"]["opened_at"] == "2026-11-21T09:00:00Z"
    assert result["ingested_at"].endswith("Z")


def test_ibkr_csv_adapter_requires_declared_timezone_for_naive_datetime():
    content = (
        b"Symbol,Buy/Sell,Quantity,Price,Date/Time,CurrencyPrimary\n"
        b"EURUSD,BUY,1,1.05,2026-11-21 12:00:00,USD\n"
    )
    adapter = IBKRTradeAdapter()
    with pytest.raises(ValueError, match="source timezone"):
        adapter.parse(content)
    rows, source = adapter.parse(content, source_timezone="Africa/Dar_es_Salaam")
    assert source == "ibkr"
    assert rows[0].opened_at_storage_utc == datetime(2026, 11, 21, 9, 0)
    assert rows[0].temporal_provenance["events"]["opened_at"]["canonical_utc"] == "2026-11-21T09:00:00Z"


def test_ibkr_native_importer_does_not_fabricate_execution_time():
    source_path = Path(__file__).resolve().parents[1] / "app/services/trade_import/ibkr_importer.py"
    source = source_path.read_text(encoding="utf-8")
    assert "datetime.utcnow()" not in source
    assert "parse_temporal_value(" in source
    assert "source_timezone=source_timezone" in source
