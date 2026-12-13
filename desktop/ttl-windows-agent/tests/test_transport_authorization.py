from ttl_windows_agent.transport import AgentAuthorizationError
from ttl_windows_agent.state import AgentStateStore


def test_transport_authorization_error_distinguishes_revocation():
    assert AgentAuthorizationError("invalid token").revoked is False
    assert AgentAuthorizationError("device revoked", revoked=True).revoked is True


def test_transport_sequence_can_be_synchronized_to_server(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.initialize(pid=42)
    assert store.next_transport_sequence() == 1
    assert store.ensure_transport_sequence(12) == 12
    assert store.ensure_transport_sequence(8) == 12
    assert store.next_transport_sequence() == 13
