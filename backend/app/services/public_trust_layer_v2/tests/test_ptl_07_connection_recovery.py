from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.services.public_trust_layer_v2.services import artifact_service


def _session():
    engine = create_engine("sqlite://")
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    return engine, db


def _install_available_projection_mocks(monkeypatch):
    monkeypatch.setattr(
        artifact_service,
        "get_public_claim_trust_intelligence_disclosure",
        lambda **kwargs: {"status": "AVAILABLE", "authority": "TRUST_INTELLIGENCE"},
    )
    monkeypatch.setattr(
        artifact_service,
        "get_public_claim_historical_profile_intelligence",
        lambda **kwargs: {"status": "AVAILABLE", "authority": "TEMPORAL_TRUST"},
    )


def _disconnect_error(*, invalidated=True):
    return OperationalError(
        "SELECT 1",
        {},
        RuntimeError("consuming input failed: SSL connection has been closed unexpectedly"),
        connection_invalidated=invalidated,
    )


def test_invalidated_evidence_read_connection_is_retried_once_and_session_recovers(monkeypatch):
    engine, db = _session()
    try:
        _install_available_projection_mocks(monkeypatch)
        calls = {"count": 0}

        def flaky_evidence(*, db, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise _disconnect_error(invalidated=True)
            return {"status": "AVAILABLE", "authority": "CANONICAL_EVIDENCE_REGISTRY"}

        monkeypatch.setattr(artifact_service, "get_public_claim_evidence_transparency", flaky_evidence)
        db.info["ptl_retry_test_context"] = "preserved"

        context = {"claim_id": 61, "version_number": 1}
        artifact_service._load_enrichment(db, ucs=object(), workspace_id=1, context=context)

        assert calls["count"] == 2
        assert context["evidence_transparency"]["status"] == "AVAILABLE"
        assert context["trust_intelligence"]["status"] == "AVAILABLE"
        assert context["historical"]["status"] == "AVAILABLE"
        assert db.info["ptl_retry_test_context"] == "preserved"
        assert db.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        db.close()
        engine.dispose()


def test_non_disconnect_operational_error_is_not_retried(monkeypatch):
    engine, db = _session()
    try:
        _install_available_projection_mocks(monkeypatch)
        calls = {"count": 0}

        def deterministic_failure(*, db, **kwargs):
            calls["count"] += 1
            raise _disconnect_error(invalidated=False)

        monkeypatch.setattr(artifact_service, "get_public_claim_evidence_transparency", deterministic_failure)
        context = {"claim_id": 61, "version_number": 1}

        try:
            artifact_service._load_enrichment(db, ucs=object(), workspace_id=1, context=context)
        except OperationalError as exc:
            assert exc.connection_invalidated is False
        else:
            raise AssertionError("Expected the non-disconnect OperationalError to propagate")

        assert calls["count"] == 1
    finally:
        db.close()
        engine.dispose()


def test_disconnected_read_exhausts_exactly_one_retry(monkeypatch):
    engine, db = _session()
    try:
        _install_available_projection_mocks(monkeypatch)
        calls = {"count": 0}

        def persistent_disconnect(*, db, **kwargs):
            calls["count"] += 1
            raise _disconnect_error(invalidated=True)

        monkeypatch.setattr(artifact_service, "get_public_claim_evidence_transparency", persistent_disconnect)
        context = {"claim_id": 61, "version_number": 1}

        try:
            artifact_service._load_enrichment(db, ucs=object(), workspace_id=1, context=context)
        except OperationalError:
            pass
        else:
            raise AssertionError("Expected the second disconnected attempt to propagate")

        assert calls["count"] == 2
    finally:
        db.close()
        engine.dispose()