from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api import evidence_registry_entitlement as guard
from app.services.entitlements_v2.contracts import EntitlementNotGranted


def test_core_access_is_legacy_compatible_while_rollout_disabled(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: False)
    evaluator = MagicMock()
    monkeypatch.setattr(guard, "evaluate_feature_entitlement", evaluator)
    mapping = MagicMock(return_value=True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", mapping)

    guard.require_registry_core_access(workspace_id=7, db=MagicMock())

    evaluator.assert_not_called()


def test_core_access_fails_closed_when_no_effective_grant(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        guard,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: (_ for _ in ()).throw(EntitlementNotGranted("resource_mapping_unvalidated")),
    )

    with pytest.raises(HTTPException) as exc:
        guard.require_registry_core_access(workspace_id=7, db=MagicMock())

    assert exc.value.status_code == 403
    assert exc.value.detail["entitlement_key"] == "feature.evidence.registry.core"


def test_core_access_rejects_false_effective_grant(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        guard,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: MagicMock(allowed=False),
    )

    with pytest.raises(HTTPException) as exc:
        guard.require_registry_core_access(workspace_id=7, db=MagicMock())

    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "workspace_entitlement_denied"


def test_advanced_lineage_remains_available_before_rollout(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: False)
    evaluator = MagicMock()
    monkeypatch.setattr(guard, "evaluate_feature_entitlement", evaluator)
    mapping = MagicMock(return_value=True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", mapping)

    assert guard.has_advanced_lineage_access(MagicMock(), workspace_id=7) is True
    evaluator.assert_not_called()


def test_advanced_lineage_denies_unmapped_or_missing_grant(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", lambda *args, **kwargs: False)
    evaluator = MagicMock()
    monkeypatch.setattr(guard, "evaluate_feature_entitlement", evaluator)

    assert guard.has_advanced_lineage_access(MagicMock(), workspace_id=7) is False
    evaluator.assert_not_called()


def test_advanced_lineage_evaluation_failure_redacts_fail_closed(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        guard,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("projection unavailable")),
    )

    assert guard.has_advanced_lineage_access(MagicMock(), workspace_id=7) is False


def test_advanced_lineage_accepts_only_allowed_decision(monkeypatch):
    monkeypatch.setattr(guard, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(guard, "_has_validated_registry_resource_mapping", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        guard,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: MagicMock(allowed=True),
    )

    assert guard.has_advanced_lineage_access(MagicMock(), workspace_id=7) is True


def test_registry_mapping_sql_requires_exact_resource_target_and_validation():
    sql = str(guard._REGISTRY_MAPPING_SQL).lower()
    assert "rm.resource_type = :resource_type" in sql
    assert "rm.resource_key = :resource_key" in sql
    assert "rm.mapping_status = 'validated'" in sql
    assert "d.enforcement_class = :enforcement_class" in sql
