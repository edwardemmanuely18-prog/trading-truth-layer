from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2.claim_service import (
    ClaimOperationsService,
    ClaimType,
    SQLAlchemyUCSApplicationPersistence,
)


def test_latest_claim_identity_reads_only_identity_columns_and_releases_connection():
    session = MagicMock()
    query = session.query.return_value
    filtered = query.filter.return_value
    ordered = filtered.order_by.return_value
    ordered.first.return_value = (61, 1)

    persistence = SQLAlchemyUCSApplicationPersistence(session)
    persistence._query_first_with_retry = lambda factory, *, label: factory().first()
    release = MagicMock()
    persistence.release_read_connection = release

    result = persistence.get_latest_claim_identity_for_type(
        workspace_id=7,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
    )

    assert result == (61, 1)
    session.query.assert_called_once_with(UCSClaim.id, UCSClaim.version_number)
    query.filter.assert_called_once()
    filter_sql = tuple(str(item).lower() for item in query.filter.call_args.args)
    assert any("workspace_id" in item for item in filter_sql)
    assert any("claim_type" in item for item in filter_sql)
    filtered.order_by.assert_called_once()
    order_sql = tuple(str(item).upper() for item in filtered.order_by.call_args.args)
    assert any("VERSION_NUMBER DESC" in item for item in order_sql)
    assert any("ID DESC" in item for item in order_sql)
    query.order_by.assert_not_called()
    release.assert_called_once()


def test_latest_claim_identity_returns_none_when_workspace_has_no_claim_of_type():
    session = MagicMock()
    session.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

    persistence = SQLAlchemyUCSApplicationPersistence(session)
    persistence._query_first_with_retry = lambda factory, *, label: factory().first()
    persistence.release_read_connection = MagicMock()

    assert persistence.get_latest_claim_identity_for_type(
        workspace_id=7,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
    ) is None
    persistence.release_read_connection.assert_called_once()


def test_latest_claim_identity_rejects_non_positive_workspace():
    persistence = SQLAlchemyUCSApplicationPersistence(MagicMock())
    with pytest.raises(ValueError, match="workspace_id must be positive"):
        persistence.get_latest_claim_identity_for_type(
            workspace_id=0,
            claim_type=ClaimType.TRUST_INTELLIGENCE,
        )


def test_service_uses_identity_only_persistence_reader():
    persistence = MagicMock()
    persistence.get_latest_claim_identity_for_type.return_value = (61, 1)
    service = ClaimOperationsService.__new__(ClaimOperationsService)
    service.persistence = persistence

    result = service.load_latest_claim_identity_for_type(
        workspace_id=7,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
    )

    assert result == (61, 1)
    persistence.get_latest_claim_identity_for_type.assert_called_once_with(
        workspace_id=7,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
    )
    persistence.list_claims_for_types.assert_not_called()


def test_service_retains_compatibility_fallback_for_older_adapters():
    claim = MagicMock()
    claim.specification.identity.version_number = 4
    claim.specification.identity.claim_id = 92

    persistence = MagicMock(spec=[])
    service = ClaimOperationsService.__new__(ClaimOperationsService)
    service.persistence = persistence
    service.list_claims_for_types = MagicMock(return_value=(claim,))

    result = service.load_latest_claim_identity_for_type(
        workspace_id=7,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
    )

    assert result == (92, 4)
    service.list_claims_for_types.assert_called_once_with(
        workspace_id=7,
        claim_types=(ClaimType.TRUST_INTELLIGENCE,),
    )
