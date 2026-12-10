from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_evidence_acquisition_routes_are_plan_gated():
    source = (ROOT / "app/api/routes/evidence_acquisition.py").read_text(encoding="utf-8")
    assert "feature.evidence.acquisition.access" in source
    assert "feature.evidence.acquisition.sources.read" in source
    assert "feature.evidence.acquisition.diagnostics.read" in source
    assert "No evidence acquisition or canonicalization occurs here." in source


def test_provider_connections_use_engine_adapter_checks():
    source = (ROOT / "app/api/routes/provider_connections.py").read_text(encoding="utf-8")
    assert "feature.evidence.acquisition.provider_connections.access" in source
    assert "ensure_acquisition_adapter_access" in source
    assert "_ensure_connection_engine" in source
    assert "connection.get(\"provider\")" in source


def test_reporting_engine_is_separately_gated():
    source = (ROOT / "app/api/routes/provider_reporting.py").read_text(encoding="utf-8")
    assert "feature.evidence.acquisition.engine.reporting" in source
    assert "_ensure_reporting_adapter" in source


def test_iec_governance_and_general_acquisition_are_separate():
    governance = (ROOT / "app/api/routes/institutional_evidence_connectivity.py").read_text(encoding="utf-8")
    acquisition = (ROOT / "app/api/routes/iec_general_acquisition.py").read_text(encoding="utf-8")
    assert "feature.evidence.acquisition.institutional_connectivity.access" in governance
    assert "feature.evidence.acquisition.engine.iec" in acquisition
    assert "institutional-https-json-v1" in acquisition
    assert "_select_source_grant" in acquisition
    assert "_require_runtime_scope" in acquisition


def test_broker_adapter_catalogue_is_filtered_by_verified_registry():
    source = (ROOT / "app/api/routes/workspaces.py").read_text(encoding="utf-8")
    assert "feature.evidence.acquisition.adapter_registry.read" in source
    assert "available_acquisition_providers" in source


def test_frontend_layouts_cover_acquisition_surfaces():
    base = ROOT.parent / "frontend/src/app/workspace/[workspaceId]"
    paths = [
        "evidence-acquisition/layout.tsx", "sources/layout.tsx", "adapter-registry/layout.tsx",
        "provider-connections/layout.tsx", "provider-connections/desktop/layout.tsx",
        "provider-connections/gateway/layout.tsx", "provider-connections/reporting/layout.tsx",
        "institutional-evidence-connectivity/layout.tsx",
        "institutional-evidence-connectivity/[profileId]/general-acquisitions/layout.tsx",
    ]
    for relative in paths:
        assert (base / relative).exists(), relative
