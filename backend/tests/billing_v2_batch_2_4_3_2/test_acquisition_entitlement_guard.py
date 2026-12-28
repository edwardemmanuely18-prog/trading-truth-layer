from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api import acquisition_entitlement as guard


class _Mappings:
    def __init__(self, first=None, all_rows=None):
        self._first = first
        self._all = list(all_rows or ([] if first is None else [first]))
    def first(self):
        return self._first
    def all(self):
        return self._all


class _Result:
    def __init__(self, first=None, all_rows=None):
        self._m = _Mappings(first=first, all_rows=all_rows)
    def mappings(self):
        return self._m


def test_engine_aliases_are_canonical():
    assert guard.normalize_engine_key("desktop_trading_engine") == "desktop_trading"
    assert guard.normalize_engine_key("gateway") == "gateway"
    assert guard.normalize_engine_key("financial_engine") == "financial"
    assert guard.normalize_engine_key("provider_reporting_engine") == "reporting"
    assert guard.normalize_engine_key("institutional_evidence_connectivity") == "iec"
    assert guard.normalize_engine_key("unknown") is None


def test_gateway_provider_scope_is_explicit():
    assert guard.GATEWAY_PROVIDER_ALLOWLIST == {"ibkr", "binance", "kraken"}
    assert guard.normalize_provider_code("Interactive Brokers") == "ibkr"
    assert guard.normalize_provider_code("IBKR Gateway") == "ibkr"
    assert guard.normalize_provider_code("Sierra Chart") == "sierra_chart"


def test_adapter_mapping_key_is_engine_scoped():
    assert guard.adapter_resource_key("desktop_trading", "mt5_adapter") == "desktop_trading:mt5_adapter"
    assert guard.adapter_resource_key("gateway", "mt5_adapter") == "gateway:mt5_adapter"


