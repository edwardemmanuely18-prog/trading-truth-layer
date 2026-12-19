from __future__ import annotations

from unittest.mock import Mock

import pytest

from app.services.provider_connections.persistence.database import DatabaseConnectionPersistence
from app.services.provider_connections.service import ProviderConnectionsService


def test_provider_connection_detail_uses_request_session_for_rls_scoped_lookup() -> None:
    service = ProviderConnectionsService.__new__(ProviderConnectionsService)
    request_session = object()
    persistence = Mock()
    persistence.get_for_workspace_readonly_in_session.return_value = None
    service.persistence = persistence

    with pytest.raises(KeyError, match="Provider connection not found"):
        service.get_connection(
            workspace_id=1,
            connection_id="workspace-1:mt5:demo",
            db=request_session,
        )

    persistence.get_for_workspace_readonly_in_session.assert_called_once_with(
        request_session,
        workspace_id=1,
        connection_id="workspace-1:mt5:demo",
    )
    persistence.get.assert_not_called()


def test_provider_connection_readonly_session_lookup_does_not_take_a_row_lock() -> None:
    request_session = Mock()
    query = request_session.query.return_value
    query.filter.return_value = query
    query.first.return_value = None

    persistence = DatabaseConnectionPersistence(session_factory=Mock())
    result = persistence.get_for_workspace_readonly_in_session(
        request_session,
        workspace_id=1,
        connection_id="workspace-1:mt5:demo",
    )

    assert result is None
    request_session.query.assert_called_once()
    query.with_for_update.assert_not_called()
    request_session.close.assert_not_called()
