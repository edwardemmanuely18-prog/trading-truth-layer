"""Regression coverage for the 13-finding Institutional State upgrade.

These tests exercise Trust Intelligence's existing canonical owners. They do not
calculate state, confidence, readiness, trend, stability or temporal materiality
in the test layer; they validate the read contracts and provenance boundaries.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from app.services.temporal_trust_v2.service import TemporalTrustService
from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector
from app.services.trust_intelligence_v2.institutional_state import (
    _classification_dictionary,
    _comparison_payload,
    _confidence_dimension_details,
    _readiness_context,
)
from app.services.trust_intelligence_v2.service import TrustIntelligenceService


def _confidence_state():
    return SimpleNamespace(
        methodology_version="TI-ELITE-V2-STATE-1.0",
        confidence_dimensions={
            "evidence_availability": 1.0,
            "verification_availability": 1.0,
            "freshness": 1.0,
            "cross_pillar_completeness": 1.0,
            "dependency_health": 1.0,
            "_determination_trace": {
                "rule_id": "CANONICAL_TI_CONFIDENCE_SELECTION",
                "rule_version": "1.0",
                "inputs": {
                    "required": 11,
                    "selected": 11,
                    "verification_available": 11,
                    "current": 11,
                    "healthy_dependency_count": 11,
                },
            },
        },
    )


def test_classification_dictionary_exposes_only_canonical_dimensions_and_owned_rules():
    dictionary = _classification_dictionary(
        _confidence_state(),
        {"rule_id": "CANONICAL_TI_CONFIDENCE_SELECTION", "rule_version": "1.0"},
    )
    dimensions = {item["key"]: item for item in dictionary["dimensions"]}

    assert set(dimensions) == {"institutional_state", "confidence", "readiness", "stability", "trend"}
    assert dimensions["institutional_state"]["rule_version"] == "1.0"
    assert dimensions["confidence"]["rule_version"] == "1.0"
    assert dimensions["readiness"]["version_status"] == "NOT_SEPARATELY_VERSIONED"
    assert {item["value"] for item in dimensions["institutional_state"]["entries"]} == {
        "INSUFFICIENT", "LIMITED", "DEVELOPING", "ESTABLISHED", "SUPPORTED", "NOT_ESTABLISHED"
    }
    assert "No frontend vocabulary" not in dictionary["source"]


def test_confidence_availability_dimensions_expose_numerator_denominator_and_scope_meaning():
    details = _confidence_dimension_details(_confidence_state())

    assert len(details) == 5
    for key, detail in details.items():
        assert detail["numerator"] == 11, key
        assert detail["denominator"] == 11, key
        assert detail["owner"] == "TRUST_INTELLIGENCE"
        assert "not" in detail["meaning"].lower() or "availability" in detail["meaning"].lower()


def test_state_comparison_requires_canonical_timestamp_basis_and_matching_methodology():
    state = SimpleNamespace(
        stability="STABLE",
        current_state="LIMITED",
        methodology_version="TI-ELITE-V2-STATE-1.0",
    )
    snapshot = SimpleNamespace(generated_at="2026-11-07T10:00:00+00:00")
    delta = {}
    valid_temporal = {
        "prior_state": "LIMITED",
        "prior_generated_at": "2026-11-06T10:00:00+00:00",
        "prior_timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
        "prior_methodology_version": "TI-ELITE-V2-STATE-1.0",
    }

    valid = _comparison_payload(state, snapshot, delta, valid_temporal)
    assert valid["comparison_status"] == "ESTABLISHED"
    assert valid["state"] == "NO_STATE_CHANGE_OBSERVED"

    generated_basis = dict(valid_temporal, prior_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT")
    valid_generated = _comparison_payload(state, snapshot, delta, generated_basis)
    assert valid_generated["comparison_status"] == "ESTABLISHED"

    ledger_only = dict(valid_temporal, prior_timestamp_basis="TEMPORAL_TRUST_LEDGER_RECORDED_AT")
    rejected = _comparison_payload(state, snapshot, delta, ledger_only)
    assert rejected["comparison_status"] == "NOT_ESTABLISHED"
    assert rejected["state"] == "NOT_ESTABLISHED"

    mismatched_method = dict(valid_temporal, prior_methodology_version="TI-ELITE-V2-STATE-0.9")
    rejected_method = _comparison_payload(state, snapshot, delta, mismatched_method)
    assert rejected_method["comparison_status"] == "NOT_ESTABLISHED"


def test_temporal_comparison_does_not_use_ledger_recorded_at_as_state_observation_time():
    result = TrustIntelligenceService._temporal_comparison(
        [{
            "current_trust_state": "LIMITED",
            "timestamp": "2026-11-06T10:00:00+00:00",
            "timestamp_basis": "TEMPORAL_TRUST_LEDGER_RECORDED_AT",
            "methodology_version": "TI-ELITE-V2-STATE-1.0",
        }],
        "LIMITED",
        prior_state="LIMITED",
        prior_observed_at="2026-11-06T10:00:00+00:00",
        prior_timestamp_basis="TEMPORAL_TRUST_LEDGER_RECORDED_AT",
        current_observed_at="2026-11-07T10:00:00+00:00",
        current_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT",
        prior_methodology_version="TI-ELITE-V2-STATE-1.0",
        current_methodology_version="TI-ELITE-V2-STATE-1.0",
    )
    assert result["comparison_status"] == "NOT_ESTABLISHED"
    assert result["prior_timestamp_basis"] == "TEMPORAL_TRUST_LEDGER_RECORDED_AT"


def test_readiness_contract_keeps_blockers_limitations_and_unprovided_purpose_separate():
    readiness = SimpleNamespace(
        state="CONDITIONAL",
        basis=("Identity has limited verification posture.",),
        blockers=(),
        limitations=("IDENTITY: limited verification posture",),
    )
    state = SimpleNamespace(
        readiness=readiness,
        current_state="LIMITED",
        methodology_version="TI-ELITE-V2-STATE-1.0",
    )
    snapshot = SimpleNamespace(snapshot_contract_version="TI-ELITE-V2-SNAPSHOT-1.0")
    pillars = (
        {"pillar": "IDENTITY", "posture": "LIMITED", "snapshot_state": "CURRENT"},
        {"pillar": "FINANCIAL", "posture": "DEVELOPING", "snapshot_state": "CURRENT"},
    )

    result = _readiness_context(state, snapshot, pillars)
    assert result["state"] == "CONDITIONAL"
    assert result["inputs"]["hard_blocker_count"] == 0
    assert result["inputs"]["material_limitation_count"] == 1
    assert result["inputs"]["limiting_pillars"] == ("IDENTITY",)
    assert result["purpose_status"] is None
    assert result["purpose_status_basis"] == "NOT_SUPPLIED_BY_CANONICAL_TI_READINESS_CONTRACT"


def test_institutional_graph_keeps_ledger_time_as_audit_metadata_only():
    graph = TIEliteGraphProjector._institutional_trust_state_timeline(
        state=SimpleNamespace(),
        snapshot=SimpleNamespace(
            generated_at="2026-11-07T10:00:00+00:00",
            current_state="LIMITED",
            confidence="MODERATE",
            readiness_state="CONDITIONAL",
            stability="NOT_ESTABLISHED",
            trend="NOT_ESTABLISHED",
            state_id="ti-state-current",
            claim_id=100,
            version_number=1,
            methodology_version="TI-ELITE-V2-STATE-1.0",
        ),
        history=(
            {
                "timestamp": "2026-11-06T10:00:00+00:00",
                "timestamp_basis": "TEMPORAL_TRUST_LEDGER_RECORDED_AT",
                "ledger_recorded_at": "2026-11-06T10:00:00+00:00",
                "current_trust_state": "LIMITED",
                "state_id": "ti-state-prior",
            },
            {
                "timestamp": "2026-11-06T09:00:00+00:00",
                "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
                "ledger_recorded_at": "2026-11-06T09:03:00+00:00",
                "current_trust_state": "DEVELOPING",
                "state_id": "ti-state-prior-valid",
            },
        ),
    )
    points = graph["series"]
    assert points[0]["timestamp"] is None
    assert points[0]["ledger_recorded_at"] == "2026-11-06T10:00:00+00:00"
    assert points[1]["timestamp_basis"] == "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT"
    assert points[1]["ledger_recorded_at"] == "2026-11-06T09:03:00+00:00"
    assert points[-1]["timestamp_basis"] == "CANONICAL_TI_SNAPSHOT_GENERATED_AT"
    assert points[-1]["stability"] == "NOT_ESTABLISHED"
    assert points[-1]["trend"] == "NOT_ESTABLISHED"


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _DB:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None
        self.params = None

    def execute(self, statement, params):
        self.statement = str(statement)
        self.params = params
        return _Result(self.rows)


def test_temporal_history_reader_returns_effective_time_and_ledger_time_separately():
    rows = [
        (
            "event-1", "ti-state:100:1",
            datetime(2026, 11, 6, 9, tzinfo=timezone.utc),
            datetime(2026, 11, 6, 9, 3, tzinfo=timezone.utc),
            {}, {"current_trust_state": "LIMITED", "state_id": "ti-state-1", "methodology_version": "TI-ELITE-V2-STATE-1.0"}, {},
        )
    ]
    db = _DB(rows)
    service = TemporalTrustService(db)
    result = service.list_trust_intelligence_state_history(workspace_id=1, claim_id=100, version_number=1)

    assert "ORDER BY effective_at DESC NULLS LAST, observed_at DESC" in db.statement
    assert result[0]["timestamp"] == rows[0][2]
    assert result[0]["timestamp_basis"] == "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT"
    assert result[0]["ledger_recorded_at"] == rows[0][3]
    assert result[0]["ledger_timestamp_basis"] == "TEMPORAL_TRUST_LEDGER_RECORDED_AT"
    assert result[0]["claim_id"] is None


def test_frontend_places_dictionary_under_summary_and_uses_separate_monitoring_component():
    component_root = Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "trust-intelligence-v2"
    page = (component_root / "TrustIntelligenceTI02InstitutionalState.tsx").read_text(encoding="utf-8")
    monitor = (component_root / "TrustIntelligenceInstitutionalMonitoringGraphs.tsx").read_text(encoding="utf-8")

    assert "<InstitutionalClassificationDictionary data={data} />" in page
    assert page.index('<MetricCard label="Trend"') < page.index("<InstitutionalClassificationDictionary data={data} />")
    assert "<TrustIntelligenceInstitutionalMonitoringGraphs" in page
    assert "Five independently governed categorical monitoring tracks" in monitor
    assert "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT" in monitor
    assert "ledgerRecordedAt" in monitor
    assert "ledger-recorded time is shown only as audit metadata" in monitor
