from types import SimpleNamespace

import pytest

from institutional_evidence_connectivity.integrations.persisted_runtime import PersistentScopedMT5IECFacade
from institutional_evidence_connectivity.tests.helpers import make_grant, make_profile, make_request


class MutableGrantRepository:
    def __init__(self, grants):
        self.grants = tuple(grants)
        self.calls = []

    def list(self, workspace_id, profile_id):
        self.calls.append((workspace_id, profile_id))
        return self.grants


class StubService:
    def __init__(self, profile):
        self.topology = SimpleNamespace(repository=SimpleNamespace(get_profile=lambda workspace_id, profile_id: profile if (profile and profile.workspace_id == workspace_id and profile.institutional_profile_id == profile_id) else None))
        self.plan_grants = None
        self.plan_operation = None
        self.acquire_grants = None

    def plan_acquisition(self, *, request, capabilities, grants, operation="READ_EVIDENCE"):
        self.plan_grants = tuple(grants)
        self.plan_operation = operation
        return SimpleNamespace(request_id=request.request_id, capabilities=tuple(capabilities))

    def acquire(self, *, request, plan, grants):
        self.acquire_grants = tuple(grants)
        return {"request_id": request.request_id, "grant_ids": [g.grant_id for g in grants]}


def test_persisted_facade_reloads_grants_between_planning_and_execution():
    profile = make_profile()
    grant = make_grant()
    repository = MutableGrantRepository([grant])
    service = StubService(profile)
    facade = PersistentScopedMT5IECFacade(service=service, grant_repository=repository)
    request = make_request()

    plan = facade.plan_acquisition(request=request, capabilities=())
    assert service.plan_grants == (grant,)
    assert service.plan_operation == "READ_EVIDENCE"

    revoked = make_grant(state="REVOKED")
    repository.grants = (revoked,)
    result = facade.acquire(request=request, plan=plan)

    assert service.acquire_grants == (revoked,)
    assert result["grant_ids"] == [revoked.grant_id]
    assert len(repository.calls) == 2


def test_persisted_facade_fails_closed_when_profile_missing():
    service = StubService(None)
    repository = MutableGrantRepository([make_grant()])
    facade = PersistentScopedMT5IECFacade(service=service, grant_repository=repository)

    with pytest.raises(KeyError, match="institutional profile"):
        facade.plan_acquisition(request=make_request(), capabilities=())
    assert service.plan_grants is None


def test_persisted_facade_rejects_cross_scope_grant_from_bad_repository():
    request = make_request()
    grant = make_grant(workspace_id=request.workspace_id + 1)
    service = StubService(make_profile())
    repository = MutableGrantRepository([grant])
    facade = PersistentScopedMT5IECFacade(service=service, grant_repository=repository)

    with pytest.raises(RuntimeError, match="cross-scope grant"):
        facade.plan_acquisition(request=request, capabilities=())



def test_persisted_institutional_builder_injects_exact_connection_resolver(monkeypatch):
    from institutional_evidence_connectivity.integrations import persisted_runtime

    profile = make_profile()
    connection = SimpleNamespace(
        workspace_id=profile.workspace_id,
        institutional_profile_id=profile.institutional_profile_id,
        system_connection_id="connection-exact",
        source_node_id="node-exact",
        psc_id="psc-exact",
        credential_reference="env://IEC_TEST_TOKEN",
    )

    class ConnectionRepository:
        def __init__(self):
            self.calls = []

        def get_model(self, workspace_id, profile_id, connection_id):
            self.calls.append((workspace_id, profile_id, connection_id))
            if (workspace_id, profile_id, connection_id) == (
                connection.workspace_id,
                connection.institutional_profile_id,
                connection.system_connection_id,
            ):
                return connection
            return None

    repository = ConnectionRepository()
    sentinel = object()
    captured = {}

    def fake_build(**kwargs):
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        persisted_runtime,
        "build_persisted_scoped_mt5_iec_runtime",
        fake_build,
    )
    result = persisted_runtime.build_persisted_institutional_source_iec_runtime(
        provider_connections_service=object(),
        institutional_connection_repository=repository,
    )

    assert result is sentinel
    assert callable(captured["institutional_system_resolver"])
    resolver = captured["institutional_system_resolver"]
    assert resolver(
        connection.workspace_id,
        connection.institutional_profile_id,
        connection.system_connection_id,
    ) is connection
    assert resolver(
        connection.workspace_id,
        connection.institutional_profile_id,
        "another-connection",
    ) is None
    assert repository.calls == [
        (connection.workspace_id, connection.institutional_profile_id, connection.system_connection_id),
        (connection.workspace_id, connection.institutional_profile_id, "another-connection"),
    ]


def test_persisted_institutional_builder_rejects_cross_scope_repository_result(monkeypatch):
    from institutional_evidence_connectivity.integrations import persisted_runtime

    profile = make_profile()
    wrong_connection = SimpleNamespace(
        workspace_id=profile.workspace_id + 1,
        institutional_profile_id=profile.institutional_profile_id,
        system_connection_id="connection-exact",
    )

    class BadRepository:
        def get_model(self, *_args):
            return wrong_connection

    monkeypatch.setattr(
        persisted_runtime,
        "build_persisted_scoped_mt5_iec_runtime",
        lambda **kwargs: kwargs["institutional_system_resolver"],
    )
    resolver = persisted_runtime.build_persisted_institutional_source_iec_runtime(
        provider_connections_service=object(),
        institutional_connection_repository=BadRepository(),
    )

    with pytest.raises(RuntimeError, match="cross-scope record"):
        resolver(profile.workspace_id, profile.institutional_profile_id, "connection-exact")


def test_persisted_institutional_builder_rejects_overridden_resolver():
    from institutional_evidence_connectivity.integrations.persisted_runtime import (
        build_persisted_institutional_source_iec_runtime,
    )

    with pytest.raises(TypeError, match="owned by this persisted composition helper"):
        build_persisted_institutional_source_iec_runtime(
            provider_connections_service=object(),
            institutional_system_resolver=lambda *_args: None,
        )
