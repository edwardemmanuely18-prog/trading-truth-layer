from app.services.investigation_center_v2.services.evidence_relevance import (
    METHODOLOGY_VERSION,
    assess_evidence_relevance,
)


def _requirement():
    return {
        "evidence_family": "Account activity",
        "record_types_json": ["Statement", "Transaction history"],
        "required_fields_json": ["Transaction date", "Amount", "Currency"],
        "scope_json": {
            "included_subjects": [{"subject_id": "SUBJECT-01", "name": "Example Client"}],
            "jurisdictions": ["Tanzania"],
            "time_window": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-12-31T23:59:59Z"},
        },
    }


def _record(evidence_type, *, metadata=None, canonical=None, provenance=None, provider=None):
    return {
        "workspace_id": 7,
        "canonical_evidence_id": "CE-TEST-001",
        "evidence_type": evidence_type,
        "provider": provider or {"provider_name": "Test Broker", "provider_platform": "MT5"},
        "metadata": metadata or {},
        "canonical_payload": canonical or {},
        "provenance_payload": provenance or {"source_references": [{"source_kind": "BROKER"}]},
    }


def test_deposit_and_account_records_receive_record_specific_assessments():
    requirement = _requirement()
    deposit = _record(
        "DEPOSIT",
        metadata={"amount": 250.0, "currency": "USD", "transaction_date": "2026-04-10", "jurisdiction": "Tanzania"},
        canonical={"deposit": {"subject_name": "Example Client"}},
    )
    account = _record(
        "ACCOUNT",
        metadata={"currency": "USD", "account_status": "ACTIVE", "jurisdiction": "Tanzania"},
        canonical={"account": {"subject_name": "Example Client"}},
    )

    deposit_result = assess_evidence_relevance(deposit, requirement, source_category="BROKER_ACCOUNTS")
    account_result = assess_evidence_relevance(account, requirement, source_category="BROKER_ACCOUNTS")

    assert deposit_result["methodology_version"] == METHODOLOGY_VERSION
    assert deposit_result["state"] == "POTENTIAL_MATCH"  # Explicit type list not met; family mapping supports activity.
    assert account_result["state"] == "POTENTIAL_MATCH"
    deposit_dimensions = {item["key"]: item for item in deposit_result["dimensions"]}
    account_dimensions = {item["key"]: item for item in account_result["dimensions"]}
    assert deposit_dimensions["required_fields"]["matched_items"] == ["Transaction date", "Amount", "Currency"]
    assert account_dimensions["required_fields"]["matched_items"] == ["Currency"]
    assert deposit_dimensions["evidence_type"]["status"] == "PARTIAL"
    assert account_dimensions["evidence_type"]["status"] == "PARTIAL"
    assert deposit_dimensions["temporal_scope"]["status"] == "MATCH"
    assert account_dimensions["temporal_scope"]["status"] == "UNKNOWN"
    assert deposit_result["explanation"] != account_result["explanation"] or deposit_result["limitations"] != account_result["limitations"]


def test_empty_or_sentinel_field_values_are_not_counted_as_available():
    requirement = {"required_fields_json": ["Amount", "Currency"], "scope_json": {}}
    record = _record("DEPOSIT", metadata={"amount": " ", "currency": "N/A"})
    result = assess_evidence_relevance(record, requirement)
    dimension = next(item for item in result["dimensions"] if item["key"] == "required_fields")
    assert dimension["status"] == "UNKNOWN"
    assert dimension["matched_items"] == []
    assert dimension["missing_items"] == ["Amount", "Currency"]


def test_zero_and_false_are_present_values_not_missing():
    requirement = {"required_fields_json": ["Amount", "Is Reconciled"], "scope_json": {}}
    record = _record("ACCOUNT_STATEMENT", metadata={"amount": 0, "is_reconciled": False})
    result = assess_evidence_relevance(record, requirement)
    dimension = next(item for item in result["dimensions"] if item["key"] == "required_fields")
    assert dimension["status"] == "MATCH"
    assert dimension["matched_items"] == ["Amount", "Is Reconciled"]


def test_field_aliases_match_semantically_equivalent_registry_keys():
    requirement = {"required_fields_json": ["Transaction date", "Amount"], "scope_json": {}}
    record = _record("TRADE", canonical={"execution": {"trade_date": "2026-05-01", "gross_amount": 10}})
    result = assess_evidence_relevance(record, requirement)
    dimension = next(item for item in result["dimensions"] if item["key"] == "required_fields")
    assert dimension["status"] == "MATCH"


def test_explicit_subject_mismatch_is_not_a_match():
    requirement = _requirement()
    record = _record(
        "BANK_STATEMENT",
        metadata={"subject_name": "Different Client", "period_start": "2026-02-01", "period_end": "2026-02-28", "jurisdiction": "Tanzania"},
        canonical={"statement": {"transactions": [{"transaction_date": "2026-02-10", "amount": 20, "currency": "TZS"}]}},
    )
    result = assess_evidence_relevance(record, requirement)
    assert result["state"] == "NOT_MATCH"
    dimension = next(item for item in result["dimensions"] if item["key"] == "subject")
    assert dimension["status"] == "MISMATCH"


