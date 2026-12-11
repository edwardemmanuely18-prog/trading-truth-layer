from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.services.claim_operations_v2.claim_service import (
    _TI_DEPENDENCY_ANALYTICS_FIELDS,
    _TI_DEPENDENCY_VERIFICATION_FIELDS,
    _persistence_payload_diagnostics_enabled,
    _ti_dependency_projection_from_row,
    _ti_dependency_projection_jsonb_columns,
)


def test_ti_dependency_query_selects_only_consumed_jsonb_paths() -> None:
    columns = _ti_dependency_projection_jsonb_columns()
    statement = select(*columns)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    selected_column_names = set(statement.selected_columns.keys())

    assert len(columns) == (
        len(_TI_DEPENDENCY_ANALYTICS_FIELDS)
        + len(_TI_DEPENDENCY_VERIFICATION_FIELDS)
        + 2
    )
    assert "ti_analytics_domain_outputs" in sql
    assert "ti_analytics_domain_output_states" in sql
    assert "ti_verification_verification_state" in sql
    assert "ti_claim_intelligence" in sql
    assert "ti_projection_version" in sql
    # The full projection column must not be selected as a single result field.
    assert "trust_projection_json" in sql
    # Inner availability UNION aliases are not outer result fields.
    assert "trust_projection_json" not in selected_column_names
    assert "bundle_json" not in selected_column_names


def test_selective_projection_row_preserves_dependency_contract() -> None:
    analytics_values = [
        True,
        {"Net Profit": 125.5},
        {"Net Profit": "AVAILABLE"},
        {"Net Profit": {"source": "TPS"}},
        0.75,
        "analytics-v2",
        "registry-snapshot-1",
    ]
    verification_values = [
        True,
        "certificate-1",
        "VERIFIED",
        "HIGH",
        "2026-11-19T10:00:00Z",
        "2026-11-19T10:01:00Z",
    ]
    claim_intelligence = {
        "context": {"scope": {"period": "2026-10"}},
        "temporal_posture": {"revalidation_required": False},
        "evidence_posture": {"required_coverage": 1.0},
    }
    row = (
        61,
        1,
        "snapshot-61-1",
        "2026-11-19T10:01:00Z",
        *analytics_values,
        *verification_values,
        claim_intelligence,
        12,
    )

    key, result, claim_intelligence_missing = _ti_dependency_projection_from_row(row)

    assert key == (61, 1)
    assert claim_intelligence_missing is False
    assert result["analytics_available"] is True
    assert result["analytics"]["domain_outputs"] == {"Net Profit": 125.5}
    assert result["analytics"]["domain_output_states"] == {"Net Profit": "AVAILABLE"}
    assert result["verification"]["certificate_id"] == "certificate-1"
    assert result["verification"]["verification_state"] == "VERIFIED"
    assert result["claim_intelligence"] == claim_intelligence
    assert result["composite_snapshot_id"] == "snapshot-61-1"
    assert result["projection_version"] == 12


def test_selective_projection_keeps_false_and_empty_values() -> None:
    analytics_values = [False, {}, {}, {}, 0.0, None, None]
    verification_values = [False, None, "NOT_ESTABLISHED", None, None, None]
    row = (
        62,
        1,
        "snapshot-62-1",
        None,
        *analytics_values,
        *verification_values,
        {},
        12,
    )

    _, result, claim_intelligence_missing = _ti_dependency_projection_from_row(row)

    assert claim_intelligence_missing is False
    assert result["analytics_available"] is False
    assert result["analytics"]["available"] is False
    assert result["analytics"]["domain_outputs"] == {}
    assert result["verification"]["available"] is False
    assert result["verification"]["verification_state"] == "NOT_ESTABLISHED"


def test_full_payload_diagnostics_are_opt_in(monkeypatch) -> None:
    monkeypatch.delenv("TTL_UCS_PERSISTENCE_PAYLOAD_DIAGNOSTICS", raising=False)
    assert _persistence_payload_diagnostics_enabled() is False

    monkeypatch.setenv("TTL_UCS_PERSISTENCE_PAYLOAD_DIAGNOSTICS", "1")
    assert _persistence_payload_diagnostics_enabled() is True

    monkeypatch.setenv("TTL_UCS_PERSISTENCE_PAYLOAD_DIAGNOSTICS", "false")
    assert _persistence_payload_diagnostics_enabled() is False
