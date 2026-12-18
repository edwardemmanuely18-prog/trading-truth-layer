from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2.claim_service import (
    ClaimOperationsService,
    SQLAlchemyUCSApplicationPersistence,
)
from app.services.trust_intelligence_v2.domain_resolver import (
    _dependency_state,
    load_workspace_claim_inventory,
)
from app.services.trust_intelligence_v2.pillar_intelligence import _claim_metadata


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.filter_args = ()
        self.order_by_args = ()

    def filter(self, *args, **kwargs):
        self.filter_args = args
        return self

    def order_by(self, *args, **kwargs):
        self.order_by_args = args
        return self

    def all(self):
        return self.rows


def _inventory_row():
    created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    updated_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    verified_at = datetime(2026, 12, 3, tzinfo=timezone.utc)
    return (
        501,                               # id
        1007,                              # claim_number
        2,                                 # version_number
        "RISK",                            # claim_type
        "Risk inventory claim",            # name
        "Purpose",                         # purpose
        "Institutional question",           # institutional_question
        None,                              # root_claim_id
        None,                              # parent_claim_id
        "ROOT",                            # version_relationship
        "ACTIVE",                          # lifecycle
        "WORKSPACE",                       # visibility
        True,                              # mutable
        False,                             # terminal
        None,                              # claim_hash (exercise JSON fallback)
        created_at,                        # created_at
        updated_at,                        # updated_at
        verified_at,                       # verified_at
        None,                              # published_at
        None,                              # locked_at
        "2026-11-30T00:00:00+00:00",       # effective_at
        {"decision_owner": "committee"},   # decision_context
        "canonical-hash",                  # lineage.claim_hash
        499,                               # lineage.root_claim_id
        498,                               # lineage.parent_claim_id
        1,                                 # lineage.version_number
    "AUTHORIZED",                       # authority_model.status
    )


def test_inventory_projection_reads_selected_columns_and_preserves_metadata():
    row = _inventory_row()
    query = _Query([row])
    session = MagicMock()
    session.query.return_value = query

    persistence = SQLAlchemyUCSApplicationPersistence(session)
    persistence._query_all_with_retry = lambda factory, *, label: factory().all()

    result = persistence.list_claim_inventory(workspace_id=73)

    assert len(result) == 1
    record = result[0]
    assert record["specification"]["identity"] == {
        "claim_id": 501,
        "claim_number": 1007,
        "version_number": 2,
        "root_claim_id": None,
        "parent_claim_id": None,
        "version_relationship": "ROOT",
    }
    assert record["specification"]["claim_type"] == "RISK"
    assert record["specification"]["decision_context"] == {
        "decision_owner": "committee"
    }
    assert record["specification"]["authority_model"] == {"status": "AUTHORIZED"}
    assert record["lifecycle"] == {
        "lifecycle": "ACTIVE",
        "visibility": "WORKSPACE",
        "mutable": True,
        "terminal": False,
    }
    assert record["lineage"] == {
        "claim_hash": "canonical-hash",
        "root_claim_id": 499,
        "parent_claim_id": 498,
        "version_number": 1,
    }
    assert record["effective_at"] == "2026-11-30T00:00:00+00:00"
    assert record["created_at"] == row[15]
    assert record["verified_at"] == row[17]

    # This is a scalar/JSON-path projection, not ORM entity hydration.
    selected = session.query.call_args.args
    # Use identity comparison: SQLAlchemy mapped attributes overload ==.
    assert all(item is not UCSClaim for item in selected)
    assert all(item is not UCSClaim.canonical_json for item in selected)
    assert all(item is not UCSClaim.authoring_contract_json for item in selected)
    assert len(selected) == 27

    compiled = query.filter_args[0].compile()
    assert 73 in compiled.params.values()
    assert query.order_by_args


