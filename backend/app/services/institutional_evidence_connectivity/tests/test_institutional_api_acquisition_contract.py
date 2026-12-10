"""Contract tests for the bounded institutional HTTP(S) acquisition response."""
from datetime import datetime, timezone

import pytest

from institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    _safe_source_error_code_from_bytes,
    inspect_capability_snapshot,
    validate_acquisition_document,
    validate_capability_document,
)


NOW = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
START = "2026-10-12T11:00:00Z"
END = "2026-10-12T12:00:00Z"


def response(**overrides):
    document = {
        "contract": "TTL_INSTITUTIONAL_ACQUISITION_RESULT",
        "version": "1.0",
        "system_id": "risk-core",
        "schema_version": "risk-v1",
        "request_id": "request-1",
        "records": [
            {
                "record_type": "RISK_SNAPSHOT",
                "source_record_id": "risk-row-1",
                "observed_at": NOW,
                "effective_at": NOW,
                "scope": {"portfolio_id": "portfolio-1"},
                "fields": {"portfolio_id": "portfolio-1", "gross_exposure": 125000.0},
                "raw_payload": {"portfolio_id": "portfolio-1", "gross_exposure": 125000.0},
            }
        ],
        "source_metrics": [
            {
                "metric_key": "var_99_1d",
                "source_metric_id": "var-20261012-p1",
                "value": 4200.0,
                "unit": "USD",
                "currency": "USD",
                "period_start": START,
                "period_end": END,
                "producer": "risk-core",
                "producer_version": "4.2",
                "methodology_name": "Historical simulation",
                "methodology_version": "2",
                "metric_definition_id": "risk.var.99.1d",
                "period_semantics": "PERIOD_MAXIMUM",
                "quantity_dimension": "MONETARY",
                "input_basis": "SOURCE_RECORDS",
                "input_evidence_refs": ["risk-row-1"],
                "reported_at": NOW,
                "scope": {"portfolio_id": "portfolio-1"},
                "limitations": [],
            }
        ],
        "coverage": {
            "complete": True,
            "pagination_complete": True,
            "expected_record_count": 1,
            "returned_record_count": 1,
            "returned_period_start": START,
            "returned_period_end": END,
            "limitations": [],
            "reason_codes": [],
        },
        "next_cursor": None,
    }
    document.update(overrides)
    return document


def validate(document=None, *, record_types=("RISK_SNAPSHOT",), fields=("portfolio_id", "gross_exposure"), metrics=("var_99_1d",), required=("portfolio_id", "gross_exposure")):
    return validate_acquisition_document(
        document or response(),
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
        expected_request_id="request-1",
        requested_record_types=record_types,
        requested_fields=fields,
        requested_metric_keys=metrics,
        required_fields=required,
    )


def test_valid_response_preserves_raw_records_and_source_metric_separately():
    result = validate()
    assert len(result.records) == 1
    assert result.records[0]["source_record_id"] == "risk-row-1"
    assert result.records[0]["raw_payload"]["gross_exposure"] == 125000.0
    assert len(result.source_metrics) == 1
    assert result.source_metrics[0]["metric_key"] == "var_99_1d"
    assert result.source_metrics[0]["metric_definition_id"] == "risk.var.99.1d"
    assert result.source_metrics[0]["period_semantics"] == "PERIOD_MAXIMUM"
    assert result.source_metrics[0]["quantity_dimension"] == "MONETARY"
    assert result.source_metrics[0]["input_evidence_refs"] == ["risk-row-1"]


def test_wrong_source_identity_is_rejected():
    doc = response(system_id="different-system")
    with pytest.raises(InstitutionalApiContractError, match="system_id does not match"):
        validate(doc)


def test_unrequested_record_type_is_rejected():
    doc = response()
    doc["records"][0]["record_type"] = "ACCOUNT_STATEMENT"
    with pytest.raises(InstitutionalApiContractError, match="outside the selected route"):
        validate(doc)


