from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import Base
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalProfileModel,
    IECSourceNodeModel,
    IECInstitutionalSystemConnectionModel,
)
from app.services.institutional_evidence_connectivity.institutional_system_repository import (
    IECInstitutionalSystemRepository,
)

WORKSPACE_ID = 941001
PROFILE_ID = "profile-readiness-regression"
SOURCE_NODE_ID = "source-readiness-regression"
CONNECTION_ID = "connection-readiness-regression"
PSC_ID = "psc-readiness-regression"


@pytest.fixture
def repository():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [
        IECInstitutionalProfileModel.__table__,
        IECSourceNodeModel.__table__,
        IECInstitutionalSystemConnectionModel.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=tables)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    try:
        with sessions() as db:
            db.add(
                IECInstitutionalProfileModel(
                    institutional_profile_id=PROFILE_ID,
                    workspace_id=WORKSPACE_ID,
                    legal_name="Synthetic Regression Institution",
                    institution_type="FUND",
                )
            )
            db.commit()

            db.add(
                IECSourceNodeModel(
                    source_node_id=SOURCE_NODE_ID,
                    workspace_id=WORKSPACE_ID,
                    institutional_profile_id=PROFILE_ID,
                    psc_id=PSC_ID,
                    source_label="Synthetic Readiness Source",
                    source_category="TRADING",
                    connection_id=CONNECTION_ID,
                )
            )
            db.commit()

        repo = IECInstitutionalSystemRepository(session_factory=sessions)
        initial_test_at = datetime(
            2026, 10, 14, 17, 0, tzinfo=timezone.utc
        )

        repo.create(
            {
                "system_connection_id": CONNECTION_ID,
                "workspace_id": WORKSPACE_ID,
                "institutional_profile_id": PROFILE_ID,
                "source_node_id": SOURCE_NODE_ID,
                "psc_id": PSC_ID,
                "system_key": "synthetic-readiness-regression",
                "system_name": "Synthetic Readiness Source",
                "vendor_name": "TTL Regression Fixture",
                "source_role": "TRADING_PLATFORM",
                "environment": "TEST",
                "base_url": "http://127.0.0.1:8877",
                "state": "HEALTHY",
                "last_test_at": initial_test_at,
                "last_http_status": 200,
                "last_error_code": None,
            }
        )

        yield repo
    finally:
        engine.dispose()


def _discover(repository):
    discovered_at = datetime(
        2026, 10, 14, 18, 0, tzinfo=timezone.utc
    )
    result = repository.update_discovery(
        WORKSPACE_ID,
        PROFILE_ID,
        CONNECTION_ID,
        capabilities={
            "contract": "TTL_INSTITUTIONAL_SOURCE_API",
            "version": "1.1",
            "evidence_families": ["TRADING"],
        },
        schema_version="1.1",
        discovered_at=discovered_at,
    )
    assert result is not None
    assert result["state"] == "CAPABILITIES_DISCOVERED"
    assert result["last_discovery_at"] is not None
    return discovered_at


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@pytest.mark.parametrize(
    "requested_state",
    ["CAPABILITIES_DISCOVERED", "HEALTHY"],
)
def test_discovery_then_successful_health_test_preserves_persisted_readiness(
    repository, requested_state
):
    discovered_at = _discover(repository)
    tested_at = discovered_at + timedelta(seconds=4)

    updated = repository.update_health(
        WORKSPACE_ID,
        PROFILE_ID,
        CONNECTION_ID,
        state=requested_state,
        tested_at=tested_at,
        http_status=200,
        error_code=None,
    )

    assert updated is not None

    # Re-read in a fresh repository session, just as the acquisition route does.
    persisted = repository.get_model(
        WORKSPACE_ID, PROFILE_ID, CONNECTION_ID
    )

    assert persisted is not None
    assert str(persisted.state or "").upper() == "CAPABILITIES_DISCOVERED"
    assert persisted.last_discovery_at is not None
    assert _as_utc(persisted.last_discovery_at) == discovered_at
    assert _as_utc(persisted.last_test_at) == tested_at
    assert persisted.last_http_status == 200
    assert persisted.last_error_code is None

    # Match the acquisition endpoint's current readiness predicate exactly.
    assert (
        str(persisted.state or "").upper() == "CAPABILITIES_DISCOVERED"
        and persisted.last_discovery_at is not None
    )


def test_failed_health_test_does_not_leave_connection_ready(repository):
    discovered_at = _discover(repository)

    updated = repository.update_health(
        WORKSPACE_ID,
        PROFILE_ID,
        CONNECTION_ID,
        state="DEGRADED",
        tested_at=discovered_at + timedelta(seconds=4),
        http_status=503,
        error_code="HTTP_ERROR",
    )

    assert updated is not None

    persisted = repository.get_model(
        WORKSPACE_ID, PROFILE_ID, CONNECTION_ID
    )

    assert persisted is not None
    assert persisted.state == "DEGRADED"
    assert persisted.last_discovery_at is not None
    assert persisted.last_http_status == 503
    assert persisted.last_error_code == "HTTP_ERROR"

    # Discovery metadata alone must not bypass the state guard.
    assert not (
        str(persisted.state or "").upper() == "CAPABILITIES_DISCOVERED"
        and persisted.last_discovery_at is not None
    )