from __future__ import annotations

import pytest

from app.services.artifact_integrity_v2.database import (
    ArtifactIntegrityDatabaseUnavailable,
    _verify_connection_role,
    validate_artifact_integrity_database_url,
)


APPROVED_HOST = "ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech"
PRODUCTION_HOST = "ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech"
PRODUCTION_BRANCH_ID = "br-wandering-sky-alilqrvr"
PRODUCTION_URL = (
    "postgresql+psycopg://ttl_app_runtime:production-secret@"
    f"{PRODUCTION_HOST}/neondb?sslmode=require"
)
ACCEPTANCE_URL = (
    "postgresql+psycopg://ttl_app_runtime:acceptance-secret@"
    f"{APPROVED_HOST}/neondb?sslmode=require"
)

_PRODUCTION_MARKERS = {
    "TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION": "1",
    "TTL_DATABASE_SERVICE": "api",
    "TTL_DATABASE_TARGET": "production",
    "TTL_EXPECTED_NEON_HOST": PRODUCTION_HOST,
    "TTL_EXPECTED_DATABASE_NAME": "neondb",
    "TTL_EXPECTED_DATABASE_ROLE": "ttl_app_runtime",
}


def _validate(url: str = ACCEPTANCE_URL, **overrides):
    values = {
        "target_name": "notifications_acceptance",
        "expected_host": APPROVED_HOST,
        "expected_database": "neondb",
        "expected_role": "ttl_app_runtime",
        "production_url": PRODUCTION_URL,
    }
    values.update(overrides)
    return validate_artifact_integrity_database_url(url, **values)


def _set_production_markers(monkeypatch):
    for name, value in _PRODUCTION_MARKERS.items():
        monkeypatch.setenv(name, value)


def test_only_approved_notifications_acceptance_target_is_accepted():
    url = _validate()
    assert url.host == APPROVED_HOST
    assert url.database == "neondb"
    assert url.username == "ttl_app_runtime"
    assert url.drivername == "postgresql+psycopg"


def test_production_colocation_is_accepted_with_explicit_markers_on_hosted_runtime(monkeypatch):
    _set_production_markers(monkeypatch)
    url = _validate(
        PRODUCTION_URL,
        target_name="production",
        expected_host=PRODUCTION_HOST,
    )
    assert url.host == PRODUCTION_HOST
    assert url.database == "neondb"
    assert url.username == "ttl_app_runtime"
    assert url.drivername == "postgresql+psycopg"


@pytest.mark.parametrize("missing_marker", tuple(_PRODUCTION_MARKERS))
def test_production_colocation_rejects_missing_or_incomplete_markers(monkeypatch, missing_marker):
    _set_production_markers(monkeypatch)
    monkeypatch.delenv(missing_marker)
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable):
        _validate(
            PRODUCTION_URL,
            target_name="production",
            expected_host=PRODUCTION_HOST,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"target_name": "d5_acceptance"},
        {"expected_host": "other.neon.tech"},
        {"expected_database": "production"},
        {"expected_role": "neondb_owner"},
    ],
)
def test_target_metadata_mismatch_fails_closed(monkeypatch, overrides):
    monkeypatch.delenv("TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION", raising=False)
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable):
        _validate(**overrides)


def test_production_target_rejects_a_different_branch_database_or_role(monkeypatch):
    _set_production_markers(monkeypatch)
    invalid_urls = [
        PRODUCTION_URL.replace(PRODUCTION_HOST, APPROVED_HOST),
        PRODUCTION_URL.replace("/neondb", "/anotherdb"),
        PRODUCTION_URL.replace("ttl_app_runtime", "neondb_owner"),
    ]
    for invalid in invalid_urls:
        with pytest.raises(ArtifactIntegrityDatabaseUnavailable):
            _validate(
                invalid,
                target_name="production",
                expected_host=PRODUCTION_HOST,
            )


def test_url_cannot_select_a_different_branch_or_database():
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable, match="URL_TARGET_MISMATCH"):
        _validate(ACCEPTANCE_URL.replace("neondb", "production", 1))


