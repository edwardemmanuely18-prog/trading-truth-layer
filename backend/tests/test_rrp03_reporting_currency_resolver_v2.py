from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationError,
    ClaimMaterializationService,
)


def _materializer(resolver=None):
    service = object.__new__(ClaimMaterializationService)
    service.reporting_currency_resolver = resolver
    return service


def test_settings_v2_workspace_currency_overrides_claim_and_scope_metadata():
    calls = []

    def resolve(workspace_id):
        calls.append(workspace_id)
        return "tzs"

    service = _materializer(resolve)
    result = service._resolve_reporting_currency(
        workspace_id=2401,
        claim=SimpleNamespace(
            reporting_currency="EUR",
            metadata={"reporting_currency": "GBP"},
        ),
        scope=SimpleNamespace(reporting_currency="JPY"),
    )

    assert result == "TZS"
    assert calls == [2401]


def test_settings_v2_workspace_currency_resolver_fails_closed_on_invalid_code():
    service = _materializer(lambda _workspace_id: "US$")

    with pytest.raises(ClaimMaterializationError, match="invalid currency code"):
        service._resolve_reporting_currency(
            workspace_id=2402,
            claim=SimpleNamespace(reporting_currency="EUR", metadata={}),
            scope=SimpleNamespace(reporting_currency=None),
        )


def test_isolated_materializer_fallback_preserves_explicit_scope_currency_without_legacy_service():
    service = _materializer()
    result = service._resolve_reporting_currency(
        workspace_id=2403,
        claim=SimpleNamespace(reporting_currency="EUR", metadata={}),
        scope=SimpleNamespace(reporting_currency="gbp"),
    )

    assert result == "GBP"
    import inspect
    source = inspect.getsource(ClaimMaterializationService._resolve_reporting_currency)
    assert "base_currency_service" not in source


def test_active_claim_operations_route_injects_settings_v2_resolver_everywhere():
    root = Path(__file__).resolve().parents[1]
    route = (root / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")

    assert "from app.services.workspace_settings_v2.service import get_workspace_time_context" in route
    assert "def _resolve_workspace_reporting_currency(db: Session, workspace_id: int) -> str:" in route
    assert "get_workspace_time_context(db, workspace_id=int(workspace_id))" in route
    assert route.count(
        "reporting_currency_resolver=lambda target_workspace_id: _resolve_workspace_reporting_currency(db, target_workspace_id),"
    ) == 5