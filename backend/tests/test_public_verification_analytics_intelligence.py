from types import SimpleNamespace

from app.services.claim_operations_v2.public_verification import PublicClaimVerificationService


def _snapshot(analytics_intelligence):
    return SimpleNamespace(
        claim_intelligence={
            "status": "MATERIALIZED",
            "claim_type": "INFRASTRUCTURE",
            "analytics_intelligence": analytics_intelligence,
        }
    )


def test_public_claim_intelligence_discloses_only_eligible_source_metrics():
    raw = {
        "schema_version": "CIL_ANALYTICS_INTELLIGENCE_V1",
        "counts": {
            "engine_interpretations": 3,
            "engine_computed_interpretations": 2,
            "declared_domain_outputs": 19,
            "computed_domain_outputs": 1,
            "source_metric_records": 4,
            "source_metric_eligible_supporting": 2,
            "source_metric_unmapped_candidates": 1,
            "source_metric_mapped_but_excluded": 1,
            "source_metric_disclosed_eligible_values": 1,
        },
        "source_submitted_observations": [
            {
                "metric": "firm_uptime_ratio",
                "title": "Firm uptime ratio",
                "state": "SOURCE_REPORTED",
                "value": 99.8,
                "unit": "%",
                "owner_system": "IEC",
                "provenance_type": "SOURCE_SUBMITTED",
                "source": "internal-provider-connection-id",
                "measurement_period": {
                    "start": "2026-10-01",
                    "end": "2026-10-31",
                    "semantics": "INTERVAL",
                },
                "methodology": "Availability monitor aggregate",
                "methodology_version": "2",
                "independently_verified": None,
                "verification_state": "NOT_ESTABLISHED",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
                "mapping_status": "APPROVED",
                # Must never be exposed on the public projection.
                "source_evidence_refs": ["CE-SECRET-1"],
                "source_system_id": "internal-provider-connection-id",
                "source_adapter_family": "PRIVATE_ADAPTER",
                "source_schema_version": "private-v7",
                "metric_definition_id": "private-definition-id",
                "scope": {"account_id": "private-account"},
                "mapping_reason": "internal resolver trace",
            },
            {
                "metric": "excluded_metric",
                "title": "Excluded metric",
                "state": "SOURCE_REPORTED",
                "value": 123,
                "provenance_type": "SOURCE_SUBMITTED",
                "claim_disposition": "MAPPED_BUT_EXCLUDED",
            },
            {
                "metric": "unmapped_metric",
                "title": "Unmapped metric",
                "state": "SOURCE_REPORTED",
                "value": 456,
                "provenance_type": "SOURCE_SUBMITTED",
                "claim_disposition": "UNMAPPED_CANDIDATE",
            },
            {
                "metric": "engine_metric",
                "title": "Engine metric",
                "state": "COMPUTED",
                "value": 10,
                "provenance_type": "ENGINE_OUTPUT",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
            },
        ],
    }

    result = PublicClaimVerificationService._public_claim_intelligence(
        _snapshot(raw)
    )

    analytics = result["analytics_intelligence"]
    assert analytics["status"] == "MATERIALIZED"
    assert analytics["counts"]["source_metric_records"] == 4
    assert analytics["counts"]["computed_domain_outputs"] == 1
    assert len(analytics["source_submitted_observations"]) == 1

    row = analytics["source_submitted_observations"][0]
    assert row["metric"] == "firm_uptime_ratio"
    assert row["value"] == 99.8
    assert row["unit"] == "%"
    assert row["provenance_type"] == "SOURCE_SUBMITTED"
    assert row["verification_state"] == "NOT_ESTABLISHED"
    assert row["source"] == "External source via IEC"
    assert row["measurement_period"]["semantics"] == "INTERVAL"

    for private_key in (
        "source_evidence_refs",
        "source_system_id",
        "source_adapter_family",
        "source_schema_version",
        "metric_definition_id",
        "scope",
        "mapping_reason",
    ):
        assert private_key not in row