def test_unrequested_metric_is_rejected():
    with pytest.raises(InstitutionalApiContractError, match="metric key outside the authorized request"):
        validate(metrics=(), document=response())


def test_missing_required_fields_downgrade_completeness_instead_of_disappearing():
    doc = response()
    doc["records"][0]["fields"] = {"portfolio_id": "portfolio-1"}
    doc["records"][0]["raw_payload"] = {"portfolio_id": "portfolio-1"}
    result = validate(doc)
    assert result.coverage["complete"] is False
    assert "SOURCE_RECORDS_MISSING_REQUIRED_FIELDS" in result.coverage["limitations"]
    assert result.records[0]["missing_required_fields"] == ("gross_exposure",)


def test_cursor_prevents_response_from_claiming_complete_pagination():
    doc = response(next_cursor="cursor-next")
    with pytest.raises(InstitutionalApiContractError, match="cannot claim pagination_complete=true"):
        validate(doc)




def test_paginated_response_requires_source_snapshot_identity():
    doc = response(
        next_cursor="cursor-page-2",
        coverage={
            "complete": False,
            "pagination_complete": False,
            "expected_record_count": 1,
            "returned_record_count": 1,
            "returned_period_start": START,
            "returned_period_end": END,
            "limitations": [],
            "reason_codes": [],
        },
    )
    with pytest.raises(InstitutionalApiContractError, match="must include coverage.source_snapshot_id"):
        validate(doc)


def test_paginated_response_preserves_source_snapshot_identity():
    coverage = dict(response()["coverage"])
    coverage.update({"complete": False, "pagination_complete": False, "source_snapshot_id": "risk-snapshot-01"})
    result = validate(response(next_cursor="cursor-page-2", coverage=coverage))
    assert result.source_snapshot_id == "risk-snapshot-01"
    assert result.coverage["source_snapshot_id"] == "risk-snapshot-01"
    assert "cursor-page-2" not in repr(result)


def test_empty_or_whitespace_cursor_is_rejected():
    for cursor in ("", "   "):
        with pytest.raises(InstitutionalApiContractError, match="next_cursor must be a non-empty string"):
            validate(response(next_cursor=cursor))

def test_credential_material_in_raw_payload_is_rejected():
    doc = response()
    doc["records"][0]["raw_payload"]["access_token"] = "do-not-ingest"
    with pytest.raises(InstitutionalApiContractError, match="credential-bearing"):
        validate(doc, fields=("portfolio_id", "gross_exposure", "access_token"))


def test_source_native_metric_input_refs_are_not_mislabeled_as_missing():
    from institutional_evidence_connectivity.contracts.common import MetricInputBasis
    from institutional_evidence_connectivity.contracts.metrics import SourceMetric

    metric = SourceMetric(
        metric_id="source-metric:one",
        metric_key="var_99_1d",
        value=4200.0,
        unit="USD",
        currency="USD",
        period_start=datetime.fromisoformat(START.replace("Z", "+00:00")),
        period_end=datetime.fromisoformat(END.replace("Z", "+00:00")),
        granularity="1d",
        producer="risk-core",
        producer_version="4.2",
        source_metric_id="var-20261012-p1",
        methodology_name="Historical simulation",
        methodology_version="2",
        methodology_reference=None,
        input_basis=MetricInputBasis.SOURCE_RECORDS,
        # Native IDs have not yet been translated to canonical Registry IDs.
        input_evidence_refs=(),
        reported_at=datetime.fromisoformat(NOW.replace("Z", "+00:00")),
        scope={"portfolio_id": "portfolio-1"},
        source_input_refs=("risk-row-1",),
    )
    assert "SOURCE_INPUT_EVIDENCE_REFERENCES_NOT_PROVIDED" not in metric.limitations
    assert metric.source_input_refs == ("risk-row-1",)



