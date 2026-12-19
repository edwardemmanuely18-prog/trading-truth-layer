from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.api.routes import ttl_windows_agent_v1 as agent_routes


def _canonical_hash(payload: dict) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def test_mt5_agent_evidence_ingestion_uses_claimed_workspace_session(monkeypatch):
    workspace_id = 41
    agent_id = "9b7d57ab-20c4-4db1-8ae8-aca4cf3c9e8b"
    connection_id = "41:metatrader 5:demo account"
    psc_id = "psc:mt5-agent-ingestion-test"
    installation_id = "a" * 64
    account_ref = "b" * 64
    categories = ["account"]

    db = object()
    statistics = SimpleNamespace(
        synchronization_count=0,
        successful_synchronizations=0,
        evidence_packages=0,
        failed_synchronizations=0,
        last_synchronization=None,
    )
    connection = SimpleNamespace(
        id=connection_id,
        workspace_id=workspace_id,
        provider="MetaTrader 5",
        environment="demo",
        configuration={"evidence_categories": categories},
        statistics=statistics,
        connected=False,
        verified=False,
        status=None,
        health=None,
        updated_at=None,
    )

    import sys
    from app.services.provider_connections import service as provider_service_module
    from provider_source_context import service as psc_service_module

    # The Agent contract workflow adds backend/app/services to PYTHONPATH, so
    # PSC tests have already loaded this module under its top-level package.
    # Alias the same module for the production import path to avoid registering
    # the PSC declarative tables twice on the shared SQLAlchemy Base metadata.
    monkeypatch.setitem(
        sys.modules,
        "app.services.provider_source_context.service",
        psc_service_module,
    )
    assert sys.modules["app.services.provider_source_context.service"] is psc_service_module
    connection_persistence = provider_service_module.provider_connections_service.persistence
    psc_service = psc_service_module.provider_source_context_service
    monkeypatch.setattr(
        connection_persistence,
        "get_for_workspace_readonly_in_session",
        Mock(return_value=connection),
    )
    monkeypatch.setattr(connection_persistence, "update_in_session", Mock())
    monkeypatch.setattr(
        connection_persistence,
        "get",
        Mock(side_effect=AssertionError("must not open a new persistence session")),
    )
    monkeypatch.setattr(
        psc_service,
        "get_connection_binding",
        Mock(return_value={
            "psc_id": psc_id,
            "authorization": {
                "desktop_agent_binding": {
                    "agent": {"agent_id": agent_id},
                    "installation": {"installation_id": installation_id},
                    "account": {"account_ref": account_ref},
                }
            },
        }),
    )
    monkeypatch.setattr(
        psc_service,
        "get_for_provider_connection",
        Mock(return_value=SimpleNamespace(psc_id=psc_id)),
    )

    package = SimpleNamespace(name="canonical-mt5-package")
    raw_evidence = [SimpleNamespace(evidence_id="raw-evidence-1")]
    sync_result = SimpleNamespace(
        synchronization_id="sync-mt5-agent-1",
        metrics=SimpleNamespace(registered=1, duplicates=0, failed=0),
    )

    class _Translator:
        def translate(self, payload):
            assert payload["connection_context"]["account_ref"] == account_ref
            return package

    class _RawAdapter:
        def adapt(self, translated, *, workspace_id, provider_source_context_id):
            assert translated is package
            assert workspace_id == 41
            assert provider_source_context_id == psc_id
            return raw_evidence

    class _Synchronizer:
        def synchronize_batch(self, values):
            assert values == raw_evidence
            return sync_result

    monkeypatch.setattr(
        "app.services.evidence_acquisition.desktop_trading_engine.translators.DesktopTranslator",
        _Translator,
    )
    monkeypatch.setattr(
        "app.services.evidence_acquisition.desktop_trading_engine.validators.validate_package",
        lambda value: None if value is package else (_ for _ in ()).throw(AssertionError("wrong package")),
    )
    monkeypatch.setattr(
        "app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter.DesktopPackageRawEvidenceAdapter",
        _RawAdapter,
    )
    monkeypatch.setattr(
        "app.services.universal_evidence_adapter.synchronization.synchronizer.UniversalEvidenceSynchronizer",
        _Synchronizer,
    )
    monkeypatch.setattr(
        agent_routes,
        "apply_mt5_evidence_scope",
        lambda value, selected: value if value is package and selected == set(categories) else None,
    )

    evidence_payload = {
        "connection_context": {"environment": "demo", "account_ref": account_ref},
        "account": {"login": account_ref, "broker_account_id": account_ref, "currency": "USD"},
    }
    command_payload = {
        "installation_id": installation_id,
        "account_ref": account_ref,
        "environment": "demo",
        "evidence_categories": categories,
    }
    result = {
        "success": True,
        "operation": "acquire",
        "verified": True,
        "account_ref": account_ref,
        "evidence_sha256": _canonical_hash(evidence_payload),
        "evidence_payload": evidence_payload,
    }

    ingestion = agent_routes._ingest_mt5_agent_evidence(
        db=db,
        workspace_id=workspace_id,
        provider_connection_id=connection_id,
        command_payload=command_payload,
        result=result,
        agent_id=agent_id,
    )

    connection_persistence.get_for_workspace_readonly_in_session.assert_called_once_with(
        db,
        workspace_id=workspace_id,
        connection_id=connection_id,
    )
    connection_persistence.get.assert_not_called()
    connection_persistence.update_in_session.assert_called_once_with(db, connection)
    psc_service.get_connection_binding.assert_called_once_with(
        workspace_id=workspace_id,
        provider_connection_id=connection_id,
        db_session=db,
    )
    psc_service.get_for_provider_connection.assert_called_once_with(
        workspace_id=workspace_id,
        provider_connection_id=connection_id,
        db_session=db,
    )
    assert connection.connected is True
    assert connection.verified is True
    assert connection.statistics.synchronization_count == 1
    assert connection.statistics.successful_synchronizations == 1
    assert connection.statistics.evidence_packages == 1
    assert ingestion["raw_evidence_count"] == 1
    assert ingestion["registered"] == 1
    assert ingestion["failed"] == 0
    assert ingestion["provider_source_context_id"] == psc_id


