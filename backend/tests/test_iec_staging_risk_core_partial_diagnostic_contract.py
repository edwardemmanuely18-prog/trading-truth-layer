"""Contract tests for sanitized risk acquisition failure diagnostics."""
from __future__ import annotations

import json

from iec_staging_risk_core_claim_acquisition_e2e import (
    _print_risk_acquisition_diagnostics,
    _risk_acquisition_diagnostic_summary,
)


def test_summary_surfaces_transport_registration_and_page_level_reason_codes() -> None:
    response = {
        "status": "PARTIAL",
        "transport_outcome": "SUCCEEDED",
        "registration_outcome": "PARTIAL",
        "canonical_availability_state": "AVAILABLE",
        "registered_evidence_refs": ["raw-ref-1", "raw-ref-2"],
        "registered_source_metric_refs": [],
        "routes": [{
            "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
            "transport_outcome": "SUCCEEDED",
            "registration_outcome": "PARTIAL",
            "registered_evidence_refs": ["raw-ref-1", "raw-ref-2"],
            "registered_source_metric_refs": [],
        }],
        "requirements": [{
            "availability_state": "AVAILABLE",
            "requested": True,
            "supported": True,
            "authorized": True,
            "returned": True,
            "registered": False,
            "records_returned": 2,
            "coverage_ratio": 1.0,
            "observed_record_types": ["RISK_SNAPSHOT"],
            "observed_fields": ["GROSS_EXPOSURE", "NET_EXPOSURE"],
            "limitations": ["SOURCE_METRIC_REGISTRATION_NOT_DURABLE"],
            "reason_codes": ["SOURCE_METRIC_REGISTRATION_PARTIAL"],
            "evidence_refs": ["raw-ref-1", "raw-ref-2"],
            "registered_source_metric_refs": [],
        }],
        "errors": [{"stage": "SOURCE_METRIC_REGISTRATION", "reason": "SOURCE_METRIC_REGISTRATION_PARTIAL"}],
    }

    summary = _risk_acquisition_diagnostic_summary(response)

    assert summary["status"] == "PARTIAL"
    assert summary["transport_outcome"] == "SUCCEEDED"
    assert summary["registration_outcome"] == "PARTIAL"
    assert summary["registered_evidence_ref_count"] == 2
    assert summary["registered_source_metric_ref_count"] == 0
    assert summary["routes"][0]["registration_outcome"] == "PARTIAL"
    assert summary["requirements"][0]["records_returned"] == 2
    assert summary["requirements"][0]["limitations"] == ["SOURCE_METRIC_REGISTRATION_NOT_DURABLE"]
    assert summary["requirements"][0]["reason_codes"] == ["SOURCE_METRIC_REGISTRATION_PARTIAL"]
    assert summary["errors"][0]["stage"] == "SOURCE_METRIC_REGISTRATION"


def test_summary_never_copies_free_text_urls_secrets_or_raw_payload(capsys) -> None:
    sensitive_url = "postgresql://ttl_test_user:ttl_test_password@db.example.invalid/database"
    secret = "DO_NOT_PRINT_CURSOR_KEY_12345"
    raw_payload_marker = "DO_NOT_PRINT_RAW_RISK_PAYLOAD_67890"
    response = {
        "status": "PARTIAL",
        "transport_outcome": "PARTIAL",
        "registration_outcome": "PARTIAL",
        "errors": [{"stage": "Registration failed at " + sensitive_url, "reason": secret}],
        "requirements": [{
            "availability_state": "The source returned an unexpected free-form message",
            "limitations": [raw_payload_marker],
            "reason_codes": ["SAFE_MACHINE_CODE"],
            "observed_fields": ["account-id-with-punctuation"],
        }],
        "raw_payload": raw_payload_marker,
        "database_url": sensitive_url,
        "cursor_key": secret,
    }

    _print_risk_acquisition_diagnostics(response)
    captured = capsys.readouterr().out

    assert "RISK_ACQUISITION_DIAGNOSTIC_BEGIN" in captured
    assert "RISK_ACQUISITION_DIAGNOSTIC_END" in captured
    for forbidden in (sensitive_url, secret, raw_payload_marker, "account-id-with-punctuation"):
        assert forbidden not in captured
    assert "SAFE_MACHINE_CODE" in captured
    parsed_line = next(line for line in captured.splitlines() if line.startswith("{"))
    parsed = json.loads(parsed_line)
    assert parsed["requirements"][0]["availability_state"] == "UNAVAILABLE_OR_REDACTED"
    assert parsed["errors"][0]["reason"] == "UNAVAILABLE_OR_REDACTED"


def test_summary_is_bounded_and_ignores_unexpected_shapes() -> None:
    response = {
        "status": "COMPLETED",
        "routes": [None, "unexpected", {"dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER"}],
        "requirements": [None, {"records_returned": -9, "requested": "yes"}],
        "errors": ["free text", {"stage": "ROUTE_PLANNING", "reason": "CAPABILITY_NOT_SUPPORTED"}],
        "registered_evidence_refs": "not-a-list",
    }

    summary = _risk_acquisition_diagnostic_summary(response)

    assert summary["route_count"] == 1
    assert summary["requirement_count"] == 1
    assert summary["registered_evidence_ref_count"] == 0
    assert summary["requirements"][0]["records_returned"] is None
    assert summary["requirements"][0]["requested"] is None
    assert summary["errors"] == [{"stage": "ROUTE_PLANNING", "reason": "CAPABILITY_NOT_SUPPORTED"}]
