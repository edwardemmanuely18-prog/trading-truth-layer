from __future__ import annotations

from app.services.analytics_v2.domains import (
    _identity_auth_account_concordance,
    _identity_consistency_output,
)


def test_identity_consistency_exposes_chart_ready_conflict_counts_without_inference() -> None:
    output = _identity_consistency_output(
        [
            {
                "account_id_values": ["acct-001"],
                "account_name_values": ["Main account"],
                "provider_values": ["Provider A", "Provider B"],
                "platform_values": ["MT5"],
                "environment_values": [],
                "account_scope_values": ["LIVE"],
                "source_evidence": ["ACCOUNT"],
            }
        ]
    )

    assert output.key == "identity_consistency"
    assert output.state.value == "COMPUTED"
    assert output.value["accounts_checked"] == 1
    observations = {item["attribute"]: item["value"] for item in output.value["observations"]}
    assert observations == {
        "provider": 1,
        "platform": 0,
        "environment": 0,
        "account_scope": 0,
        "account_name": 0,
    }
    assert output.metadata["visualization"]["kind"] == "CATEGORY_VALUE"
    assert output.metadata["visualization"]["value_field"] == "value"


def test_authentication_concordance_exposes_only_explicit_relationship_counts() -> None:
    output = _identity_auth_account_concordance(
        accounts=[{"account_id": "acct-001"}],
        authentication=[
            {"authentication_id": "auth-1", "account_id": "acct-001"},
            {"authentication_id": "auth-2", "account_id": "missing-account"},
            {"authentication_id": "auth-3", "account_id": "acct-001", "broker_account_id": "other-account"},
        ],
    )

    assert output.key == "authentication_account_concordance"
    assert output.state.value == "COMPUTED"
    assert output.value["relationship_count"] == 3
    observations = {item["state"]: item["value"] for item in output.value["observations"]}
    assert observations == {"CONCORDANT": 1, "DISCORDANT": 1, "UNRESOLVED": 1}
    assert output.metadata["visualization"]["kind"] == "CATEGORY_VALUE"
    assert output.metadata["visualization"]["source_system"] == "DAS"


def test_authentication_concordance_remains_unavailable_without_explicit_references() -> None:
    output = _identity_auth_account_concordance(
        accounts=[{"account_id": "acct-001"}],
        authentication=[{"authentication_id": "auth-1", "provider": "Provider A"}],
    )

    assert output.state.value == "UNAVAILABLE"
    assert "No explicit authentication-to-account relationship" in str(output.metadata.get("reason", "")) or output.value is None
