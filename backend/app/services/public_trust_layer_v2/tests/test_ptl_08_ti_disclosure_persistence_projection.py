from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.services.claim_operations_v2.claim_service import (
    ClaimOperationsService,
    SQLAlchemyUCSApplicationPersistence,
)


class _FakeQuery:
    def __init__(self, columns, values):
        self.columns = tuple(columns)
        self.values = values
        self.filter_expressions = ()

    def filter(self, *expressions):
        self.filter_expressions = expressions
        return self

    def first(self):
        return tuple(self.values.get(getattr(column, "key", "")) for column in self.columns)


class _FakeDB:
    def __init__(self, values):
        self.values = values
        self.columns = ()
        self.query_object = None

    def query(self, *columns):
        self.columns = tuple(columns)
        self.query_object = _FakeQuery(columns, self.values)
        return self.query_object


def _values():
    return {
        "ptl_snapshot_id": "snapshot-41-v3",
        "ptl_snapshot_generated_at": datetime(2026, 11, 20, tzinfo=timezone.utc),
        "ptl_projection_version": 13,
        "ptl_snapshot_revision_id": "revision-41-v3",
        "ptl_snapshot_source_relation": "REVISION",
        "ptl_snapshot_provenance_status": "CURRENT_HASH_MATCH",
        "ptl_snapshot_is_current": True,
        "ptl_snapshot_source_claim_hash": "a" * 64,
        "ptl_ti_canonical_owner": "TRUST_INTELLIGENCE",
        "ptl_ti_canonical_state_id": "canonical-state-opaque",
        "ptl_ti_canonical_methodology_version": "TI-STATE-V2",
        "ptl_ti_canonical_snapshot_contract_version": "TI-SNAPSHOT-V2",
        "ptl_ti_canonical_current_state": "ESTABLISHED",
        "ptl_ti_canonical_confidence": "HIGH",
        "ptl_ti_canonical_stability": "STABLE",
        "ptl_ti_canonical_trend": "NOT_ESTABLISHED",
        "ptl_ti_canonical_historical_state": "LIMITED",
        "ptl_ti_canonical_temporal_context": {"current_state": "CURRENT"},
        "ptl_ti_canonical_diligence_delta": None,
        "ptl_ti_canonical_limitations": [],
        "ptl_ti_canonical_coverage": {"required": 11, "selected": 11},
        "ptl_ti_canonical_pillar_states": [{"pillar": "FINANCIAL", "pillar_posture": "ESTABLISHED"}],
        "ptl_ti_canonical_basis": "CANONICAL_STATE_BASIS",
        "ptl_ti_canonical_readiness_state": "READY",
        "ptl_ti_canonical_readiness_limitations": [],
        "ptl_ti_trust_current_trust_state": "ESTABLISHED",
        "ptl_ti_trust_diligence_delta": {"status": "STATE_CHANGED"},
        "ptl_ti_trust_temporal_context": None,
        "ptl_ti_engine_workspace_id": 7,
        "ptl_ti_engine_claim_id": 41,
        "ptl_ti_engine_version_number": 3,
        "ptl_ti_engine_historical_states": [{
            "current_trust_state": "LIMITED",
            "snapshot_generated_at": "2026-11-18T08:00:00+00:00",
            "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
        }],
        "ptl_ti_subdomain_ti04_coverage": {"coverage_state": "ATTENTION_REQUIRED", "required": 11},
        "ptl_ti_subdomain_ti04_executive_coverage": {"state": "ATTENTION_REQUIRED"},
        "ptl_ti_elite_methodology_version": "TI-ELITE-V2",
    }


def test_ptl_disclosure_reader_selects_only_the_required_exact_claim_projection():
    fake_db = _FakeDB(_values())
    persistence = object.__new__(SQLAlchemyUCSApplicationPersistence)
    persistence.db = fake_db

    result = persistence.get_trust_intelligence_disclosure_projection(
        workspace_id=7, claim_id=41, version_number=3
    )

    ti = result["trust_intelligence"]
    assert result["composite_snapshot_id"] == "snapshot-41-v3"
    assert result["projection_version"] == 13
    assert result["canonical_snapshot"] == {
        "snapshot_revision_id": "revision-41-v3",
        "source_relation": "REVISION",
        "provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
    }
    assert ti["current_trust_state"] == "ESTABLISHED"
    assert ti["canonical_state"]["state_id"] == "canonical-state-opaque"
    assert ti["canonical_state"]["readiness"] == {"state": "READY", "limitations": []}
    assert ti["engine_metadata"]["workspace_id"] == 7
    assert ti["engine_metadata"]["claim_id"] == 41
    assert ti["engine_metadata"]["version_number"] == 3
    assert len(ti["engine_metadata"]["historical_states"]) == 1
    assert ti["subdomains"]["TI-04"]["coverage"]["coverage_state"] == "ATTENTION_REQUIRED"
    assert ti["subdomains"]["TI-04"]["executive"]["coverage"]["state"] == "ATTENTION_REQUIRED"
    assert ti["elite_analytics"]["methodology_version"] == "TI-ELITE-V2"
    assert "graphs" not in ti
    assert "trust_pillar_matrix" not in repr(ti)

    statement = select(*fake_db.columns).where(*fake_db.query_object.filter_expressions)
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)

    # The TI-04 JSONB paths must index a grouped CASE result. Without the
    # explicit JSONB CAST, PostgreSQL receives the invalid token sequence END[.
    assert "AS JSONB))[" in sql
    assert "END[" not in sql
    assert "trust_pillar_matrix" not in sql
    assert "trust_driver_graph" not in sql
    assert "trust_composition_graph" not in sql
    assert "ucs_claim_snapshot_available.workspace_id" in sql
    assert "ucs_claim_snapshot_available.claim_id" in sql
    assert "ucs_claim_snapshot_available.version_number" in sql
    assert "ucs_claim_snapshot_revisions" in sql
    assert "ucs_claim_snapshots" in sql
    assert len(fake_db.columns) < 40


def test_claim_operations_disclosure_loader_releases_read_connection():
    class Persistence:
        def __init__(self):
            self.releases = 0
            self.calls = []

        def get_trust_intelligence_disclosure_projection(self, **kwargs):
            self.calls.append(kwargs)
            return {"trust_intelligence": {"canonical_state": {"state_id": "state-1"}}}

        def release_read_connection(self):
            self.releases += 1

    persistence = Persistence()
    service = object.__new__(ClaimOperationsService)
    service.persistence = persistence

    result = service.load_materialized_trust_intelligence_disclosure(
        workspace_id=7, claim_id=41, version_number=3
    )

    assert result["trust_intelligence"]["canonical_state"]["state_id"] == "state-1"
    assert persistence.calls == [{"workspace_id": 7, "claim_id": 41, "version_number": 3}]
    assert persistence.releases == 1


def test_claim_operations_disclosure_loader_releases_read_connection_after_failure():
    class Persistence:
        def __init__(self):
            self.releases = 0

        def get_trust_intelligence_disclosure_projection(self, **kwargs):
            raise RuntimeError("read failure")

        def release_read_connection(self):
            self.releases += 1

    persistence = Persistence()
    service = object.__new__(ClaimOperationsService)
    service.persistence = persistence

    import pytest
    with pytest.raises(RuntimeError, match="read failure"):
        service.load_materialized_trust_intelligence_disclosure(
            workspace_id=7, claim_id=41, version_number=3
        )
    assert persistence.releases == 1
