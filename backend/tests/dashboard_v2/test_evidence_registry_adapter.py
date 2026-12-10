from __future__ import annotations

from datetime import timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.services.dashboard_v2 import evidence_registry as adapter
from app.services.dashboard_v2.overview import build_institutional_overview


def _allow_registry_guards(monkeypatch):
    domain_calls = []
    core_calls = []

    def domain_factory(domain, minimum_level):
        domain_calls.append((domain, minimum_level))
        return lambda access: domain_calls.append(access)

    def core_guard(*, workspace_id, db):
        core_calls.append((workspace_id, db))

    monkeypatch.setattr(adapter, "require_v2_domain_access", domain_factory)
    monkeypatch.setattr(adapter, "require_registry_core_access", core_guard)
    return domain_calls, core_calls


def _summary(workspace_id=42):
    return {
        "workspace_id": workspace_id,
        "total_records": 7,
        "lifecycle_counts": {"REGISTERED": 5, "SUPERSEDED": 2},
        "provider_counts": {"Provider A": 7},
        "evidence_type_counts": {"TRADE": 4, "STATEMENT": 3},
    }


def test_registry_adapter_reads_only_canonical_workspace_summary(monkeypatch):
    domain_calls, core_calls = _allow_registry_guards(monkeypatch)
    source_calls = []
    monkeypatch.setattr(
        adapter,
        "get_v2_evidence_registry_summary",
        lambda workspace_id: (source_calls.append(workspace_id) or _summary(workspace_id)),
    )
    db = MagicMock()
    access = MagicMock()

    result = adapter.read_evidence_registry_summary(
        42, db=db, workspace_access=access
    )

    assert result.source.status == "available"
    assert result.data.total_records == 7
    assert result.data.lifecycle_counts == {"REGISTERED": 5, "SUPERSEDED": 2}
    assert result.data.provider_counts == {"Provider A": 7}
    assert result.data.evidence_type_counts == {"TRADE": 4, "STATEMENT": 3}
    assert result.source.observed_at is None
    assert result.source.source_updated_at is None
    assert result.source.retrieved_at.tzinfo is not None
    assert result.source.retrieved_at.utcoffset() == timezone.utc.utcoffset(result.source.retrieved_at)
    assert result.source.source_reference == "EVIDENCE_REGISTRY_V2.WORKSPACE_SUMMARY"
    assert domain_calls == [("evidence_registry", "read_only"), access]
    assert core_calls == [(42, db)]
    assert source_calls == [42]


def test_registry_domain_denial_is_source_level_not_authorized(monkeypatch):
    core_guard = MagicMock()
    source_reader = MagicMock()
    monkeypatch.setattr(
        adapter,
        "require_v2_domain_access",
        lambda *_: lambda _access: (_ for _ in ()).throw(HTTPException(status_code=403)),
    )
    monkeypatch.setattr(adapter, "require_registry_core_access", core_guard)
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", source_reader)

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "not_authorized"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_DOMAIN_ACCESS_DENIED"
    core_guard.assert_not_called()
    source_reader.assert_not_called()


def test_registry_core_entitlement_denial_is_source_level_not_authorized(monkeypatch):
    monkeypatch.setattr(adapter, "require_v2_domain_access", lambda *_: lambda _access: None)
    monkeypatch.setattr(
        adapter,
        "require_registry_core_access",
        lambda **_: (_ for _ in ()).throw(HTTPException(status_code=403)),
    )
    source_reader = MagicMock()
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", source_reader)

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "not_authorized"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_CORE_ACCESS_DENIED"
    source_reader.assert_not_called()


def test_unverifiable_core_entitlement_mapping_marks_source_unavailable(monkeypatch):
    monkeypatch.setattr(adapter, "require_v2_domain_access", lambda *_: lambda _access: None)
    monkeypatch.setattr(
        adapter,
        "require_registry_core_access",
        lambda **_: (_ for _ in ()).throw(HTTPException(status_code=503)),
    )
    source_reader = MagicMock()
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", source_reader)

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "unavailable"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_ENTITLEMENT_CONTROL_UNAVAILABLE"
    source_reader.assert_not_called()


