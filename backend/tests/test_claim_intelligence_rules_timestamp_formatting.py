from app.services.claim_operations_v2.claim_intelligence_rules import ClaimIntelligenceRules


def test_epoch_timestamp_is_rendered_as_canonical_utc():
    assert ClaimIntelligenceRules._format_text_timestamp("1700000000") == "14 Nov 2023, 22:13:20 UTC"


def test_offset_aware_timestamp_is_normalized_to_utc():
    assert (
        ClaimIntelligenceRules._format_text_timestamp("2026-11-22T12:00:00+03:00")
        == "22 Nov 2026, 09:00:00 UTC"
    )


def test_naive_timestamp_is_not_assigned_an_assumed_timezone():
    assert (
        ClaimIntelligenceRules._format_text_timestamp("2026-11-22T12:00:00")
        == "22 Nov 2026, 12:00:00 (timezone not provided)"
    )


def test_date_only_value_remains_a_calendar_date():
    assert ClaimIntelligenceRules._format_text_timestamp("2026-11-22") == "22 Nov 2026"
