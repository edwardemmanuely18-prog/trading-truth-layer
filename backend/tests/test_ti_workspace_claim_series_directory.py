from __future__ import annotations

from app.services.trust_intelligence_v2.pillar_intelligence import (
    build_workspace_claim_series_directory,
    build_workspace_pillar_claim_history,
)


def _claim(
    claim_id: int,
    version_number: int,
    root_claim_id: int,
    *,
    parent_claim_id: int | None = None,
    relationship: str | None = None,
) -> dict:
    return {
        "specification": {
            "identity": {
                "claim_id": claim_id,
                "claim_number": claim_id,
                "version_number": version_number,
                "root_claim_id": root_claim_id,
                "parent_claim_id": parent_claim_id,
                "version_relationship": relationship,
            },
            "claim_type": "RISK",
            "name": f"Risk claim {claim_id}",
            "purpose": "Canonical risk posture",
            "institutional_question": "What is the risk posture?",
        },
        "lifecycle": {
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "mutable": False,
            "terminal": True,
        },
        "lineage": {
            "claim_hash": f"{claim_id:064x}",
            "root_claim_id": root_claim_id,
            "parent_claim_id": parent_claim_id,
            "version_number": version_number,
        },
        "created_at": f"2026-01-{min(version_number, 28):02d}T00:00:00Z",
    }


def test_lightweight_directory_matches_existing_builder_lineage_and_counts():
    claims = (
        _claim(101, 1, 101, relationship="ROOT"),
        _claim(102, 2, 101, parent_claim_id=101, relationship="REVISION"),
        _claim(201, 1, 201),
        _claim(301, 1, 301, relationship="ROOT"),
        # An invalid parent link must prevent the directory from claiming
        # that the two records form a validated succession lineage.
        _claim(302, 2, 301, parent_claim_id=999, relationship="REVISION"),
    )

    directory = build_workspace_claim_series_directory(claims=claims)
    _profiles, established_monitoring = build_workspace_pillar_claim_history(
        claims=claims,
        projections={},
    )

    assert directory["monitoring"]["total_workspace_claims"] == 5
    assert directory["monitoring"]["lower_pillar_claim_versions"] == 5
    assert directory["monitoring"]["claim_series_count"] == established_monitoring["claim_series_count"]
    assert directory["monitoring"]["linked_succession_series_count"] == established_monitoring["linked_succession_series_count"]
    assert directory["monitoring"]["independent_series_count"] == established_monitoring["independent_series_count"]

    series = directory["series_rows"]
    assert set(series) == {
        ("RISK", 101),
        ("RISK", 201),
        ("RISK", 301),
        ("RISK", 302),
    }
    assert [row["claim_id"] for row in series[("RISK", 101)]] == [101, 102]
    assert all(row["canonical_lineage_established"] is True for row in series[("RISK", 101)])
    assert series[("RISK", 301)][0]["canonical_lineage_established"] is False
    assert series[("RISK", 302)][0]["canonical_lineage_established"] is False

    risk_counts = directory["monitoring"]["per_pillar"]["RISK"]
    established_risk = _profiles["RISK"]
    assert risk_counts["claim_series_count"] == established_risk["claim_series_count"]
    assert risk_counts["linked_succession_series_count"] == established_risk["linked_succession_series_count"]
    assert risk_counts["independent_series_count"] == established_risk["independent_series_count"]
    assert risk_counts["historical_version_count"] == established_risk["historical_version_count"]
