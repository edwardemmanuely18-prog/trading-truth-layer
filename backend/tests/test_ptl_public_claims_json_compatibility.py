from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from app.services.public_trust_layer_v2.services.public_claims_service import (
    _locate_public_verification_records,
)


class _Query:
    def __init__(self, columns):
        self.statement = select(*columns)

    def filter(self, *criteria):
        self.statement = self.statement.where(*criteria)
        return self

    def order_by(self, *criteria):
        self.statement = self.statement.order_by(*criteria)
        return self

    def all(self):
        return [("certificate-1", 41, 7001, 3)]


class _Session:
    def __init__(self):
        self.query_obj = None

    def query(self, *columns):
        self.query_obj = _Query(columns)
        return self.query_obj


def test_public_claim_certificate_locator_compiles_for_postgresql_and_sqlite():
    session = _Session()

    located, ambiguous = _locate_public_verification_records(
        session,
        certificate_ids=("certificate-1",),
    )

    assert located == {"certificate-1": (41, 7001, 3)}
    assert ambiguous == frozenset()
    assert session.query_obj is not None

    postgres_sql = str(
        session.query_obj.statement.compile(dialect=postgresql.dialect())
    )
    sqlite_sql = str(
        session.query_obj.statement.compile(dialect=sqlite.dialect())
    )

    # PostgreSQL JSON/JSONB scalar extraction must use ->>, not the
    # removed JSONB-only .astext comparator attribute.
    assert "->>" in postgres_sql
    assert "public_claim_directory_projection_json" in postgres_sql

    # The same SQLAlchemy expression remains compilable for SQLite fixtures.
    assert "JSON_EXTRACT" in sqlite_sql
    assert "public_claim_directory_projection_json" in sqlite_sql