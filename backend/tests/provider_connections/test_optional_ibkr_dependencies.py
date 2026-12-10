from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.provider_connections import provider_dependencies as deps


def test_missing_ibapi_is_a_structured_provider_unavailable_error(monkeypatch):
    def missing_ibapi(_module_name):
        raise ModuleNotFoundError("No module named 'ibapi'", name="ibapi")

    monkeypatch.setattr(deps, "import_module", missing_ibapi)

    with pytest.raises(deps.ProviderDependencyUnavailable) as captured:
        deps.load_optional_provider_adapter(
            module_name="app.vendor.ibkr_adapter",
            attribute_name="IBKRAdapter",
            provider="interactive_brokers_desktop",
            dependency="ibapi",
        )

    exc = captured.value
    assert exc.status_code == 503
    assert exc.code == "PROVIDER_ADAPTER_UNAVAILABLE"
    assert exc.provider == "interactive_brokers_desktop"
    assert exc.dependency == "ibapi"
    assert exc.as_detail()["code"] == "PROVIDER_ADAPTER_UNAVAILABLE"


def test_gateway_dependency_uses_same_controlled_error_contract(monkeypatch):
    def missing_ibapi(_module_name):
        raise ModuleNotFoundError("No module named 'ibapi.client'", name="ibapi.client")

    monkeypatch.setattr(deps, "import_module", missing_ibapi)

    with pytest.raises(deps.ProviderDependencyUnavailable) as captured:
        deps.load_optional_provider_adapter(
            module_name="app.vendor.ibkr_gateway_adapter",
            attribute_name="IBKRGatewayAdapter",
            provider="interactive_brokers_gateway",
            dependency="ibapi",
        )

    assert captured.value.as_detail()["provider"] == "interactive_brokers_gateway"


def test_missing_unrelated_application_module_is_not_masked(monkeypatch):
    def missing_internal(_module_name):
        raise ModuleNotFoundError("No module named 'app.internal_missing'", name="app.internal_missing")

    monkeypatch.setattr(deps, "import_module", missing_internal)

    with pytest.raises(ModuleNotFoundError) as captured:
        deps.load_optional_provider_adapter(
            module_name="app.vendor.ibkr_adapter",
            attribute_name="IBKRAdapter",
            provider="interactive_brokers_desktop",
            dependency="ibapi",
        )

    assert captured.value.name == "app.internal_missing"


def test_loader_returns_requested_adapter_attribute(monkeypatch):
    adapter = object()
    monkeypatch.setattr(deps, "import_module", lambda _name: SimpleNamespace(IBKRAdapter=adapter))

    resolved = deps.load_optional_provider_adapter(
        module_name="app.vendor.ibkr_adapter",
        attribute_name="IBKRAdapter",
        provider="interactive_brokers_desktop",
        dependency="ibapi",
    )

    assert resolved is adapter


def test_service_module_has_no_eager_ibkr_adapter_imports():
    from pathlib import Path
    import ast

    service_path = Path(__file__).parents[2] / "app" / "services" / "provider_connections" / "service.py"
    tree = ast.parse(service_path.read_text(encoding="utf-8"))

    eager_ibkr_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.endswith(".ibkr_adapter") or node.module.endswith(".ibkr_gateway_adapter"):
                eager_ibkr_imports.append(node.module)

    assert eager_ibkr_imports == []
