"""Local SQLite-only tests for the staging runner's synthetic-data cleanup.

These tests never import app.main, access DATABASE_URL, or contact the fixture.
They exercise the cleanup graph against disposable in-memory SQLite tables.
"""
from __future__ import annotations

import pytest
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine, select, text
from sqlalchemy.exc import IntegrityError

from iec_staging_claim_acquisition_e2e import E2EFailure, _cleanup_synthetic_tenant


def _build_disposable_schema(engine):
    metadata = MetaData()
    users = Table(
        "users", metadata,
        Column("id", Integer, primary_key=True),
        Column("email", String, nullable=False),
    )
    workspaces = Table(
        "workspaces", metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False),
    )
    memberships = Table(
        "workspace_memberships", metadata,
        Column("id", Integer, primary_key=True),
        Column("workspace_id", Integer, ForeignKey("workspaces.id"), nullable=False),
        Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    )
    profiles = Table(
        "iec_institutional_profiles", metadata,
        Column("institutional_profile_id", String, primary_key=True),
        Column("workspace_id", Integer, nullable=False),
    )
    psc = Table(
        "provider_source_contexts", metadata,
        Column("psc_id", String, primary_key=True),
        Column("name", String, nullable=False),
    )
    psc_versions = Table(
        "provider_source_context_versions", metadata,
        Column("id", Integer, primary_key=True),
        Column("psc_id", String, ForeignKey("provider_source_contexts.psc_id"), nullable=False),
    )
    grants = Table(
        "iec_authorization_grants", metadata,
        Column("grant_id", String, primary_key=True),
        Column("workspace_id", Integer, nullable=False),
        Column("authorization_scope_ref", String, nullable=False),
    )
    claims = Table(
        "ucs_claims", metadata,
        Column("claim_id", Integer, primary_key=True),
        Column("workspace_id", Integer, nullable=False),
    )
    registry = Table(
        "v2_evidence_registry", metadata,
        Column("canonical_evidence_id", String, primary_key=True),
        Column("workspace_id", Integer, nullable=False),
        Column("evidence_hash", String, nullable=False),
    )
    metadata.create_all(engine)
    return metadata, {
        table.name: table for table in (
            users, workspaces, memberships, profiles, psc, psc_versions, grants, claims, registry
        )
    }


def _count(engine, table_name: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one())