def test_registry_database_failure_marks_only_registry_source_unavailable(monkeypatch):
    _allow_registry_guards(monkeypatch)
    monkeypatch.setattr(
        adapter,
        "get_v2_evidence_registry_summary",
        lambda _workspace_id: (_ for _ in ()).throw(SQLAlchemyError("database failure")),
    )

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "unavailable"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_READ_FAILED"
    assert result.source.retrieved_at is not None


def test_registry_scope_mismatch_fails_closed_without_publishing_data(monkeypatch):
    _allow_registry_guards(monkeypatch)
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", lambda _wid: _summary(43))

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "unavailable"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_SUMMARY_SCOPE_MISMATCH"


def test_registry_invalid_negative_count_fails_typed_contract(monkeypatch):
    _allow_registry_guards(monkeypatch)
    invalid = _summary()
    invalid["lifecycle_counts"] = {"REGISTERED": -1}
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", lambda _wid: invalid)

    result = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    assert result.source.status == "unavailable"
    assert result.data is None
    assert result.source.limitation_code == "EVIDENCE_REGISTRY_SUMMARY_CONTRACT_INVALID"


@pytest.mark.parametrize("workspace_id", [0, -1, True, "42", None])
def test_registry_adapter_rejects_invalid_workspace_id(workspace_id, monkeypatch):
    domain_factory = MagicMock()
    monkeypatch.setattr(adapter, "require_v2_domain_access", domain_factory)
    with pytest.raises(ValueError):
        adapter.read_evidence_registry_summary(workspace_id, db=MagicMock(), workspace_access=MagicMock())
    domain_factory.assert_not_called()


def test_overview_includes_registry_data_and_keeps_other_sources_not_reported(monkeypatch):
    _allow_registry_guards(monkeypatch)
    monkeypatch.setattr(adapter, "get_v2_evidence_registry_summary", lambda wid: _summary(wid))
    registry_source = adapter.read_evidence_registry_summary(42, db=MagicMock(), workspace_access=MagicMock())

    projection = build_institutional_overview(42, evidence_registry_source=registry_source)

    sources = {item.domain: item for item in projection.sources}
    assert sources["evidence_registry"].status == "available"
    assert sources["evidence_registry"].source_reference == "EVIDENCE_REGISTRY_V2.WORKSPACE_SUMMARY"
    assert sources["evidence_acquisition"].status == "not_reported"
    assert sources["claim_operations_tvs"].status == "not_reported"
    assert projection.data.evidence_registry.total_records == 7
    assert projection.data.institutional_posture is None
    assert projection.data.material_exceptions is None
    assert projection.data.accountable_actions is None
    assert any("does not mean zero" in item for item in projection.limitations)


def test_overview_route_and_service_do_not_duplicate_or_skip_rls_controls():
    backend_root = Path(__file__).resolve().parents[2]
    route_source = (backend_root / "app/api/routes/dashboard_v2.py").read_text(encoding="utf-8-sig")
    assert "@with_workspace_rls_context" in route_source
    assert "dependencies=[Depends(_require_workspace_member_scope)]" in route_source
    assert "require_workspace_member(workspace_id, current_user, db)" in route_source
    assert "read_evidence_registry_summary(" in route_source
    assert "build_institutional_overview(" in route_source


def test_overview_registry_provider_count_is_a_provider_label_count():
    root = Path(__file__).resolve().parents[2].parent
    client = root / "frontend/src/components/dashboard-v2/InstitutionalOverviewClient.tsx"
    source = client.read_text(encoding="utf-8")
    assert 'label: "Provider labels"' in source
    assert 'label: "Provider categories"' not in source