def test_unknown_raw_record_scope_key_is_rejected_by_versioned_scope_vocabulary():
    doc = response()
    doc["records"][0]["scope"]["account_owner_name"] = "unrecognized"
    with pytest.raises(InstitutionalApiContractError, match="versioned iec-scope-v1 vocabulary"):
        validate(doc)


def test_unknown_source_metric_scope_key_is_rejected_by_versioned_scope_vocabulary():
    doc = response()
    doc["source_metrics"][0]["scope"]["desk_label"] = "unrecognized"
    with pytest.raises(InstitutionalApiContractError, match="versioned iec-scope-v1 vocabulary"):
        validate(doc)


def test_typed_source_input_reference_is_parsed_with_source_type_schema_and_scope():
    from institutional_evidence_connectivity.contracts.metrics import SourceInputReference

    doc = response()
    doc["source_metrics"][0]["input_evidence_refs"] = []
    doc["source_metrics"][0]["source_input_refs"] = [{
        "source_system_id": "risk-core",
        "record_type": "risk_snapshot",
        "schema_version": "risk-v1",
        "source_record_id": "risk-row-1",
        "scope": {"portfolio_id": "portfolio-1"},
    }]

    result = validate(doc)
    reference = result.source_metrics[0]["source_input_refs"][0]
    assert isinstance(reference, SourceInputReference)
    assert reference.source_system_id == "risk-core"
    assert reference.record_type == "RISK_SNAPSHOT"
    assert reference.schema_version == "risk-v1"
    assert reference.source_record_id == "risk-row-1"
    assert reference.scope == {"portfolio_id": "portfolio-1"}


def test_typed_source_input_reference_rejects_unknown_scope_dimensions():
    doc = response()
    doc["source_metrics"][0]["input_evidence_refs"] = []
    doc["source_metrics"][0]["source_input_refs"] = [{
        "source_system_id": "risk-core",
        "record_type": "RISK_SNAPSHOT",
        "schema_version": "risk-v1",
        "source_record_id": "risk-row-1",
        "scope": {"unbounded_client_field": "x"},
    }]
    with pytest.raises(InstitutionalApiContractError, match="typed source-reference contract"):
        validate(doc)


def capability_document_v1(**overrides):
    document = {
        "contract": "TTL_INSTITUTIONAL_SOURCE_API",
        "version": "1.0",
        "system_id": "risk-core",
        "system_name": "Risk Core",
        "schema_version": "risk-v1",
        "evidence_families": ["RISK", "FINANCIAL"],
        "record_types": ["RISK_SNAPSHOT", "LEDGER_ENTRY"],
        "fields": ["gross_exposure", "amount", "currency"],
        "source_metrics": [{"metric_key": "var_99_1d", "unit": "USD"}],
        "history": {"coverage_state": "BOUNDED"},
    }
    document.update(overrides)
    return document


def capability_document_v1_1(**overrides):
    document = {
        "contract": "TTL_INSTITUTIONAL_SOURCE_API",
        "version": "1.1",
        "system_id": "risk-core",
        "system_name": "Risk Core",
        "schema_version": "risk-v1",
        "evidence_families": ["RISK", "FINANCIAL"],
        # v1.1 forbids aggregate lists: every declaration is family-scoped.
        "record_types": [],
        "fields": [],
        "source_metrics": [],
        "history": {},
        "family_capabilities": [
            {
                "evidence_family": "RISK",
                "record_types": ["RISK_SNAPSHOT"],
                "fields": ["gross_exposure", "portfolio_id"],
                "granularities": ["daily", "intraday"],
                "source_metrics": [{"metric_key": "var_99_1d", "unit": "USD"}],
                "history": {"coverage_state": "BOUNDED"},
            },
            {
                "evidence_family": "FINANCIAL",
                "record_types": ["LEDGER_ENTRY"],
                "fields": ["amount", "currency"],
                "granularities": ["transaction"],
                "source_metrics": [],
                "history": {"coverage_state": "CURRENT_ONLY"},
            },
        ],
    }
    document.update(overrides)
    return document