def test_url_cannot_select_a_different_runtime_role():
    invalid = ACCEPTANCE_URL.replace("ttl_app_runtime", "neondb_owner", 1)
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable, match="URL_ROLE_MISMATCH"):
        _validate(invalid)


def test_artifact_integrity_url_must_not_alias_production():
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable, match="MUST_NOT_ALIAS_PRODUCTION"):
        _validate(production_url=ACCEPTANCE_URL)


def test_artifact_integrity_url_detects_pooled_and_direct_endpoint_aliases():
    pooled_production_url = ACCEPTANCE_URL.replace(
        APPROVED_HOST,
        "ep-misty-base-al1g71ux-pooler.c-3.eu-central-1.aws.neon.tech",
    )
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable, match="MUST_NOT_ALIAS_PRODUCTION"):
        _validate(production_url=pooled_production_url)


def test_invalid_or_non_postgresql_url_is_rejected_without_echoing_secrets():
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable):
        _validate("not-a-database-url")
    with pytest.raises(ArtifactIntegrityDatabaseUnavailable, match="MUST_BE_POSTGRESQL"):
        _validate("sqlite:///tmp/local.db")


class _FakeCursor:
    def __init__(self, row):
        self.row = row
        self.statement = None

    def execute(self, statement):
        self.statement = statement

    def fetchone(self):
        return self.row

    def close(self):
        pass


class _FakeDBAPIConnection:
    def __init__(self, row):
        self.cursor_value = _FakeCursor(row)
        self.rolled_back = False

    def cursor(self):
        return self.cursor_value

    def rollback(self):
        self.rolled_back = True


def test_live_connection_accepts_only_runtime_role_without_elevation_or_owner_membership():
    connection = _FakeDBAPIConnection(
        ("neondb", "ttl_app_runtime", "ttl_app_runtime", False, False, False, PRODUCTION_BRANCH_ID)
    )
    _verify_connection_role(
        connection,
        None,
        expected_role="ttl_app_runtime",
        expected_database="neondb",
        expected_branch_id=PRODUCTION_BRANCH_ID,
    )
    assert connection.rolled_back is True
    assert "pg_has_role" in connection.cursor_value.statement
    assert "neon.branch_id" in connection.cursor_value.statement


@pytest.mark.parametrize(
    "row,error_code",
    [
        (("neondb", "ttl_app_runtime", "ttl_app_runtime", True, False, False, PRODUCTION_BRANCH_ID), "RUNTIME_ROLE_ELEVATED"),
        (("neondb", "ttl_app_runtime", "ttl_app_runtime", False, True, False, PRODUCTION_BRANCH_ID), "RUNTIME_ROLE_ELEVATED"),
        (("neondb", "ttl_app_runtime", "ttl_app_runtime", False, False, True, PRODUCTION_BRANCH_ID), "OWNER_MEMBERSHIP"),
        (("wrongdb", "ttl_app_runtime", "ttl_app_runtime", False, False, False, PRODUCTION_BRANCH_ID), "DATABASE_MISMATCH"),
        (("neondb", "wrong_role", "ttl_app_runtime", False, False, False, PRODUCTION_BRANCH_ID), "ROLE_MISMATCH"),
        (("neondb", "ttl_app_runtime", "wrong_role", False, False, False, PRODUCTION_BRANCH_ID), "ROLE_MISMATCH"),
        (("neondb", "ttl_app_runtime", "ttl_app_runtime", False, False, False, "br-wrong"), "BRANCH_MISMATCH"),
    ],
)
def test_live_connection_rejects_wrong_database_branch_role_and_role_elevation(row, error_code):
    connection = _FakeDBAPIConnection(row)
    with pytest.raises(RuntimeError, match=error_code):
        _verify_connection_role(
            connection,
            None,
            expected_role="ttl_app_runtime",
            expected_database="neondb",
            expected_branch_id=PRODUCTION_BRANCH_ID,
        )
    assert connection.rolled_back is True