def test_mt4_requires_exact_source_attested_desktop_adapter_mapping(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    db = MagicMock()
    db.execute.side_effect = [
        _Result(first={
            "engine_key": "desktop_trading",
            "validation_status": "validated",
        }),
        _Result(all_rows=[{
            "adapter_key": "mt4_adapter",
            "provider_code": "MetaTrader 4",
        }]),
    ]

    result = guard.ensure_acquisition_adapter_access(
        db,
        workspace_id=2,
        engine_key="desktop_trading_engine",
        provider_code="MetaTrader 4",
        adapter_key="mt4_adapter",
    )

    assert result == {
        "engine_key": "desktop_trading",
        "adapter_key": "mt4_adapter",
        "provider_code": "mt4",
    }
    assert db.execute.call_args_list[1].args[1] == {
        "entitlement_key": "feature.evidence.acquisition.engine.desktop_trading",
        "engine_key": "desktop_trading",
        "adapter_resource_key": "desktop_trading:mt4_adapter",
    }


def test_ctrader_requires_exact_source_attested_desktop_adapter_mapping(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    db = MagicMock()
    db.execute.side_effect = [
        _Result(first={
            "engine_key": "desktop_trading",
            "validation_status": "validated",
        }),
        _Result(all_rows=[{
            "adapter_key": "ctrader_adapter",
            "provider_code": "cTrader",
        }]),
    ]

    result = guard.ensure_acquisition_adapter_access(
        db,
        workspace_id=9,
        engine_key="desktop_trading_engine",
        provider_code="cTrader",
        adapter_key="ctrader_adapter",
    )

    assert result == {
        "engine_key": "desktop_trading",
        "adapter_key": "ctrader_adapter",
        "provider_code": "ctrader",
    }
    assert db.execute.call_args_list[1].args[1] == {
        "entitlement_key": "feature.evidence.acquisition.engine.desktop_trading",
        "engine_key": "desktop_trading",
        "adapter_resource_key": "desktop_trading:ctrader_adapter",
    }


def test_disabled_rollout_preserves_legacy_path(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", False, raising=False)
    db = MagicMock()
    assert guard.ensure_acquisition_adapter_access(
        db, workspace_id=1, engine_key="desktop_trading", provider_code="mt5"
    ) is None
    db.execute.assert_not_called()


def test_financial_engine_is_reserved_even_when_plan_value_might_be_true(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    with pytest.raises(HTTPException) as exc:
        guard.ensure_acquisition_adapter_access(
            MagicMock(), workspace_id=1, engine_key="financial", provider_code="bank"
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "acquisition_engine_reserved"


def test_gateway_rejects_provider_outside_matrix_scope(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    with pytest.raises(HTTPException) as exc:
        guard.ensure_acquisition_adapter_access(
            MagicMock(), workspace_id=1, engine_key="gateway", provider_code="bybit"
        )
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "gateway_provider_out_of_scope"


def test_engine_unvalidated_fails_closed(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(guard, "evaluate_feature_entitlement", lambda *a, **k: MagicMock(allowed=True), raising=False)
    # Inject the evaluator module import with a simple module-like object.
    import sys, types
    contracts = types.ModuleType("app.services.entitlements_v2.contracts")
    class EntitlementError(Exception):
        http_status = 403
    contracts.EntitlementError = EntitlementError
    evaluator = types.ModuleType("app.services.entitlements_v2.evaluator")
    evaluator.evaluate_feature_entitlement = lambda *a, **k: MagicMock(allowed=True)
    monkeypatch.setitem(sys.modules, "app.services.entitlements_v2.contracts", contracts)
    monkeypatch.setitem(sys.modules, "app.services.entitlements_v2.evaluator", evaluator)
    db = MagicMock()
    db.execute.return_value = _Result(first={"engine_key": "desktop_trading", "validation_status": "not_assessed"})
    with pytest.raises(HTTPException) as exc:
        guard.ensure_acquisition_adapter_access(db, workspace_id=1, engine_key="desktop_trading")
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "acquisition_engine_not_validated"


def test_source_audit_boundaries_are_preserved():
    assert "No SQL migration" in Path(__file__).with_name("README.contract.txt").read_text(encoding="utf-8")


def _install_allow_entitlement(monkeypatch):
    import sys, types
    contracts = types.ModuleType("app.services.entitlements_v2.contracts")
    class EntitlementError(Exception):
        http_status = 403
    contracts.EntitlementError = EntitlementError
    evaluator = types.ModuleType("app.services.entitlements_v2.evaluator")
    evaluator.evaluate_feature_entitlement = lambda *a, **k: MagicMock(allowed=True)
    monkeypatch.setitem(sys.modules, "app.services.entitlements_v2.contracts", contracts)
    monkeypatch.setitem(sys.modules, "app.services.entitlements_v2.evaluator", evaluator)


def test_adapter_resolution_normalizes_provider_alias_and_checks_exact_mapping(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    db = MagicMock()
    db.execute.side_effect = [
        _Result(first={"engine_key": "desktop_trading", "validation_status": "validated"}),
        _Result(all_rows=[{"adapter_key": "mt5_adapter", "provider_code": "MetaTrader 5"}]),
        _Result(first={"adapter_key": "mt5_adapter", "provider_code": "MetaTrader 5"}),
    ]
    result = guard.ensure_acquisition_adapter_access(
        db, workspace_id=9, engine_key="desktop_trading", provider_code="mt5"
    )
    assert result == {
        "engine_key": "desktop_trading",
        "adapter_key": "mt5_adapter",
        "provider_code": "mt5",
    }
    assert db.execute.call_args_list[2].args[1]["adapter_resource_key"] == "desktop_trading:mt5_adapter"


def test_engine_grant_without_validated_adapter_mapping_stays_unavailable(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    db = MagicMock()
    db.execute.side_effect = [
        _Result(first={"engine_key": "desktop_trading", "validation_status": "validated"}),
        _Result(all_rows=[{"adapter_key": "mt5_adapter", "provider_code": "mt5"}]),
        _Result(first=None),
    ]
    with pytest.raises(HTTPException) as exc:
        guard.ensure_acquisition_adapter_access(
            db, workspace_id=9, engine_key="desktop_trading", provider_code="mt5"
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "acquisition_adapter_not_validated"



def test_engine_entitlement_allows_connection_lifecycle_before_adapter_certification(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    db = MagicMock()

    result = guard.ensure_acquisition_engine_entitlement(
        db,
        workspace_id=9,
        engine_key="desktop_trading_engine",
        provider_code="MetaTrader 5",
    )

    assert result == {
        "engine_key": "desktop_trading",
        "entitlement_key": "feature.evidence.acquisition.engine.desktop_trading",
        "provider_code": "mt5",
    }
    # Connection testing/verification must not query engine certification,
    # adapter source attestations, or adapter resource mappings.
    db.execute.assert_not_called()


def test_engine_entitlement_still_requires_effective_workspace_engine_grant(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _install_allow_entitlement(monkeypatch)
    import sys

    sys.modules["app.services.entitlements_v2.evaluator"].evaluate_feature_entitlement = (
        lambda *_args, **_kwargs: MagicMock(allowed=False)
    )

    with pytest.raises(HTTPException) as exc:
        guard.ensure_acquisition_engine_entitlement(
            MagicMock(),
            workspace_id=9,
            engine_key="desktop_trading",
            provider_code="mt5",
        )

    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "acquisition_engine_entitlement_denied"


def test_engine_entitlement_keeps_financial_reserved_and_gateway_allowlist(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)

    with pytest.raises(HTTPException) as financial:
        guard.ensure_acquisition_engine_entitlement(
            MagicMock(), workspace_id=9, engine_key="financial", provider_code="swift"
        )
    assert financial.value.status_code == 503
    assert financial.value.detail["code"] == "acquisition_engine_reserved"

    with pytest.raises(HTTPException) as gateway:
        guard.ensure_acquisition_engine_entitlement(
            MagicMock(), workspace_id=9, engine_key="gateway", provider_code="bybit"
        )
    assert gateway.value.status_code == 403
    assert gateway.value.detail["code"] == "gateway_provider_out_of_scope"


def test_engine_entitlement_disabled_rollout_preserves_legacy_path(monkeypatch):
    monkeypatch.setattr(guard.settings, "TTL_ENTITLEMENTS_V2_ENABLED", False, raising=False)
    db = MagicMock()

    assert guard.ensure_acquisition_engine_entitlement(
        db, workspace_id=9, engine_key="desktop_trading", provider_code="mt5"
    ) is None
    db.execute.assert_not_called()
