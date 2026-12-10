from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.services.public_trust_layer_v2.services import artifact_service
from app.services.public_trust_layer_v2.services import historical_profile_intelligence_service
from app.services.temporal_trust_v2 import TemporalTrustService


def _sqlite_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    return engine, Session(engine)


def test_optional_domain_unavailability_is_recorded_and_outer_session_remains_usable(monkeypatch):
    engine, db = _sqlite_session()
    try:
        def unavailable(**kwargs):
            raise artifact_service.PTLEvidenceSourceUnavailable("canonical source unavailable")

        monkeypatch.setattr(artifact_service, "get_public_claim_evidence_transparency", unavailable)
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

        context = {"claim_id": 41, "version_number": 3}
        artifact_service._load_enrichment(
            db, ucs=object(), workspace_id=7, context=context
        )

        assert context["evidence_transparency"]["status"] == "SOURCE_UNAVAILABLE"
        assert context["evidence_transparency"]["failure_category"] == "PTLEvidenceSourceUnavailable"
        assert context["trust_intelligence"]["status"] == "AVAILABLE"
        assert context["historical"]["status"] == "AVAILABLE"
        assert db.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        db.close()
        engine.dispose()


def test_database_error_in_optional_enrichment_is_rolled_back_to_savepoint_and_propagated(monkeypatch):
    engine, db = _sqlite_session()
    try:
        def database_failure(**kwargs):
            db.execute(text("SELECT * FROM ttl_test_missing_table"))

        monkeypatch.setattr(
            artifact_service, "get_public_claim_evidence_transparency", database_failure
        )
        with pytest.raises(OperationalError, match="ttl_test_missing_table"):
            artifact_service._load_enrichment(
                db,
                ucs=object(),
                workspace_id=7,
                context={"claim_id": 41, "version_number": 3},
            )

        # A database failure inside the nested transaction must not poison the
        # caller's outer transaction after SQLAlchemy rolls back the savepoint.
        assert db.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        db.close()
        engine.dispose()


def test_temporal_event_projection_does_not_suppress_database_errors(monkeypatch):
    engine, db = _sqlite_session()
    try:
        def database_failure(self, **kwargs):
            db.execute(text("SELECT * FROM ttl_test_missing_temporal_table"))

        monkeypatch.setattr(
            TemporalTrustService, "list_trust_intelligence_events", database_failure
        )

        with pytest.raises(OperationalError, match="ttl_test_missing_temporal_table"):
            historical_profile_intelligence_service._project_temporal_events(
                db, workspace_id=7, claim_id=41, version_number=3
            )
    finally:
        db.close()
        engine.dispose()


def test_ti_overview_read_release_boundary_is_not_wrapped_in_savepoint(monkeypatch):
    engine, db = _sqlite_session()
    try:
        calls = []

        def evidence(**kwargs):
            calls.append("evidence_transparency")
            return {"status": "AVAILABLE", "authority": "EVIDENCE_REGISTRY"}

        def trust_intelligence(**kwargs):
            calls.append("trust_intelligence")
            # Mirrors ClaimOperationsService.load_materialized_trust_intelligence_overview:
            # its persistence read boundary intentionally rolls back the read transaction.
            db.rollback()
            # The real PTL disclosure service performs an ORM lazy load after this
            # call (claim_number/name). That reload must work outside a nested context.
            assert db.execute(text("SELECT 1")).scalar_one() == 1
            return {"status": "AVAILABLE", "authority": "TRUST_INTELLIGENCE"}

        def historical(**kwargs):
            calls.append("historical")
            return {"status": "AVAILABLE", "authority": "TEMPORAL_TRUST"}

        monkeypatch.setattr(artifact_service, "get_public_claim_evidence_transparency", evidence)
        monkeypatch.setattr(
            artifact_service,
            "get_public_claim_trust_intelligence_disclosure",
            trust_intelligence,
        )
        monkeypatch.setattr(
            artifact_service,
            "get_public_claim_historical_profile_intelligence",
            historical,
        )

        context = {"claim_id": 41, "version_number": 3}
        artifact_service._load_enrichment(
            db, ucs=object(), workspace_id=7, context=context
        )

        assert calls == ["evidence_transparency", "trust_intelligence", "historical"]
        assert context["evidence_transparency"]["status"] == "AVAILABLE"
        assert context["trust_intelligence"]["status"] == "AVAILABLE"
        assert context["historical"]["status"] == "AVAILABLE"
        assert db.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        db.close()
        engine.dispose()