def test_inventory_dto_matches_canonical_claim_metadata_contract():
    record = {
        "specification": {
            "identity": {
                "claim_id": 501,
                "claim_number": 1007,
                "version_number": 2,
                "root_claim_id": None,
                "parent_claim_id": None,
                "version_relationship": "ROOT",
            },
            "claim_type": "RISK",
            "name": "Risk inventory claim",
            "purpose": "Purpose",
            "institutional_question": "Institutional question",
            "decision_context": {"decision_owner": "committee"},
        },
        "lifecycle": {
            "lifecycle": "ACTIVE",
            "visibility": "WORKSPACE",
            "mutable": True,
            "terminal": False,
        },
        "lineage": {
            "claim_hash": "canonical-hash",
            "root_claim_id": 499,
            "parent_claim_id": 498,
            "version_number": 1,
        },
        "effective_at": "2026-11-30T00:00:00+00:00",
        "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 12, 2, tzinfo=timezone.utc),
        "verified_at": datetime(2026, 12, 3, tzinfo=timezone.utc),
        "published_at": None,
        "locked_at": None,
    }
    canonical_claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(
                claim_id=501,
                claim_number=1007,
                version_number=2,
                root_claim_id=None,
                parent_claim_id=None,
                version_relationship="ROOT",
            ),
            claim_type="RISK",
            name="Risk inventory claim",
            purpose="Purpose",
            institutional_question="Institutional question",
            decision_context={"decision_owner": "committee"},
        ),
        lifecycle=SimpleNamespace(
            lifecycle="ACTIVE",
            visibility="WORKSPACE",
            mutable=True,
            terminal=False,
        ),
        lineage=SimpleNamespace(
            claim_hash="canonical-hash",
            root_claim_id=499,
            parent_claim_id=498,
            version_number=1,
        ),
        effective_at="2026-11-30T00:00:00+00:00",
        created_at=record["created_at"],
        updated_at=record["updated_at"],
        verified_at=record["verified_at"],
        published_at=None,
        locked_at=None,
    )

    assert _claim_metadata(record) == _claim_metadata(canonical_claim)


def test_service_prefers_inventory_projection_and_releases_read_connection():
    expected = ({"specification": {"identity": {"claim_id": 7, "version_number": 1}}},)

    persistence = MagicMock()
    persistence.list_claim_inventory.return_value = expected

    service = ClaimOperationsService.__new__(ClaimOperationsService)
    service.persistence = persistence
    service._release_read_connection = MagicMock()

    result = service.list_claim_inventory(workspace_id=19)

    assert result == expected
    persistence.list_claim_inventory.assert_called_once_with(workspace_id=19)
    persistence.list_claims.assert_not_called()
    service._release_read_connection.assert_called_once()


def test_service_falls_back_for_older_persistence_adapters():
    legacy_claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(
                workspace_id=19,
                claim_id=7,
                version_number=1,
            )
        )
    )
    persistence = MagicMock(spec=["list_claims", "release_read_connection"])
    persistence.list_claims.return_value = (legacy_claim,)

    service = ClaimOperationsService.__new__(ClaimOperationsService)
    service.persistence = persistence
    service.claim_cache = MagicMock()
    service._release_read_connection = MagicMock()

    result = service.list_claim_inventory(workspace_id=19)

    assert result == (legacy_claim,)
    persistence.list_claims.assert_called_once_with(workspace_id=19)
    service.claim_cache.put.assert_called_once()
    service._release_read_connection.assert_called_once()


def test_workspace_inventory_helper_uses_scoped_projection():
    record = {"specification": {"identity": {"claim_id": 33, "version_number": 1}}}

    class InventoryAdapter:
        def __init__(self):
            self.workspace_ids = []

        def list_claim_inventory(self, *, workspace_id):
            self.workspace_ids.append(workspace_id)
            return (record,)

        def list_claims(self, *, workspace_id):
            raise AssertionError("Full canonical hydration must not be used.")

    adapter = InventoryAdapter()
    result = load_workspace_claim_inventory(workspace_id=27, ucs=adapter)

    assert result == (record,)
    assert adapter.workspace_ids == [27]


def test_workspace_inventory_helper_preserves_legacy_adapter_fallback():
    record = {"legacy": "claim"}

    class LegacyAdapter:
        def list_claims(self, *, workspace_id):
            assert workspace_id == 31
            return (record,)

    assert load_workspace_claim_inventory(
        workspace_id=31,
        ucs=LegacyAdapter(),
    ) == (record,)


def test_inventory_dto_preserves_overview_authority_state():
    row = _inventory_row()
    # The projection record shape is asserted directly: the Overview resolver
    # reads specification.authority_model.status for dependency monitoring.
    inventory = {
        "specification": {
            "identity": {"claim_id": row[0], "version_number": row[2]},
            "claim_type": row[3],
            "authority_model": {"status": row[26]},
        },
        "lifecycle": {"lifecycle": row[10]},
    }

    state = _dependency_state(claim=inventory, projection=None)

    assert state["authority_state"] == "AUTHORIZED"
    assert state["snapshot_state"] == "UNRESOLVED"