def test_capability_scope_catalog_round_trips_exact_source_identifiers():
    catalog = {
        "account_ids": ["MCC-ACCOUNT-EXACT-01"],
        "strategy_ids": ["MCC-STRAT-GLOBAL-MACRO", "MCC-STRAT-CREDIT-RELATIVE-VALUE"],
    }
    result = validate_capability_document(
        capability_document_v1_1(scope_catalog=catalog),
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
    )
    assert result.scope_catalog == {
        "account_ids": ("MCC-ACCOUNT-EXACT-01",),
        "strategy_ids": ("MCC-STRAT-GLOBAL-MACRO", "MCC-STRAT-CREDIT-RELATIVE-VALUE"),
    }
    assert result.to_dict()["scope_catalog"] == catalog


def test_capability_scope_catalog_rejects_unknown_dimension():
    document = capability_document_v1_1(scope_catalog={"account_owner_ids": ["owner-1"]})
    with pytest.raises(InstitutionalApiContractError, match="outside the versioned IEC scope vocabulary"):
        validate_capability_document(document, expected_system_id="risk-core")


def test_capability_scope_catalog_rejects_wildcards_duplicates_and_empty_lists():
    invalid_catalogs = (
        {"account_ids": ["*"]},
        {"account_ids": ["account-1", "account-1"]},
        {"account_ids": []},
    )
    for catalog in invalid_catalogs:
        with pytest.raises(InstitutionalApiContractError, match="scope_catalog"):
            validate_capability_document(
                capability_document_v1_1(scope_catalog=catalog), expected_system_id="risk-core"
            )