def test_public_claim_intelligence_preserves_zero_and_false_and_empty_state():
    raw = {
        "counts": {"source_metric_records": 1},
        "source_submitted_observations": [
            {
                "metric": "reported_zero_count",
                "title": "Reported zero count",
                "state": "SOURCE_REPORTED",
                "value": 0,
                "unit": "COUNT",
                "provenance_type": "SOURCE_SUBMITTED",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
                "independently_verified": False,
                "verification_state": "NOT_INDEPENDENTLY_VERIFIED",
            }
        ],
    }

    result = PublicClaimVerificationService._public_claim_intelligence(
        _snapshot(raw)
    )

    row = result["analytics_intelligence"]["source_submitted_observations"][0]
    assert row["value"] == 0
    assert row["independently_verified"] is False
    assert row["verification_state"] == "NOT_INDEPENDENTLY_VERIFIED"


def test_missing_analytics_projection_returns_explicit_empty_public_shape():
    result = PublicClaimVerificationService._public_claim_intelligence(
        SimpleNamespace(claim_intelligence={"status": "MATERIALIZED"})
    )

    analytics = result["analytics_intelligence"]
    assert analytics["status"] == "NOT_MATERIALIZED"
    assert analytics["source_submitted_observations"] == []
    assert analytics["counts"]["source_metric_records"] == 0


def test_public_source_series_key_groups_only_semantically_equivalent_observations():
    base = {
        "metric": "patch_compliance_pct",
        "title": "Patch Compliance Pct",
        "state": "SOURCE_REPORTED",
        "value": 96.8,
        "unit": "RATE",
        "provenance_type": "SOURCE_SUBMITTED",
        "claim_disposition": "ELIGIBLE_SUPPORTING",
        "source": "Meridian Infrastructure API",
        "source_system_id": "meridian-infrastructure",
        "metric_definition_id": "private-metric-definition-1",
        "quantity_dimension": "PERCENTAGE",
        "period_semantics": "POINT_IN_TIME",
        "methodology_name": "synthetic reference calculation",
        "methodology_version": "1.0",
        "source_adapter_family": "PRIVATE_ADAPTER",
        "source_schema_version": "v7",
        "source_environment": "TEST",
        "scope": {"period": "daily", "jurisdiction": "TZ"},
        "limitations": ["SYNTHETIC REFERENCE DATA"],
    }
    second = dict(base, value=95.2, measurement_period={"start": "2026-10-02", "end": "2026-10-02"})
    different_method = dict(base, methodology_version="2.0")
    different_dimension = dict(base, quantity_dimension="FRACTION")

    raw = {"source_submitted_observations": [base, second, different_method, different_dimension]}
    result = PublicClaimVerificationService._public_claim_intelligence(_snapshot(raw))
    rows = result["analytics_intelligence"]["source_submitted_observations"]

    assert len(rows) == 4
    assert rows[0]["series_key"] == rows[1]["series_key"]
    assert rows[0]["series_key"] != rows[2]["series_key"]
    assert rows[0]["series_key"] != rows[3]["series_key"]
    assert rows[0]["environment_classification"] == "TEST"
    assert rows[0]["synthetic_reference_data"] is True
    for private_key in ("source_system_id", "metric_definition_id", "quantity_dimension", "scope", "source_adapter_family", "source_schema_version"):
        assert private_key not in rows[0]


def test_public_source_environment_and_synthetic_disclosures_are_bounded():
    raw = {
        "source_submitted_observations": [
            {
                "metric": "uptime_ratio",
                "state": "SOURCE_REPORTED",
                "value": 0.99,
                "unit": "RATIO",
                "provenance_type": "SOURCE_SUBMITTED",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
                "source_environment": "production",
                "limitations": ["Source reported; not independently verified"],
            },
            {
                "metric": "incident_count",
                "state": "SOURCE_REPORTED",
                "value": 2,
                "unit": "COUNT",
                "provenance_type": "SOURCE_SUBMITTED",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
                "source_environment": "staging",
                "limitations": ["SYNTHETIC REFERENCE DATA"],
            },
        ]
    }
    result = PublicClaimVerificationService._public_claim_intelligence(_snapshot(raw))
    rows = result["analytics_intelligence"]["source_submitted_observations"]
    assert [row["environment_classification"] for row in rows] == ["PRODUCTION", "STAGING"]
    assert [row["synthetic_reference_data"] for row in rows] == [False, True]
