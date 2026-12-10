from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute

from app.api import evidence_registry_entitlement as registry_guard
from app.core.db import get_db

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


def test_evidence_registry_api_requires_workspace_domain_and_core_entitlement():
    source = (BACKEND_ROOT / "app/api/routes/evidence_registry_v2.py").read_text(encoding="utf-8")
    assert 'require_v2_domain_access("evidence_registry", "read_only")' in source
    assert "Depends(require_registry_core_access)" in source
    assert "include_advanced_lineage=has_advanced_lineage_access(" in source
    assert "search_v2_evidence_registry_page" in source
    assert 'provider_name: str | None = Query' in source
    assert 'evidence_class: str | None = Query' in source


def test_internal_consumers_keep_full_lineage_defaults():
    source = (BACKEND_ROOT / "app/services/evidence_registry_v2_service.py").read_text(encoding="utf-8")
    assert "include_advanced_lineage: bool = True" in source
    assert "def get_v2_claim_registry_context(" in source
    iis = (BACKEND_ROOT / "app/services/investigation_center_v2/integrations/evidence_registry.py").read_text(encoding="utf-8")
    assert "search_v2_evidence_registry" in iis
    assert "get_v2_evidence_record" in iis


def test_all_seven_registry_pages_have_the_authoritative_entitlement_key():
    base = PROJECT_ROOT / "frontend/src/app/workspace/[workspaceId]"
    expected = {
        "evidence-explorer": "feature.evidence.registry.page.evidence_explorer.access",
        "trading-records": "feature.evidence.registry.page.trading_records.access",
        "audit-integrity": "feature.evidence.registry.page.audit_integrity.access",
        "account-records": "feature.evidence.registry.page.account_records.access",
        "document-records": "feature.evidence.registry.page.document_records.access",
        "system-records": "feature.evidence.registry.page.system_records.access",
        "evidence-packages": "feature.evidence.registry.page.evidence_package.access",
    }
    for page, key in expected.items():
        layout = (base / page / "layout.tsx").read_text(encoding="utf-8")
        assert 'EntitlementPageGate' in layout
        assert key in layout


def test_explorer_detail_inherits_explorer_entitlement_gate():
    base = PROJECT_ROOT / "frontend/src/app/workspace/[workspaceId]"
    assert (base / "evidence-explorer/layout.tsx").exists()
    assert not (base / "evidence-explorer/[canonicalEvidenceId]/layout.tsx").exists()
    page = (base / "evidence-explorer/[canonicalEvidenceId]/page.tsx").read_text(encoding="utf-8")
    assert "advanced_lineage_available === false" in page
    assert "Detailed source lineage" in page


def test_retention_quotas_and_exports_remain_outside_this_batch():
    source = (BACKEND_ROOT / "app/api/evidence_registry_entitlement.py").read_text(encoding="utf-8")
    assert "feature.evidence.registry.retention.extended" not in source
    assert "quota.records.monthly" not in source
    assert "quota.storage.bytes" not in source
    route = (BACKEND_ROOT / "app/api/routes/claim_schemas.py").read_text(encoding="utf-8")
    assert 'feature.evidence.registry.export.audit' not in route


def test_core_entitlement_dependency_binds_workspace_path_and_request_db_session():
    router = APIRouter()

    @router.get(
        "/workspaces/{workspace_id}/evidence-registry/v2",
        dependencies=[Depends(registry_guard.require_registry_core_access)],
    )
    def sample_endpoint(workspace_id: int):
        return {"workspace_id": workspace_id}

    app = FastAPI()
    app.include_router(router)
    route = next(item for item in app.routes if isinstance(item, APIRoute))
    dependency = next(
        item for item in route.dependant.dependencies
        if item.call is registry_guard.require_registry_core_access
    )

    assert [item.name for item in dependency.path_params] == ["workspace_id"]
    assert any(item.call is get_db for item in dependency.dependencies)
