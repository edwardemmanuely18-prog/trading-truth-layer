from __future__ import annotations

from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2.claim_service import SQLAlchemyUCSApplicationPersistence
from sqlalchemy.dialects import postgresql


class _RecordingQuery:
    def __init__(self):
        self.filters = ()
        self.limit_value = None

    def filter(self, *criteria):
        self.filters = criteria
        return self

    def order_by(self, *criteria):
        self.ordering = criteria
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def all(self):
        return []


class _RecordingSession:
    def __init__(self):
        self.query_result = _RecordingQuery()
        self.queried_model = None

    def query(self, model):
        self.queried_model = model
        return self.query_result


def test_institutional_claim_query_filters_canonical_json_in_database_and_is_bounded():
    session = _RecordingSession()
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    claims, truncated = persistence.list_claims_for_institutional_source_connections(
        workspace_id=72,
        connection_ids=("iec-connection-b", "iec-connection-a", "iec-connection-a"),
        limit=9000,
    )

    assert claims == ()
    assert truncated is False
    assert session.queried_model is UCSClaim
    assert session.query_result.limit_value == 1000

    workspace_clause, institutional_scope_clause = session.query_result.filters
    compiled = institutional_scope_clause.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"render_postcompile": True},
    )
    parameters = compiled.params
    json_values = [value for value in parameters.values() if isinstance(value, list)]
    assert len(json_values) == 2
    flattened = [item for value in json_values for item in value]
    assert all(item["boundary_type"] == "INSTITUTIONAL_SOURCE_CONNECTION" for item in flattened)
    assert all(item["mode"] == "INCLUDE" for item in flattened)
    assert {item["values"][0] for item in flattened} == {"iec-connection-a", "iec-connection-b"}

    sql = str(compiled).upper()
    assert "@>" in sql
    assert {"specification", "scope", "boundaries"}.issubset({value for value in parameters.values() if isinstance(value, str)})


def test_institutional_claim_query_with_no_connections_does_not_query_workspace_inventory():
    session = _RecordingSession()
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    claims, truncated = persistence.list_claims_for_institutional_source_connections(
        workspace_id=72,
        connection_ids=(),
        limit=1000,
    )

    assert claims == ()
    assert truncated is False
    assert session.queried_model is None
