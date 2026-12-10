from datetime import datetime, timezone

from sqlalchemy.dialects import postgresql

from app.models.evidence_registry import EvidenceRegistryModel
from app.services.evidence_registry_v2.persistence.database import (
    _evidence_type_filter_expression,
    _registry_keyset_cursor_expression,
)
from app.services.evidence_registry_v2_service import (
    _expand_evidence_type_query_variants,
)


def _compile(expression) -> str:
    return str(
        expression.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_evidence_type_filter_matches_existing_functional_index_expression():
    sql = _compile(
        _evidence_type_filter_expression(["TRADE", "TRADES"])
    ).lower()

    assert "upper(v2_evidence_registry.evidence_type)" in sql
    assert " in (" in sql
    assert "cast(" not in sql


def test_registry_keyset_predicate_uses_composite_row_comparison():
    cursor_time = datetime(2026, 10, 31, 23, 59, 59, tzinfo=timezone.utc)
    sql = _compile(
        _registry_keyset_cursor_expression(cursor_time, "ev-cursor-001")
    ).lower()

    assert (
        "(v2_evidence_registry.registered_at, "
        "v2_evidence_registry.canonical_evidence_id) < ("
    ) in sql
    assert " or " not in sql
    assert "ev-cursor-001" in sql


def test_keyset_cursor_columns_are_non_nullable():
    assert EvidenceRegistryModel.registered_at.property.columns[0].nullable is False
    assert EvidenceRegistryModel.canonical_evidence_id.property.columns[0].nullable is False


def test_registry_query_index_contract_is_present():
    index_names = {
        index.name
        for index in EvidenceRegistryModel.__table__.indexes
    }

    assert "ix_v2_evidence_registry_workspace_type_registered" in index_names


def test_evidence_type_query_expansion_remains_deterministic_and_bounded():
    variants = _expand_evidence_type_query_variants(
        ["TRADE", "ACCOUNT", "TRADE", " "]
    )

    assert variants == ("ACCOUNT", "ACCOUNTS", "TRADE", "TRADES")
