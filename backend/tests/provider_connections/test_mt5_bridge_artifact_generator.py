from __future__ import annotations

from pathlib import Path

import pytest

from app.services.provider_connections.bridge_artifact_generator import (
    build_mql5_artifact,
    render_mql5_bridge,
)
from app.services.provider_connections.desktop_bridge_provisioning import get_bridge_definition


def test_mql5_renderer_embeds_only_connection_scoped_configuration():
    template = (
        'input string BridgeURL = "";\n'
        'input string Environment = "";\n'
        'input string BridgeToken = "";\n'
        'input string WorkspaceId = "";\n'
        'input string ConnectionId = "";\n'
        'input string ConnectionName = "";\n'
    )
    rendered = render_mql5_bridge(
        template=template,
        token="pairing-token-" + "x" * 48,
        environment="live",
        endpoint="https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
        workspace_id=41,
        connection_id="41:MetaTrader 5:Live",
        connection_name='Primary "Live" account',
    )
    assert 'BridgeURL = "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge";' in rendered
    assert 'Environment = "production";' in rendered
    assert 'WorkspaceId = "41";' in rendered
    assert 'ConnectionId = "41:MetaTrader 5:Live";' in rendered
    assert 'ConnectionName = "Primary \\"Live\\" account";' in rendered
    assert "password" not in rendered.lower()
    assert "broker_login" not in rendered.lower()


def test_mql5_renderer_fails_closed_when_required_template_input_is_missing():
    with pytest.raises(ValueError, match="missing the expected 'BridgeToken' input"):
        render_mql5_bridge(
            template=(
                'input string BridgeURL = "";\n'
                'input string Environment = "";\n'
                'input string WorkspaceId = "";\n'
                'input string ConnectionId = "";\n'
                'input string ConnectionName = "";\n'
            ),
            token="x" * 48,
            environment="demo",
            endpoint="https://example.test/mt5-bridge",
            workspace_id=1,
            connection_id="one",
        )


def test_build_mql5_artifact_uses_the_canonical_template_and_mq5_filename():
    definition = get_bridge_definition("MetaTrader 5")
    artifact = build_mql5_artifact(
        definition=definition,
        template_path=definition.template_path,
        token="x" * 48,
        environment="demo",
        endpoint_override="https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
        workspace_id=41,
        connection_id="41:MetaTrader 5:Demo",
        connection_name="Demo Primary",
        filename="TTLBridge_Demo_Primary.mq5",
    )
    rendered = artifact.content.decode("utf-8")
    assert artifact.filename.endswith(".mq5")
    assert artifact.provider == "MetaTrader 5"
    assert 'Environment = "development";' in rendered
    assert 'WorkspaceId = "41";' in rendered
    assert 'ConnectionId = "41:MetaTrader 5:Demo";' in rendered
    assert 'BridgeToken = "' + ("x" * 48) + '";' in rendered
    assert "ACCOUNT_LOGIN" in rendered
    assert "OrderSend(" not in rendered
