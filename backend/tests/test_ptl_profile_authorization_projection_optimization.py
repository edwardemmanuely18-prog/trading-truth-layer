from __future__ import annotations

from types import SimpleNamespace


def _request():
    from starlette.requests import Request

    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "https",
            "path": "/ptl-test",
            "raw_path": b"/ptl-test",
            "query_string": b"",
            "headers": [],
            "client": ("test", 1),
            "server": ("test", 443),
        }
    )


def test_mfa_requirement_is_evaluated_once_per_request_and_false_is_cached(monkeypatch):
    from app.api import deps

    calls: list[tuple[object, int]] = []

    def required(db, user_id):
        calls.append((db, user_id))
        return False

    monkeypatch.setattr(deps, "user_requires_mfa", required)
    request = _request()
    db = object()

    user = SimpleNamespace(id=17)
    assert deps._request_mfa_required(request, db, user) is False
    assert deps._request_mfa_required(request, db, user) is False
    assert calls == [(db, 17)]


def test_mfa_requirement_cache_is_bound_to_authenticated_user(monkeypatch):
    from app.api import deps

    calls: list[int] = []
    monkeypatch.setattr(deps, "user_requires_mfa", lambda db, user_id: calls.append(user_id) or user_id == 17)
    request = _request()
    db = object()

    assert deps._request_mfa_required(request, db, SimpleNamespace(id=17)) is True
    assert deps._request_mfa_required(request, db, SimpleNamespace(id=18)) is False
    assert deps._request_mfa_required(request, db, SimpleNamespace(id=18)) is False
    assert calls == [17, 18]


def test_mfa_requirement_cache_is_not_shared_between_requests(monkeypatch):
    from app.api import deps

    calls: list[int] = []
    monkeypatch.setattr(deps, "user_requires_mfa", lambda db, user_id: calls.append(user_id) or True)

    first = _request()
    second = _request()
    db = object()

    assert deps._request_mfa_required(first, db, SimpleNamespace(id=17)) is True
    assert deps._request_mfa_required(second, db, SimpleNamespace(id=17)) is True
    assert calls == [17, 17]


def test_v2_workspace_authorization_uses_request_local_mfa_resolver():
    from pathlib import Path
    import inspect
    from app.api import authorization_v2_deps

    source = inspect.getsource(authorization_v2_deps._resolve_v2_workspace_authorization)
    assert "_request_mfa_required(request, db, current_user)" in source
    assert "user_requires_mfa(db, current_user.id)" not in source


def test_founder_bootstrap_schema_metadata_is_cached_per_engine_and_invalidatable():
    from app.services.authorization_v2 import member_access_resolver as resolver

    class Engine:
        dialect = SimpleNamespace(name="postgresql")

    class Result:
        def one(self):
            return (True, True)

    class DB:
        def __init__(self, engine):
            self.engine = engine
            self.calls = 0

        def get_bind(self):
            return self.engine

        def execute(self, statement):
            self.calls += 1
            return Result()

    engine = Engine()
    first_session = DB(engine)
    second_session = DB(engine)

    resolver.invalidate_founder_bootstrap_schema_state_cache(engine)
    assert resolver.founder_bootstrap_schema_state(first_session) == (True, True)
    assert resolver.founder_bootstrap_schema_state(second_session) == (True, True)
    assert first_session.calls == 1
    assert second_session.calls == 0

    resolver.invalidate_founder_bootstrap_schema_state_cache(engine)
    assert resolver.founder_bootstrap_schema_state(second_session) == (True, True)
    assert second_session.calls == 1


def test_founder_bootstrap_schema_probe_failure_fails_closed_and_is_not_cached():
    from app.services.authorization_v2 import member_access_resolver as resolver

    class Engine:
        dialect = SimpleNamespace(name="postgresql")

    class DB:
        def __init__(self):
            self.engine = Engine()
            self.calls = 0

        def get_bind(self):
            return self.engine

        def execute(self, statement):
            self.calls += 1
            raise RuntimeError("temporary schema probe failure")

    db = DB()
    resolver.invalidate_founder_bootstrap_schema_state_cache(db.engine)
    assert resolver.founder_bootstrap_schema_state(db) == (False, False)
    assert resolver.founder_bootstrap_schema_state(db) == (False, False)
    assert db.calls == 2


