"""Focused contract tests for the TI-03 Composition & Drivers inspection upgrade."""
from types import SimpleNamespace

from app.services.trust_intelligence_v2.composition import (
    _driver_records,
    _evidence_chain,
    _pillar_record,
    _safe_pillar_provenance,
    _state_trace,
    _what_would_change_state,
)


def _state():
    determination = SimpleNamespace(
        rule_name="CONSTRAINT_PRIORITY_INSTITUTIONAL_STATE_SYNTHESIS",
        rule_code="LIMITING_CONSTRAINT",
        rule_version="1.0",
        priority_order=("INSUFFICIENT", "LIMITED", "DEVELOPING", "ESTABLISHED", "SUPPORTED"),
        selection_basis=("IDENTITY: LIMITED",),
        interpretation="Limited because the canonical Identity condition is binding.",
        limiting_pillars=("IDENTITY",),
        blocking_pillars=(),
        stale_pillars=(),
        developing_pillars=("INFRASTRUCTURE",),
        established_pillars=(),
        supported_pillars=(),
        evaluated_pillar_count=11,
    )
    return SimpleNamespace(
        current_state="LIMITED",
        methodology_version="TI-ELITE-V2-STATE-1.0",
        state_determination=determination,
        pillar_states=(),
    )


def _pillar(**overrides):
    fields = {
        "pillar": "IDENTITY",
        "lifecycle": "LOCKED",
        "pillar_posture": "LIMITED",
        "verification_state": "ESTABLISHMENT_READY",
        "verification_band": "ESTABLISHMENT_READY",
        "snapshot_state": "CURRENT",
        "dependency_health": "HEALTHY",
        "analytics_materialized": True,
        "certificate_id": "TVS-CERT-001",
        "verified_at": "2026-11-07T06:00:00+03:00",
        "claim_id": 50,
        "version_number": 1,
        "snapshot_id": "ucs:50:1:identity",
        "snapshot_generated_at": "2026-11-07T06:05:00+03:00",
        "limitations": ("Verification posture is limited or conditional",),
        "source": "CANONICAL_UCS_TRUST_PROJECTION",
        "provenance": {
            "source_system": "CANONICAL_UCS",
            "owner": "TRUST_INTELLIGENCE",
            "verification_owner": "TVS",
            "source_reference": "ucs:50:1:identity",
            "source_observation_at": "2026-11-06T23:00:00+03:00",
            "source_observation_timestamp_basis": "SOURCE_REPORTED_AT",
            "do_not_export": "private/internal",
        },
        "intelligence": {"verification": {"limitations": ("TVS limitation",)}},
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_pillar_record_keeps_source_observation_tvs_verified_and_snapshot_clocks_separate():
    record = _pillar_record(_pillar())

    assert record["source_observation_at"] == "2026-11-06T23:00:00+03:00"
    assert record["source_observation_timestamp_basis"] == "SOURCE_REPORTED_AT"
    assert record["verified_at"] == "2026-11-07T06:00:00+03:00"
    assert record["verification_timestamp_basis"] == "TVS_VERIFIED_AT"
    assert record["snapshot_generated_at"] == "2026-11-07T06:05:00+03:00"
    assert record["snapshot_timestamp_basis"] == "CANONICAL_PILLAR_SNAPSHOT_GENERATED_AT"


def test_generic_observed_at_is_not_promoted_to_source_observation_time():
    pillar = _pillar(provenance={"observed_at": "2026-11-06T23:00:00+03:00"})
    record = _pillar_record(pillar)

    assert record["source_observation_at"] is None
    assert record["source_observation_timestamp_basis"] == "NOT_SUPPLIED"


def test_provenance_projection_is_allow_list_only():
    safe = _safe_pillar_provenance({
        "source_system": "CANONICAL_UCS",
        "source_reference": "record-1",
        "source_observation_at": "2026-11-06T23:00:00+03:00",
        "source_observation_timestamp_basis": "SOURCE_REPORTED_AT",
        "do_not_export": "private/internal",
        "raw_payload": {"secret": "must not pass through"},
    })

    assert safe == {
        "source_system": "CANONICAL_UCS",
        "source_reference": "record-1",
        "source_observation_at": "2026-11-06T23:00:00+03:00",
        "source_observation_timestamp_basis": "SOURCE_REPORTED_AT",
    }


def test_evidence_chain_separates_tvs_state_band_and_pillar_posture():
    state = _state()
    record = _pillar_record(_pillar())
    chain = _evidence_chain(
        record,
        driver_class="BINDING",
        condition_type="LIMITED_CONSTRAINT",
        state=state,
        snapshot=None,
    )

    assert chain["pillar_posture"] == "LIMITED"
    assert chain["verification"]["state"] == "ESTABLISHMENT_READY"
    assert chain["verification"]["band"] == "ESTABLISHMENT_READY"
    assert chain["verification"]["owner"] == "TVS"
    assert chain["verification"]["verified_at"] == "2026-11-07T06:00:00+03:00"
    assert chain["snapshot"]["generated_at"] == "2026-11-07T06:05:00+03:00"
    assert chain["source_observation"]["timestamp"] == "2026-11-06T23:00:00+03:00"
    assert chain["source_observation"]["timestamp_basis"] == "SOURCE_REPORTED_AT"


def test_pillar_snapshot_and_trust_intelligence_snapshot_are_not_conflated():
    state = _state()
    record = _pillar_record(_pillar())
    ti_snapshot = SimpleNamespace(
        state_id="ti-state:global-001",
        generated_at="2026-11-07T06:10:00+03:00",
        snapshot_contract_version="TI-SNAPSHOT-1.0",
    )

    chain = _evidence_chain(
        record,
        driver_class="BINDING",
        condition_type="LIMITED_CONSTRAINT",
        state=state,
        snapshot=ti_snapshot,
    )

    assert chain["snapshot"]["id"] == "ucs:50:1:identity"
    assert chain["snapshot"]["generated_at"] == "2026-11-07T06:05:00+03:00"
    assert chain["trust_intelligence_snapshot"]["id"] == "ti-state:global-001"
    assert chain["trust_intelligence_snapshot"]["generated_at"] == "2026-11-07T06:10:00+03:00"
    assert chain["trust_intelligence_snapshot"]["contract_version"] == "TI-SNAPSHOT-1.0"


def test_driver_register_exposes_claim_version_and_each_timestamp_basis():
    drivers = _driver_records(_state(), (_pillar_record(_pillar()),), None)

    assert len(drivers) == 1
    driver = drivers[0]
    assert driver["claim_id"] == 50
    assert driver["version_number"] == 1
    assert driver["snapshot_id"] == "ucs:50:1:identity"
    assert driver["snapshot_generated_at"] == "2026-11-07T06:05:00+03:00"
    assert driver["source_observation_at"] == "2026-11-06T23:00:00+03:00"
    assert driver["verification_state"] == "ESTABLISHMENT_READY"
    assert driver["verification_band"] == "ESTABLISHMENT_READY"
    assert driver["driver_class"] == "BINDING"


def test_eight_stage_trace_retains_order_rule_lineage_and_input_output_counts():
    state = _state()
    identity = _pillar_record(_pillar())
    infrastructure = _pillar_record(_pillar(
        pillar="INFRASTRUCTURE",
        pillar_posture="DEVELOPING",
        claim_id=51,
        snapshot_id="ucs:51:1:infrastructure",
        snapshot_generated_at="2026-11-07T06:06:00+03:00",
        provenance={"source_system": "CANONICAL_UCS", "owner": "TRUST_INTELLIGENCE", "source_reference": "ucs:51:1:infrastructure"},
    ))
    drivers = _driver_records(state, (identity, infrastructure), None)
    trace = _state_trace(state, drivers, (identity, infrastructure))

    assert [item["stage"] for item in trace] == [
        "PILLAR_OBSERVATIONS", "PILLAR_POSTURES", "COMPOSITION_CLASSIFICATION",
        "BINDING_CONSTRAINTS", "SUPPORTING_CONDITIONS", "COUNTERVAILING_CONDITIONS",
        "UNRESOLVED_CONDITIONS", "STATE_DETERMINATION",
    ]
    assert trace[0]["output_count"] == 2
    assert trace[1]["input_count"] == 2
    assert trace[2]["input_count"] == 2
    assert trace[2]["output_count"] == 2
    assert trace[3]["records"][0]["claim_id"] == 50
    assert trace[3]["records"][0]["version_number"] == 1
    assert trace[3]["records"][0]["snapshot_id"] == "ucs:50:1:identity"
    assert trace[3]["records"][0]["verification_state"] == "ESTABLISHMENT_READY"
    assert trace[3]["records"][0]["source_system"] == "CANONICAL_UCS"
    assert trace[3]["records"][0]["source_owner"] == "TRUST_INTELLIGENCE"
    assert trace[3]["records"][0]["verification_owner"] == "TVS"
    assert trace[7]["records"][0]["selection_rule_code"] == "LIMITING_CONSTRAINT"
    assert trace[7]["records"][0]["methodology_version"] == "TI-ELITE-V2-STATE-1.0"


def test_conditional_state_result_is_not_forecast_and_requires_canonical_reevaluation():
    state = _state()
    state.pillar_states = (_pillar(),)
    result = _what_would_change_state(state, ({"pillar": "IDENTITY", "driver_class": "BINDING"},))

    assert result["predictive"] is False
    assert result["requires_canonical_re_evaluation"] is True
    assert result["transition_semantics"] == "CONDITIONAL_RULE_CONSEQUENCE_NOT_FORECAST"
    assert result["selection_rule_code"] == "LIMITING_CONSTRAINT"
    assert result["selection_rule_version"] == "1.0"
    assert result["resulting_posture_if_re_evaluated"] == "DEVELOPING"