def test_missing_subject_remains_unknown_and_does_not_create_a_false_mismatch():
    requirement = _requirement()
    record = _record("BANK_STATEMENT", metadata={"period_start": "2026-02-01", "period_end": "2026-02-28", "jurisdiction": "TZ"},
                     canonical={"transactions": [{"transaction_date": "2026-02-10", "amount": 20, "currency": "TZS"}]})
    result = assess_evidence_relevance(record, requirement)
    assert result["state"] == "POTENTIAL_MATCH"
    dimension = next(item for item in result["dimensions"] if item["key"] == "subject")
    assert dimension["status"] == "UNKNOWN"


def test_temporal_non_overlap_is_explicit_mismatch():
    requirement = {"evidence_family": "Account activity", "scope_json": {"time_window": {"start": "2026-01-01", "end": "2026-12-31"}}}
    record = _record("BANK_STATEMENT", metadata={"period_start": "2024-01-01", "period_end": "2024-02-01"})
    result = assess_evidence_relevance(record, requirement)
    assert result["state"] == "NOT_MATCH"
    assert next(item for item in result["dimensions"] if item["key"] == "temporal_scope")["status"] == "MISMATCH"


def test_temporal_overlap_requires_usable_boundaries():
    requirement = {"evidence_family": "Account activity", "scope_json": {"time_window": {"start": "2026-01-01", "end": "2026-12-31"}}}
    record = _record("BANK_STATEMENT", metadata={"period_start": "2026-02-01", "period_end": "2026-03-01"})
    result = assess_evidence_relevance(record, requirement)
    assert next(item for item in result["dimensions"] if item["key"] == "temporal_scope")["status"] == "MATCH"


def test_country_code_alias_matches_tanzania_scope():
    requirement = {"scope_json": {"jurisdictions": ["Tanzania"]}}
    record = _record("ACCOUNT", metadata={"country_code": "TZ"})
    result = assess_evidence_relevance(record, requirement)
    assert next(item for item in result["dimensions"] if item["key"] == "jurisdiction")["status"] == "MATCH"


def test_unknown_generic_document_type_is_not_rejected_without_inspecting_contents():
    requirement = _requirement()
    record = _record("DOCUMENT", metadata={"registered_source": "Imported document"})
    result = assess_evidence_relevance(record, requirement)
    assert result["state"] == "INSUFFICIENT_METADATA"
    assert next(item for item in result["dimensions"] if item["key"] == "evidence_type")["status"] == "UNKNOWN"


def test_explicit_source_constraint_is_assessed_without_exposing_raw_values():
    requirement = {"scope_json": {"accepted_providers": ["Required Broker"]}}
    record = _record("STATEMENT", provider={"provider_name": "Other Broker"}, metadata={"account_id": "PRIVATE-ACCOUNT-01"})
    result = assess_evidence_relevance(record, requirement, source_category="BROKER_ACCOUNTS")
    assert result["state"] == "NOT_MATCH"
    assert next(item for item in result["dimensions"] if item["key"] == "source_provenance")["status"] == "MISMATCH"
    serialized = str(result)
    assert "PRIVATE-ACCOUNT-01" not in serialized
    assert "Other Broker" not in serialized


def test_assessment_is_versioned_non_probabilistic_and_contains_no_payload_values():
    requirement = {"required_fields_json": ["Amount"], "scope_json": {}}
    record = _record("DEPOSIT", metadata={"amount": "CONFIDENTIAL-AMOUNT-123"})
    result = assess_evidence_relevance(record, requirement)
    assert result["methodology_version"] == "IIS-ERM-1.0.0"
    assert result["is_probability"] is False
    assert "CONFIDENTIAL-AMOUNT-123" not in str(result)


def test_adapter_recomputes_assessment_from_workspace_scoped_canonical_lookup():
    from app.services.investigation_center_v2.integrations.evidence_registry import EvidenceRegistryAdapter

    record = _record("DEPOSIT", metadata={"amount": 0, "currency": "USD"})
    record["canonical_evidence_id"] = "CE-AUDIT-01"
    record["workspace_id"] = 7
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: record
        if workspace_id == 7 and canonical_id == "CE-AUDIT-01" else None,
        search=lambda *_: [],
    )
    assessment = adapter.assess_identity_relevance(
        workspace_id=7,
        canonical_evidence_id="CE-AUDIT-01",
        requirement={"evidence_family": "Account activity", "required_fields_json": ["Amount"]},
    )
    assert assessment["methodology_version"] == METHODOLOGY_VERSION
    assert assessment["dimensions"]


def test_adapter_relevance_lookup_rejects_cross_workspace_records():
    import pytest
    from app.services.investigation_center_v2.integrations.evidence_registry import EvidenceRegistryAdapter

    record = _record("DEPOSIT")
    record["canonical_evidence_id"] = "CE-OTHER-WORKSPACE"
    record["workspace_id"] = 8
    adapter = EvidenceRegistryAdapter(lookup=lambda *_: record, search=lambda *_: [])
    with pytest.raises(KeyError):
        adapter.assess_identity_relevance(
            workspace_id=7,
            canonical_evidence_id="CE-OTHER-WORKSPACE",
            requirement={"evidence_family": "Account activity"},
        )