def test_claims_topology_query_loads_only_connection_ids(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    selected_columns = []

    class Query:
        def __init__(self, columns):
            self.columns = columns

        def filter(self, *predicates):
            assert len(predicates) == 2
            return self

        def all(self):
            return [SimpleNamespace(system_connection_id="iec-connection-1")]

    class DB:
        def query(self, *columns):
            selected_columns.append(columns)
            return Query(columns)

    nodes, connections = route._institution_topology(
        DB(), workspace_id=44, profile_id="iec-profile-100", include_nodes=False
    )

    assert nodes == []
    assert [row.system_connection_id for row in connections] == ["iec-connection-1"]
    assert len(selected_columns) == 1
    assert selected_columns[0] == (route.IECInstitutionalSystemConnectionModel.system_connection_id,)


def test_evidence_topology_uses_bounded_projection_columns(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    selected_columns = []

    class Query:
        def __init__(self, columns):
            self.columns = columns

        def filter(self, *predicates):
            assert len(predicates) == 2
            return self

        def all(self):
            if self.columns[0] is route.IECSourceNodeModel.source_node_id:
                return [SimpleNamespace(source_node_id="node-1", psc_id="psc-1", source_label="System A")]
            return [SimpleNamespace(
                system_connection_id="connection-1",
                system_name="System A",
                vendor_name="Vendor A",
                source_role="FINANCIAL",
                state="ACTIVE",
            )]

    class DB:
        def query(self, *columns):
            selected_columns.append(columns)
            return Query(columns)

    nodes, connections = route._institution_topology(
        DB(), workspace_id=44, profile_id="iec-profile-100"
    )

    assert nodes[0].source_node_id == "node-1"
    assert nodes[0].psc_id == "psc-1"
    assert nodes[0].source_label == "System A"
    assert connections[0].system_connection_id == "connection-1"
    assert connections[0].system_name == "System A"
    assert selected_columns == [
        (
            route.IECSourceNodeModel.source_node_id,
            route.IECSourceNodeModel.psc_id,
            route.IECSourceNodeModel.source_label,
        ),
        (
            route.IECInstitutionalSystemConnectionModel.system_connection_id,
            route.IECInstitutionalSystemConnectionModel.system_name,
            route.IECInstitutionalSystemConnectionModel.vendor_name,
            route.IECInstitutionalSystemConnectionModel.source_role,
            route.IECInstitutionalSystemConnectionModel.state,
        ),
    ]


def test_claims_endpoint_skips_source_node_topology(monkeypatch):
    from uuid import UUID
    from types import SimpleNamespace

    from app.api.routes import institutional_profile_intelligence_v2 as route

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    subject = SimpleNamespace(subject_id=subject_id)
    connection = SimpleNamespace(system_connection_id="iec-connection-1")
    observed = {}

    def topology(*args, **kwargs):
        observed.update(kwargs)
        return [], [connection]

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (subject, profile))
    monkeypatch.setattr(route, "_institution_topology", topology)
    monkeypatch.setattr(
        route,
        "claim_matches_institutional_connections",
        lambda *args, **kwargs: (False, 0),
    )

    result = route.get_institutional_subject_claims(
        workspace_id=44,
        subject_id=subject_id,
        db=SimpleNamespace(info={"ttl_rls_context": {"user_id": "7", "workspace_id": "44"}}),
        ucs=SimpleNamespace(list_claims_for_institutional_source_connections=lambda **kwargs: ([], False)),
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
    )

    assert observed["include_nodes"] is False
    assert result["total_mapped_claim_versions"] == 0


def test_founder_bootstrap_rows_are_loaded_only_when_grant_references_exist():
    import inspect
    from app.services.authorization_v2 import member_access_resolver as resolver

    source = inspect.getsource(resolver.resolve_member_access)
    assert "founder_bootstrap_references" in source
    assert "if founder_bootstrap_schema_is_ready and founder_bootstrap_references:" in source


def test_founder_bootstrap_schema_cache_isolated_between_engines():
    from app.services.authorization_v2 import member_access_resolver as resolver

    class Engine:
        dialect = SimpleNamespace(name="postgresql")

    class Result:
        def one(self):
            return (False, False)

    class DB:
        def __init__(self, engine):
            self.engine = engine
            self.calls = 0

        def get_bind(self):
            return self.engine

        def execute(self, statement):
            self.calls += 1
            return Result()

    engine_a, engine_b = Engine(), Engine()
    db_a, db_b = DB(engine_a), DB(engine_b)
    resolver.invalidate_founder_bootstrap_schema_state_cache()

    assert resolver.founder_bootstrap_schema_state(db_a) == (False, False)
    assert resolver.founder_bootstrap_schema_state(db_b) == (False, False)
    assert resolver.founder_bootstrap_schema_state(db_a) == (False, False)
    assert db_a.calls == 1
    assert db_b.calls == 1