def test_v11_metric_capabilities_preserve_explicit_input_record_dependencies():
    document = capability_document_v1_1()
    document["family_capabilities"][0]["source_metrics"] = [{
        "metric_key": "LiquidityBufferV2",
        "unit": "ratio",
        "input_basis": "SOURCE_RECORDS",
        "input_record_type": "trade",
    }]
    result = validate_capability_document(
        document, expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.family_capabilities[0].source_metrics[0]["input_record_type"] == "TRADE"


def test_v11_metric_input_record_dependency_array_is_normalized_and_bounded():
    document = capability_document_v1_1()
    document["family_capabilities"][0]["source_metrics"] = [{
        "metric_key": "cross_source_ratio",
        "unit": "ratio",
        "input_record_types": ["trade", "position"],
    }]
    result = validate_capability_document(
        document, expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.family_capabilities[0].source_metrics[0]["input_record_types"] == ["TRADE", "POSITION"]


def test_v11_metric_input_record_dependency_declarations_fail_closed_when_ambiguous():
    document = capability_document_v1_1()
    document["family_capabilities"][0]["source_metrics"] = [{
        "metric_key": "invalid_ratio",
        "unit": "ratio",
        "input_record_type": "TRADE",
        "input_record_types": ["POSITION"],
    }]
    with pytest.raises(InstitutionalApiContractError, match="not both"):
        validate_capability_document(document, expected_system_id="risk-core", expected_schema_version="risk-v1")

def test_v11_capability_preserves_record_required_fields_and_metric_input_type():
    document = capability_document_v1_1()
    document["family_capabilities"][0]["record_requirements"] = [{
        "record_type": "RISK_SNAPSHOT",
        "required_fields": ["gross_exposure", "portfolio_id"],
    }]
    document["family_capabilities"][0]["source_metrics"] = [{
        "metric_key": "var_99_1d",
        "unit": "USD",
        "input_basis": "SOURCE_RECORDS",
        "input_record_type": "RISK_SNAPSHOT",
    }]
    result = validate_capability_document(
        document, expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    family = result.family_capabilities[0]
    assert family.record_requirements == ({
        "record_type": "RISK_SNAPSHOT",
        "required_fields": ["gross_exposure", "portfolio_id"],
    },)
    assert family.source_metrics[0]["input_record_type"] == "RISK_SNAPSHOT"
    assert family.to_dict()["record_requirements"] == [{
        "record_type": "RISK_SNAPSHOT",
        "required_fields": ["gross_exposure", "portfolio_id"],
    }]


def test_v11_rejects_required_field_not_declared_by_the_family():
    document = capability_document_v1_1()
    document["family_capabilities"][0]["record_requirements"] = [{
        "record_type": "RISK_SNAPSHOT",
        "required_fields": ["field_not_declared"],
    }]
    with pytest.raises(InstitutionalApiContractError, match="fields absent from the family declaration"):
        validate_capability_document(
            document, expected_system_id="risk-core", expected_schema_version="risk-v1"
        )


def test_bounded_source_error_parser_preserves_only_safe_machine_codes():
    assert _safe_source_error_code_from_bytes(
        b'{"code":"SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE","detail":"safe detail"}'
    ) == "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE"
    assert _safe_source_error_code_from_bytes(
        b'{"detail":{"code":"PAGE_RECEIPT_INVALID"}}'
    ) == "PAGE_RECEIPT_INVALID"
    assert _safe_source_error_code_from_bytes(
        b'{"code":"human readable error: dont show"}'
    ) is None
    assert _safe_source_error_code_from_bytes(b'not-json') is None


def test_first_capability_discovery_accepts_a_distinct_remote_api_system_id_when_unpinned():
    document = capability_document_v1()
    document["system_id"] = "meridian-crown-trading-api"

    result = validate_capability_document(
        document,
        expected_system_id=None,
        expected_schema_version=None,
    )

    assert result.system_id == "meridian-crown-trading-api"


def test_capability_discovery_rejects_remote_identity_change_after_it_is_pinned():
    document = capability_document_v1()
    document["system_id"] = "different-api-system"

    with pytest.raises(
        InstitutionalApiContractError,
        match="API identity pinned at first successful discovery",
    ):
        validate_capability_document(
            document,
            expected_system_id="meridian-crown-trading-api",
            expected_schema_version=None,
        )


def test_v10_aggregate_capability_document_is_preserved_without_family_mapping():
    result = validate_capability_document(
        capability_document_v1(), expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.version == "1.0"
    assert result.record_types == ("RISK_SNAPSHOT", "LEDGER_ENTRY")
    assert result.fields == ("gross_exposure", "amount", "currency")
    assert result.family_capabilities == ()
    assert "family_capabilities" not in result.to_dict()



def test_source_environment_is_optional_and_not_inferred_from_url_or_schema():
    result = validate_capability_document(
        capability_document_v1(), expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.source_environment is None
    assert result.source_environment_label is None
    assert "source_environment" not in result.to_dict()


def test_source_declared_live_environment_is_canonicalized_but_retained_as_declaration():
    document = capability_document_v1()
    document["source_environment"] = "LIVE"
    result = validate_capability_document(
        document, expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.source_environment == "PRODUCTION"
    assert result.source_environment_label == "LIVE"
    declared = result.to_dict()
    assert declared["source_environment"] == "PRODUCTION"
    assert declared["source_environment_label"] == "LIVE"


def test_persisted_normalized_snapshot_revalidates_environment_label_and_scope_catalog():
    document = capability_document_v1_1(
        source_environment="LIVE",
        scope_catalog={"account_ids": ["SYN-ACCT-079169A1"]},
    )
    first = validate_capability_document(
        document, expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    persisted_snapshot = first.to_dict()

    assert persisted_snapshot["source_environment"] == "PRODUCTION"
    assert persisted_snapshot["source_environment_label"] == "LIVE"
    assert persisted_snapshot["scope_catalog"]["account_ids"] == ["SYN-ACCT-079169A1"]

    # This is the same contract revalidation used by persisted capability inspection.
    inspection = inspect_capability_snapshot(
        persisted_snapshot,
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
    )
    assert inspection["inspection_status"] == "VALIDATED_SOURCE_DECLARATIONS"
    assert inspection["snapshot"]["source_environment"] == "PRODUCTION"
    assert inspection["snapshot"]["source_environment_label"] == "LIVE"
    assert inspection["snapshot"]["scope_catalog"]["account_ids"] == ["SYN-ACCT-079169A1"]


def test_source_environment_label_is_not_accepted_without_environment():
    document = capability_document_v1()
    document["source_environment_label"] = "LIVE"
    with pytest.raises(InstitutionalApiContractError, match="only valid when source_environment is declared"):
        validate_capability_document(document, expected_system_id="risk-core")


def test_source_environment_declaration_rejects_non_string_values():
    document = capability_document_v1()
    document["source_environment"] = {"value": "TEST"}
    with pytest.raises(InstitutionalApiContractError, match="source_environment must be a non-empty source-declared string"):
        validate_capability_document(document, expected_system_id="risk-core", expected_schema_version="risk-v1")

def test_v10_cannot_smuggle_family_capabilities_without_version_bump():
    document = capability_document_v1(family_capabilities=[])
    with pytest.raises(InstitutionalApiContractError, match="requires capability contract version 1.1"):
        validate_capability_document(document, expected_system_id="risk-core")


def test_v11_keeps_record_types_fields_and_metrics_bound_to_their_family():
    result = validate_capability_document(
        capability_document_v1_1(), expected_system_id="risk-core", expected_schema_version="risk-v1"
    )
    assert result.version == "1.1"
    assert result.record_types == ()
    assert result.fields == ()
    assert result.source_metrics == ()
    assert [item.evidence_family for item in result.family_capabilities] == ["RISK", "FINANCIAL"]
    risk, financial = result.family_capabilities
    assert risk.record_types == ("RISK_SNAPSHOT",)
    assert risk.fields == ("gross_exposure", "portfolio_id")
    assert risk.granularities == ("daily", "intraday")
    assert [item["metric_key"] for item in risk.source_metrics] == ["var_99_1d"]
    assert financial.record_types == ("LEDGER_ENTRY",)
    assert financial.fields == ("amount", "currency")
    assert financial.granularities == ("transaction",)
    assert financial.source_metrics == ()


def test_v11_requires_every_declared_family_to_have_exactly_one_mapping():
    incomplete = capability_document_v1_1(
        family_capabilities=[{
            "evidence_family": "RISK",
            "record_types": ["RISK_SNAPSHOT"],
            "fields": ["gross_exposure"],
            "source_metrics": [],
            "history": {},
        }]
    )
    with pytest.raises(InstitutionalApiContractError, match="missing: FINANCIAL"):
        validate_capability_document(incomplete, expected_system_id="risk-core")


def test_v11_rejects_duplicate_family_mappings():
    duplicate = capability_document_v1_1()
    duplicate["family_capabilities"].append(dict(duplicate["family_capabilities"][0]))
    with pytest.raises(InstitutionalApiContractError, match="exactly one family_capabilities entry"):
        validate_capability_document(duplicate, expected_system_id="risk-core")


def test_v11_rejects_aggregate_capability_lists_that_reintroduce_cross_product():
    ambiguous = capability_document_v1_1(record_types=["RISK_SNAPSHOT"])
    with pytest.raises(InstitutionalApiContractError, match="must use family_capabilities"):
        validate_capability_document(ambiguous, expected_system_id="risk-core")



def test_fixture_loopback_requires_explicit_local_test_policy():
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    test_environment = {
        "ENVIRONMENT": "test",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV": "true",
    }
    assert normalize_base_url("http://127.0.0.1:8877", environ=test_environment) == "http://127.0.0.1:8877"
    assert normalize_base_url("http://127.0.0.1:8877/", environ=test_environment) == "http://127.0.0.1:8877"

    with pytest.raises(InstitutionalApiContractError, match="must use HTTPS"):
        normalize_base_url(
            "http://127.0.0.1:8877",
            environ={"ENVIRONMENT": "production", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true"},
        )

    with pytest.raises(InstitutionalApiContractError, match="must use HTTPS"):
        normalize_base_url(
            "http://127.0.0.1:8877",
            environ={"ENVIRONMENT": "test"},
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000",
        "http://127.0.0.1:8877/private-path",
        "http://localhost:8877",
        "http://127.0.0.2:8877",
        "http://127.0.0.1:8877?x=1",
    ],
)
def test_fixture_policy_does_not_generalize_to_other_loopback_urls(url):
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    with pytest.raises(InstitutionalApiContractError):
        normalize_base_url(
            url,
            environ={"ENVIRONMENT": "test", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true"},
        )


def test_exact_fixture_url_bypasses_public_host_allowlist_only_in_test_mode():
    from institutional_evidence_connectivity.integrations.institutional_api import ensure_host_allowed

    ensure_host_allowed(
        "http://127.0.0.1:8877",
        environ={"ENVIRONMENT": "test", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true", "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV": "true"},
    )
    with pytest.raises(InstitutionalApiContractError):
        ensure_host_allowed(
            "http://127.0.0.1:8877",
            environ={"ENVIRONMENT": "production", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true"},
        )

HTTP_TEST_ENV = {
    "ENVIRONMENT": "test",
    "TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP": "true",
    "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS": "127.0.0.1:8878,api.example.test:80,api.example.test:8080",
    "TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS": "true",
    "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV": "true",
}


def test_generic_http_endpoint_policy_is_scheme_neutral_and_exactly_allowlisted():
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    assert normalize_base_url("http://127.0.0.1:8878", environ=HTTP_TEST_ENV) == "http://127.0.0.1:8878"
    assert normalize_base_url("http://api.example.test", environ=HTTP_TEST_ENV) == "http://api.example.test:80"
    assert normalize_base_url("http://api.example.test:8080/v1/", environ=HTTP_TEST_ENV) == "http://api.example.test:8080/v1"


def test_generic_http_endpoint_policy_fails_closed_without_flag_or_exact_host_port():
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
        normalize_base_url(
            "http://api.example.test",
            environ={"ENVIRONMENT": "test", "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS": "api.example.test:80"},
        )
    with pytest.raises(InstitutionalApiContractError, match="not on the exact deployment allowlist"):
        normalize_base_url(
            "http://api.example.test:8081",
            environ=HTTP_TEST_ENV,
        )


def test_generic_loopback_http_requires_local_test_policy_and_allowlist():
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    without_explicit_test_policy = dict(HTTP_TEST_ENV)
    without_explicit_test_policy.pop("TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS")
    with pytest.raises(InstitutionalApiContractError, match="Loopback HTTP APIs"):
        normalize_base_url("http://127.0.0.1:8878", environ=without_explicit_test_policy)

    wrong_port = dict(HTTP_TEST_ENV)
    wrong_port["TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS"] = "127.0.0.1:8877"
    with pytest.raises(InstitutionalApiContractError, match="not on the exact deployment allowlist"):
        normalize_base_url("http://127.0.0.1:8878", environ=wrong_port)


def test_http_endpoint_rejects_credentialed_transport_before_token_resolution():
    from institutional_evidence_connectivity.integrations.institutional_api import ensure_http_authentication_safe

    with pytest.raises(InstitutionalApiContractError, match="must use auth mode NONE"):
        ensure_http_authentication_safe(
            "http://api.example.test:80",
            auth_mode="BEARER_ENV_REF",
            credential_reference="env://TTL_SOURCE_TOKEN",
        )
    with pytest.raises(InstitutionalApiContractError, match="must use auth mode NONE"):
        ensure_http_authentication_safe(
            "http://api.example.test:80",
            auth_mode="NONE",
            credential_reference="env://TTL_SOURCE_TOKEN",
        )


def test_https_default_remains_unchanged_when_http_transport_flag_is_off():
    from institutional_evidence_connectivity.integrations.institutional_api import normalize_base_url

    assert normalize_base_url("https://api.example.test", environ={}) == "https://api.example.test"
    with pytest.raises(InstitutionalApiContractError, match="must use HTTP or HTTPS"):
        normalize_base_url("ftp://api.example.test", environ=HTTP_TEST_ENV)

def test_generic_public_http_host_allowlist_is_checked_against_resolved_addresses(monkeypatch):
    import socket
    from institutional_evidence_connectivity.integrations.institutional_api import ensure_host_allowed

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    ensure_host_allowed("http://api.example.test:80", environ=HTTP_TEST_ENV)

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))],
    )
    with pytest.raises(InstitutionalApiContractError, match="private or reserved address"):
        ensure_host_allowed("http://api.example.test:80", environ=HTTP_TEST_ENV)


def test_https_tenant_endpoint_does_not_require_deployment_hostname_allowlist(monkeypatch):
    import socket
    from institutional_evidence_connectivity.integrations.institutional_api import ensure_host_allowed

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    # Workspace-scoped connection registration is the tenant endpoint record.
    # HTTPS still requires public DNS resolution and default certificate checks.
    ensure_host_allowed("https://institution-api.example.test", environ={"ENVIRONMENT": "production"})

    with pytest.raises(InstitutionalApiContractError, match="optional deployment host restriction"):
        ensure_host_allowed(
            "https://institution-api.example.test",
            environ={
                "ENVIRONMENT": "production",
                "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS": "different.example.test",
            },
        )


def test_https_tenant_endpoint_rejects_private_or_mixed_dns_answers(monkeypatch):
    import socket
    from institutional_evidence_connectivity.integrations.institutional_api import ensure_host_allowed

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port)),
        ],
    )
    with pytest.raises(InstitutionalApiContractError, match="private or reserved address"):
        ensure_host_allowed("https://institution-api.example.test", environ={"ENVIRONMENT": "production"})


def test_guarded_transport_pins_the_validated_dns_address_and_blocks_rebinding(monkeypatch):
    import socket
    import httpcore
    from institutional_evidence_connectivity.integrations.institutional_api import _PinnedPublicAddressBackend

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(
        httpcore.SyncBackend,
        "connect_tcp",
        lambda self, host, port, timeout=None, local_address=None, socket_options=None: (host, port),
    )
    backend = _PinnedPublicAddressBackend()
    assert backend.connect_tcp("institution-api.example.test", 443) == ("93.184.216.34", 443)

    # Simulate DNS rebinding after the preflight check. The connect-time resolver
    # must reject the private answer before opening a socket.
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda hostname, port, type: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))],
    )
    with pytest.raises(httpcore.ConnectError, match="prohibited private or reserved address"):
        backend.connect_tcp("institution-api.example.test", 443)