def test_cleanup_removes_only_synthetic_tenant_and_explicit_unscoped_psc_children():
    engine = create_engine("sqlite:///:memory:")
    try:
        _metadata, tables = _build_disposable_schema(engine)
        with engine.begin() as connection:
            connection.execute(tables["users"].insert(), [
                {"id": 11, "email": "synthetic@example.invalid"},
                {"id": 22, "email": "unrelated@example.invalid"},
            ])
            connection.execute(tables["workspaces"].insert(), [
                {"id": 101, "name": "synthetic workspace"},
                {"id": 202, "name": "unrelated workspace"},
            ])
            connection.execute(tables["workspace_memberships"].insert(), [
                {"id": 1001, "workspace_id": 101, "user_id": 11},
                {"id": 2002, "workspace_id": 202, "user_id": 22},
            ])
            connection.execute(tables["iec_institutional_profiles"].insert(), [
                {"institutional_profile_id": "institution:synthetic", "workspace_id": 101},
                {"institutional_profile_id": "institution:other", "workspace_id": 202},
            ])
            connection.execute(tables["provider_source_contexts"].insert(), [
                {"psc_id": "psc:synthetic", "name": "synthetic PSC"},
                {"psc_id": "psc:other", "name": "unrelated PSC"},
            ])
            connection.execute(tables["provider_source_context_versions"].insert(), [
                {"id": 1, "psc_id": "psc:synthetic"},
                {"id": 2, "psc_id": "psc:other"},
            ])
            connection.execute(tables["iec_authorization_grants"].insert(), [
                {"grant_id": "grant:synthetic", "workspace_id": 101, "authorization_scope_ref": "scope:synthetic"},
                {"grant_id": "grant:other", "workspace_id": 202, "authorization_scope_ref": "scope:other"},
            ])
            connection.execute(tables["ucs_claims"].insert(), [
                {"claim_id": 501, "workspace_id": 101},
                {"claim_id": 502, "workspace_id": 202},
            ])
            connection.execute(tables["v2_evidence_registry"].insert(), [
                {"canonical_evidence_id": "evidence:synthetic", "workspace_id": 101, "evidence_hash": "hash:s"},
                {"canonical_evidence_id": "evidence:other", "workspace_id": 202, "evidence_hash": "hash:o"},
            ])

        identities = {
            "institutional_profile_id": "institution:synthetic",
            "psc_id": "psc:synthetic",
            "grant_id": "grant:synthetic",
            "authorization_scope_ref": "scope:synthetic",
            "claim_id": 501,
            "canonical_evidence_id": "evidence:synthetic",
        }
        planned = _cleanup_synthetic_tenant(
            engine, workspace_id=101, owner_user_id=11, identities=identities, dry_run=True
        )
        assert planned >= 8
        # Dry-run must leave every row intact.
        assert _count(engine, "v2_evidence_registry") == 2
        _cleanup_synthetic_tenant(
            engine, workspace_id=101, owner_user_id=11, identities=identities
        )

        for table_name in (
            "workspace_memberships", "iec_institutional_profiles", "provider_source_context_versions",
            "provider_source_contexts", "iec_authorization_grants", "ucs_claims", "v2_evidence_registry",
        ):
            with engine.connect() as connection:
                assert connection.execute(
                    select(tables[table_name]).where(tables[table_name].c.workspace_id == 101)
                ).first() is None if "workspace_id" in tables[table_name].c else True

        assert _count(engine, "users") == 1
        assert _count(engine, "workspaces") == 1
        assert _count(engine, "workspace_memberships") == 1
        assert _count(engine, "iec_institutional_profiles") == 1
        assert _count(engine, "provider_source_contexts") == 1
        assert _count(engine, "provider_source_context_versions") == 1
        assert _count(engine, "iec_authorization_grants") == 1
        assert _count(engine, "ucs_claims") == 1
        assert _count(engine, "v2_evidence_registry") == 1
        with engine.connect() as connection:
            assert connection.execute(select(tables["users"].c.email)).scalar_one() == "unrelated@example.invalid"
            assert connection.execute(select(tables["workspaces"].c.name)).scalar_one() == "unrelated workspace"
            assert connection.execute(select(tables["v2_evidence_registry"].c.canonical_evidence_id)).scalar_one() == "evidence:other"
    finally:
        engine.dispose()


def test_cleanup_refuses_cyclic_target_graph_before_any_delete():
    engine = create_engine("sqlite:///:memory:")
    try:
        metadata = MetaData()
        cycle_a = Table(
            "cycle_a", metadata,
            Column("id", Integer, primary_key=True),
            Column("workspace_id", Integer, nullable=False),
            Column("cycle_b_id", Integer, ForeignKey("cycle_b.id"), nullable=True),
        )
        cycle_b = Table(
            "cycle_b", metadata,
            Column("id", Integer, primary_key=True),
            Column("workspace_id", Integer, nullable=False),
            Column("cycle_a_id", Integer, ForeignKey("cycle_a.id"), nullable=True),
        )
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(cycle_a.insert(), {"id": 1, "workspace_id": 77, "cycle_b_id": None})
            connection.execute(cycle_b.insert(), {"id": 2, "workspace_id": 77, "cycle_a_id": None})
        with pytest.raises(E2EFailure, match="dependency graph has a cycle"):
            _cleanup_synthetic_tenant(engine, workspace_id=77, owner_user_id=None)
        assert _count(engine, "cycle_a") == 1
        assert _count(engine, "cycle_b") == 1
    finally:
        engine.dispose()

