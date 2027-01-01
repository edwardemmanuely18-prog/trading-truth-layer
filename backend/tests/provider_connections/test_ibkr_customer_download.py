from __future__ import annotations

import hashlib
from types import SimpleNamespace

from app.services.provider_connections import service as provider_service_module
from app.services.provider_connections.service import ProviderConnectionsService


def test_ibkr_customer_download_uses_executable_package_builder(monkeypatch):
    pairing_token = "test-pairing-credential-that-is-long-enough-for-the-bridge"
    connection = SimpleNamespace(
        id="workspace-42:interactive_brokers:IBKR Paper",
        workspace_id=42,
        provider="interactive_brokers",
        engine="gateway_trading_engine",
        environment=SimpleNamespace(value="demo"),
        connection_name="IBKR Paper",
        configuration={
            "ibkr_bridge": {
                "mode": "paired_https",
                "pairing_token_envelope": {"ciphertext": "test-envelope"},
                "pairing_token_sha256": hashlib.sha256(
                    pairing_token.encode("utf-8")
                ).hexdigest(),
                "local_port": 4002,
                "client_id": 7,
            }
        },
    )
    service = object.__new__(ProviderConnectionsService)
    service.persistence = SimpleNamespace(
        workspace_connections=lambda workspace_id: (
            [connection] if workspace_id == 42 else []
        )
    )
    captured = {}

    monkeypatch.setattr(
        provider_service_module,
        "open_ibkr_bridge_pairing_token",
        lambda envelope: pairing_token if envelope == {"ciphertext": "test-envelope"} else "",
    )

    def build_package(**kwargs):
        captured.update(kwargs)
        return b"executable-customer-zip"

    monkeypatch.setattr(
        provider_service_module,
        "build_ibkr_bridge_package",
        build_package,
    )

    filename, archive, content_type = service.download_desktop_bridge(
        workspace_id=42,
        connection_id=connection.id,
    )

    assert filename == "TTL_IBKR_Bridge_IBKR_Paper.zip"
    assert archive == b"executable-customer-zip"
    assert content_type == "application/zip"
    assert captured["bridge_config"]["pairing_token"] == pairing_token
    assert captured["bridge_config"]["workspace_id"] == 42
    assert captured["bridge_config"]["connection_id"] == connection.id
    assert captured["bridge_config"]["local_port"] == 4002
    assert captured["bridge_config"]["client_id"] == 7
    assert "TTL_IBKR_Bridge.exe" in captured["readme"]
    assert "Start-TTL-IBKR-Bridge.ps1" not in captured["readme"]