def test_local_ui_http_scope_only_bypasses_global_http_flags_for_exact_fixture_ports():
    from institutional_evidence_connectivity.integrations.institutional_api import (
        local_ui_http_api_request_scope,
        normalize_base_url,
    )

    local_environment = {"ENVIRONMENT": "development"}
    with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
        normalize_base_url("http://127.0.0.1:8878", environ=local_environment)
    with local_ui_http_api_request_scope(enabled=True):
        assert normalize_base_url("http://127.0.0.1:8878", environ=local_environment) == "http://127.0.0.1:8878"
        with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
            normalize_base_url("http://127.0.0.1:8879", environ=local_environment)
        with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
            normalize_base_url("http://localhost:8878", environ=local_environment)
    with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
        normalize_base_url("http://127.0.0.1:8878", environ=local_environment)


def test_local_ui_http_fixture_scope_does_not_apply_in_production():
    from institutional_evidence_connectivity.integrations.institutional_api import (
        local_ui_http_api_request_scope,
        normalize_base_url,
    )

    with local_ui_http_api_request_scope(enabled=True):
        with pytest.raises(InstitutionalApiContractError, match="HTTP API transport is disabled"):
            normalize_base_url("http://127.0.0.1:8878", environ={"ENVIRONMENT": "production"})