def test_cleanup_refuses_cross_workspace_dependent_rows_before_any_delete():
    engine = create_engine("sqlite:///:memory:")
    try:
        metadata = MetaData()
        sources = Table(
            "provider_source_contexts", metadata,
            Column("psc_id", String, primary_key=True),
        )
        links = Table(
            "workspace_scoped_psc_links", metadata,
            Column("id", Integer, primary_key=True),
            Column("workspace_id", Integer, nullable=False),
            Column(
                "psc_id", String,
                ForeignKey("provider_source_contexts.psc_id"),
                nullable=False,
            ),
            Column("label", String, nullable=False),
        )
        metadata.create_all(engine)

        with engine.begin() as connection:
            connection.execute(
                sources.insert(), {"psc_id": "psc:synthetic"}
            )
            connection.execute(links.insert(), [
                {
                    "id": 1, "workspace_id": 77,
                    "psc_id": "psc:synthetic", "label": "synthetic child",
                },
                {
                    "id": 2, "workspace_id": 88,
                    "psc_id": "psc:synthetic", "label": "other tenant child",
                },
            ])

        with pytest.raises(E2EFailure, match="outside the synthetic workspace"):
            _cleanup_synthetic_tenant(
                engine,
                workspace_id=77,
                owner_user_id=None,
                identities={"psc_id": "psc:synthetic"},
            )

        assert _count(engine, "provider_source_contexts") == 1
        assert _count(engine, "workspace_scoped_psc_links") == 2

        with engine.connect() as connection:
            rows = connection.execute(
                select(links.c.id, links.c.workspace_id).order_by(links.c.id)
            ).all()
        assert [(row.id, row.workspace_id) for row in rows] == [(1, 77), (2, 88)]
    finally:
        engine.dispose()


def test_cleanup_refuses_ambiguous_keyless_selector_before_any_delete():
    engine = create_engine("sqlite:///:memory:")
    try:
        metadata = MetaData()
        sources = Table(
            "provider_source_contexts", metadata,
            Column("psc_id", String, primary_key=True),
        )
        notes = Table(
            "keyless_psc_notes", metadata,
            Column(
                "psc_id", String,
                ForeignKey("provider_source_contexts.psc_id"),
                nullable=True,
            ),
            Column("label", String, nullable=False),
        )
        metadata.create_all(engine)

        with engine.begin() as connection:
            connection.execute(
                sources.insert(), {"psc_id": "psc:synthetic"}
            )
            connection.execute(notes.insert(), [
                {"psc_id": None, "label": "target note"},
                {"psc_id": None, "label": "unrelated note"},
            ])

        with pytest.raises(E2EFailure, match="does not exactly match"):
            _cleanup_synthetic_tenant(
                engine,
                workspace_id=77,
                owner_user_id=None,
                identities={
                    "psc_id": "psc:synthetic",
                    "label": "target note",
                },
            )

        assert _count(engine, "provider_source_contexts") == 1
        assert _count(engine, "keyless_psc_notes") == 2

        with engine.connect() as connection:
            rows = connection.execute(
                select(notes.c.psc_id, notes.c.label).order_by(notes.c.label)
            ).all()
        assert [(row.psc_id, row.label) for row in rows] == [
            (None, "target note"),
            (None, "unrelated note"),
        ]
    finally:
        engine.dispose()

def test_cleanup_rolls_back_all_deletes_if_later_delete_fails():
    engine = create_engine("sqlite:///:memory:")
    try:
        metadata = MetaData()
        first = Table(
            "a_cleanup_rows", metadata,
            Column("id", Integer, primary_key=True),
            Column("workspace_id", Integer, nullable=False),
        )
        second = Table(
            "z_cleanup_rows", metadata,
            Column("id", Integer, primary_key=True),
            Column("workspace_id", Integer, nullable=False),
        )
        metadata.create_all(engine)

        with engine.begin() as connection:
            connection.execute(first.insert(), {"id": 1, "workspace_id": 77})
            connection.execute(second.insert(), {"id": 2, "workspace_id": 77})
            connection.execute(text("""
                CREATE TRIGGER block_second_cleanup_delete
                BEFORE DELETE ON z_cleanup_rows
                BEGIN
                    SELECT RAISE(ABORT, 'synthetic delete failure');
                END;
            """))

        # The first table sorts before the second. Its deletion must be rolled
        # back when the second table deliberately rejects its deletion.
        with pytest.raises(IntegrityError, match="synthetic delete failure"):
            _cleanup_synthetic_tenant(
                engine,
                workspace_id=77,
                owner_user_id=None,
            )

        assert _count(engine, "a_cleanup_rows") == 1
        assert _count(engine, "z_cleanup_rows") == 1

        with engine.connect() as connection:
            first_row = connection.execute(
                select(first.c.id, first.c.workspace_id)
            ).one()
            second_row = connection.execute(
                select(second.c.id, second.c.workspace_id)
            ).one()

        assert (first_row.id, first_row.workspace_id) == (1, 77)
        assert (second_row.id, second_row.workspace_id) == (2, 77)
    finally:
        engine.dispose()