def test_mt5_agent_evidence_ingestion_rejects_binding_context_mismatch(monkeypatch):
    db = object()
    workspace_id = 41
    connection_id = "41:metatrader 5:demo account"
    account_ref = "b" * 64
    connection = SimpleNamespace(
        id=connection_id,
        workspace_id=workspace_id,
        provider="MetaTrader 5",
        environment="demo",
        configuration={"evidence_categories": ["account"]},
    )

    import sys
    from app.services.provider_connections import service as provider_service_module
    from provider_source_context import service as psc_service_module

    monkeypatch.setitem(
        sys.modules,
        "app.services.provider_source_context.service",
        psc_service_module,
    )
    assert sys.modules["app.services.provider_source_context.service"] is psc_service_module
    persistence = provider_service_module.provider_connections_service.persistence
    psc_service = psc_service_module.provider_source_context_service
    monkeypatch.setattr(persistence, "get_for_workspace_readonly_in_session", Mock(return_value=connection))
    monkeypatch.setattr(psc_service, "get_connection_binding", Mock(return_value={
        "psc_id": "psc:expected",
        "authorization": {
            "desktop_agent_binding": {
                "agent": {"agent_id": "agent-1"},
                "installation": {"installation_id": "a" * 64},
                "account": {"account_ref": account_ref},
            }
        },
    }))
    monkeypatch.setattr(
        psc_service,
        "get_for_provider_connection",
        Mock(return_value=SimpleNamespace(psc_id="psc:other")),
    )

    evidence_payload = {
        "connection_context": {"environment": "demo", "account_ref": account_ref},
        "account": {"login": account_ref, "broker_account_id": account_ref, "currency": "USD"},
    }
    result = {
        "success": True,
        "evidence_payload": evidence_payload,
        "evidence_sha256": _canonical_hash(evidence_payload),
    }

    with pytest.raises(HTTPException) as exc:
        agent_routes._ingest_mt5_agent_evidence(
            db=db,
            workspace_id=workspace_id,
            provider_connection_id=connection_id,
            command_payload={
                "installation_id": "a" * 64,
                "account_ref": account_ref,
                "environment": "demo",
                "evidence_categories": ["account"],
            },
            result=result,
            agent_id="agent-1",
        )

    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "mt5_agent_binding_context_mismatch"


def test_agent_mt5_account_payload_uses_real_desktop_translation_and_raw_adapter():
    """Exercise the real Agent-shaped payload through the canonical desktop boundary."""
    from app.mt5_evidence_scope import apply_mt5_evidence_scope
    from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
        DesktopPackageRawEvidenceAdapter,
    )
    from app.services.evidence_acquisition.desktop_trading_engine.translators import (
        DesktopTranslator,
    )
    from app.services.evidence_acquisition.desktop_trading_engine.validators import (
        validate_package,
    )
    from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
        EvidenceType,
    )

    workspace_id = 41
    account_ref = "b" * 64
    psc_id = "psc:mt5-agent-integration-contract"
    agent_payload = {
        "connector_name": "MetaTrader 5",
        "connector_version": "5.0.6231",
        "schema_version": "1.0",
        "connection_context": {
            "environment": "demo",
            "account_ref": account_ref,
        },
        "account": {
            "login": account_ref,
            "broker_account_id": account_ref,
            "account_name": "Account ••••0167",
            "currency": "USD",
        },
        "financial": {},
        "terminal": None,
        "user": None,
        "broker": None,
        "server": None,
        "symbols": [],
        "prices": [],
        "orders": [],
        "executions": [],
        "deals": [],
        "trades": [],
        "positions": [],
        "history": [],
        "activity": [],
    }

    package = DesktopTranslator().translate(agent_payload)
    scoped = apply_mt5_evidence_scope(package, {"account"})
    validate_package(scoped)

    raw_evidence = DesktopPackageRawEvidenceAdapter().adapt(
        scoped,
        workspace_id=workspace_id,
        provider_source_context_id=psc_id,
    )

    assert len(raw_evidence) == 1
    item = raw_evidence[0]
    assert item.evidence_type == EvidenceType.ACCOUNT
    assert item.provider_ids.external_id == account_ref
    assert item.metadata.account.broker_account_id == account_ref
    assert item.metadata.workspace.workspace_id == workspace_id
    assert item.custom_fields["source_engine"] == "DESKTOP_TRADING_ENGINE"
    assert item.custom_fields["provider_source_context_id"] == psc_id
    assert item.raw_payload["broker_account_id"] == account_ref
    assert item.raw_payload["account_name"] == "Account ••••0167"
    assert item.metadata.account.broker_account_name == "Account ••••0167"
    assert item.metadata.transport.payload_hash
    assert item.metadata.transport.evidence_hash == item.metadata.transport.payload_hash
