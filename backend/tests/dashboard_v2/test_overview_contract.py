from datetime import timezone

import pytest

from app.schemas.dashboard_v2 import DashboardOverviewProjection
from app.services.dashboard_v2.overview import build_institutional_overview


def test_overview_foundation_is_workspace_scoped_and_source_transparent():
    projection = build_institutional_overview(42)

    assert isinstance(projection, DashboardOverviewProjection)
    assert projection.workspace_id == 42
    assert projection.reporting_scope.workspace_id == 42
    assert projection.reporting_scope.scope_kind == "workspace"
    assert projection.projection_version == "1.0"
    assert projection.generated_at.tzinfo is not None
    assert projection.generated_at.utcoffset() is not None

    expected_domains = {
        "evidence_acquisition",
        "evidence_registry",
        "claim_operations_tvs",
        "trust_intelligence",
        "institutional_investigation_centre",
        "market_environment",
        "public_trust_layer",
        "administration",
    }
    assert {source.domain for source in projection.sources} == expected_domains
    assert len(projection.sources) == len(expected_domains)

    for source in projection.sources:
        assert source.status == "not_reported"
        assert source.retrieved_at is None
        assert source.observed_at is None
        assert source.source_reference is None
        assert source.limitation_code == "DASHBOARD_ADAPTER_PENDING"

    # Null sections do not falsely imply that empty lists were queried/confirmed.
    assert projection.data.institutional_posture is None
    assert projection.data.material_exceptions is None
    assert projection.data.accountable_actions is None
    assert any("does not mean zero" in item for item in projection.limitations)


@pytest.mark.parametrize("workspace_id", [0, -1, True, "42", None])
def test_overview_rejects_invalid_workspace_ids(workspace_id):
    with pytest.raises(ValueError):
        build_institutional_overview(workspace_id)

def test_dashboard_ti_overview_persistence_reader_excludes_graph_payloads():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_service.py"
    ).read_text(encoding="utf-8")

    start = source.rindex("def get_trust_intelligence_overview_projection(")
    end = source.index("def get_trust_intelligence_disclosure_projection(", start)
    method = source[start:end]

    assert "graph_indexes" not in method
    assert '"analytical_relationship_graph"' in method
    assert '"trust_pillar_matrix"' not in method
    assert '"selected_graph_count": 0' in method

def test_dashboard_claims_and_ti_reads_emit_same_session_database_identity():
    from pathlib import Path

    backend_root = Path(__file__).parents[2]
    diagnostics = (backend_root / "app" / "services" / "dashboard_v2" / "diagnostics.py").read_text(encoding="utf-8")
    claims = (backend_root / "app" / "services" / "dashboard_v2" / "claims_verification.py").read_text(encoding="utf-8")
    persistence = (backend_root / "app" / "services" / "claim_operations_v2" / "claim_service.py").read_text(encoding="utf-8")

    assert "to_regclass('public.ucs_claim_snapshot_revisions')" in diagnostics
    assert 'emit_database_identity(db, stage="claims.snapshot_database_identity")' in claims
    assert 'emit_database_identity(self.db, stage="trust_intelligence.snapshot_database_identity")' in persistence
    assert "url.password" not in diagnostics
    assert "connection_string" not in diagnostics
