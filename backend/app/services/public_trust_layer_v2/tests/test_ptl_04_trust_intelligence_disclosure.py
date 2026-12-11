from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.models.ucs_claim import UCSClaim
from app.services.public_trust_layer_v2.services.trust_intelligence_disclosure_service import (
    PTLTrustIntelligenceNotFound,
    PTLTrustIntelligenceSourceUnavailable,
    get_public_claim_trust_intelligence_disclosure,
)


class FakeQuery:
    def __init__(self, first=None):
        self.value = first
        self.filters = []

    def filter(self, *args, **kwargs):
        self.filters.append((args, kwargs))
        return self

    def first(self):
        return self.value


class FakeDB:
    def __init__(self, claim=None):
        self.claim = claim
        self.queried = []

    def query(self, model):
        self.queried.append(model)
        if model is UCSClaim:
            return FakeQuery(self.claim)
        raise AssertionError(f"Unexpected query model: {model}")


class FakeUCS:
    def __init__(self, projection=None):
        self.projection = projection
        self.calls = []
        self.overview_calls = []

    def load_materialized_trust_intelligence_disclosure(self, **kwargs):
        self.calls.append(kwargs)
        return self.projection

    def load_materialized_trust_intelligence_overview(self, **kwargs):
        self.overview_calls.append(kwargs)
        raise AssertionError("PTL disclosure must not invoke the generic TI Overview reader.")


def _claim(**overrides):
    values = {
        "workspace_id": 7,
        "id": 41,
        "claim_number": 104,
        "version_number": 3,
        "name": "Institutional Operating Record",
        "claim_type": "TRUST_INTELLIGENCE",
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _projection(**overrides):
    engine_metadata = {
        "workspace_id": 7,
        "claim_id": 41,
        "version_number": 3,
        "methodology_version": "TI-ELITE-V2-STATE-1.0",
        "historical_states": [
            {
                "current_trust_state": "LIMITED",
                "snapshot_generated_at": "2026-11-20T08:00:00+00:00",
                "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
                "methodology_version": "TI-ELITE-V2-STATE-1.0",
                "event_id": "secret-event-ref",
                "snapshot_id": "secret-snapshot-ref",
            }
        ],
    }
    canonical_state = {
        "owner": "TRUST_INTELLIGENCE",
        "state_id": "ti-state:" + "a" * 64,
        "snapshot_contract_version": "TI-ELITE-V2-SNAPSHOT-1.0",
        "methodology_version": "TI-ELITE-V2-STATE-1.0",
        "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
        "current_state": "ESTABLISHED",
        "confidence": "HIGH",
        "readiness": {"state": "READY", "blockers": ["secret blocker"], "limitations": []},
        "stability": "STABLE",
        "trend": "NOT_ESTABLISHED",
        "historical_state": "LIMITED",
        "coverage": {"required": 11, "selected": 11, "current": 10},
        "pillar_states": [
            {
                "pillar": "FINANCIAL",
                "pillar_posture": "ESTABLISHED",
                "snapshot_state": "CURRENT",
                "dependency_health": "HEALTHY",
                "analytics_state": "AVAILABLE",
                "freshness_state": "CURRENT",
                "dependency_state": "RESOLVED",
                "coverage_state": "COMPLETE",
                "authority_state": "ESTABLISHED",
                "revalidation_state": "NOT_REQUIRED",
                "claim_id": 991,
                "version_number": 4,
                "snapshot_id": "secret-pillar-snapshot",
                "certificate_id": "secret-certificate",
                "verification_band": "HIGH",
                "score": 99,
                "intelligence": {"raw": "private"},
                "limitations": ["Pillar limitation is present."],
            }
        ],
        "temporal_context": {
            "current_state": "CURRENT",
            "revalidation_required": False,
            "stale_since": None,
            "prior_state": "LIMITED",
            "prior_generated_at": "2026-11-20T08:00:00+00:00",
            "last_event_id": "secret-temporal-event",
            "reasons": ["private temporal reason"],
        },
        "diligence_delta": {
            "status": "STATE_CHANGED",
            "prior_state": "LIMITED",
            "current_state": "ESTABLISHED",
            "changed_dimensions": ["current_state", "confidence"],
            "affected_pillars": ["FINANCIAL"],
            "revalidation_state": "NOT_REQUIRED",
            "limitations": ["Historical limitation."],
        },
        "limitations": ["Canonical limitation is present.", "snapshot_id=secret-ref must not leak"],
        "confidence_dimensions": {"private_dimension": 0.98},
    }
    trust_intelligence = {
        "current_trust_state": "ESTABLISHED",
        "diligence_delta": canonical_state["diligence_delta"],
        "engine_metadata": engine_metadata,
        "canonical_state": canonical_state,
        "temporal_context": canonical_state["temporal_context"],
        "subdomains": {
            "TI-04": {
                "coverage": {
                    "coverage_state": "ATTENTION_REQUIRED",
                    "evaluation_status": "ESTABLISHED",
                    "required": 11,
                    "selected": 11,
                    "represented": 11,
                    "current": 10,
                    "current_count_consistency": "CONSISTENT",
                    "selected_count_consistency": "CONSISTENT",
                    "requirement_reconciliation": {
                        "stale": 1,
                        "missing": 0,
                        "unavailable": 0,
                        "unresolved": 0,
                    },
                    "current_percent": 90.9,
                    "exceptions": [{"source_reference": "private"}],
                }
            }
        },
        "elite_analytics": {"methodology_version": "TI-ELITE-V2-STATE-1.0"},
    }
    result = {
        "trust_intelligence": trust_intelligence,
        "generated_at": datetime(2026, 11, 26, 8, 45, tzinfo=timezone.utc),
        "projection_version": 13,
        "composite_snapshot_id": "private-composite-id",
    }
    result.update(overrides)
    return result


_UNSET = object()


def _call(*, claim=_UNSET, projection=_UNSET):
    db = FakeDB(_claim() if claim is _UNSET else claim)
    ucs = FakeUCS(_projection() if projection is _UNSET else projection)
    result = get_public_claim_trust_intelligence_disclosure(
        db, ucs=ucs, workspace_id=7, claim_id=41, version_number=3
    )
    return result, db, ucs


def test_projects_canonical_ti_state_and_scope_for_exact_locked_public_claim_version():
    result, db, ucs = _call()
    assert db.queried == [UCSClaim]
    assert ucs.calls == [{"workspace_id": 7, "claim_id": 41, "version_number": 3}]
    assert ucs.overview_calls == []
    assert result["claim"]["claim_id"] == 41
    assert result["claim"]["version_number"] == 3
    assert result["assessment"]["owner"] == "TRUST_INTELLIGENCE"
    assert result["assessment"]["state"] == "ESTABLISHED"
    assert result["assessment"]["confidence"] == "HIGH"
    assert result["assessment"]["readiness"] == "READY"
    assert result["assessment"]["methodology_version"] == "TI-ELITE-V2-STATE-1.0"
    assert result["coverage"]["assessment_state"] == "ATTENTION_REQUIRED"
    assert result["coverage"]["current_pillar_count"] == 10
    assert result["history"]["status"] == "AVAILABLE"
    assert result["material_change"]["status"] == "STATE_CHANGED"


def test_disclosure_is_internal_only_and_does_not_create_publication_or_authorization():
    result, _, _ = _call()
    assert result["disclosure"] == {
        "status": "INTERNAL_PREVIEW_ONLY",
        "approval_status": "NOT_ESTABLISHED",
        "audience_class": None,
        "purpose_code": None,
        "external_access_enabled": False,
        "publication_snapshot_created": False,
        "authority": "PTL_PUBLICATION_GOVERNANCE_PENDING",
    }
    assert result["score_and_band_disclosure"]["scores_included"] is False
    assert result["score_and_band_disclosure"]["bands_included"] is False
    assert result["score_and_band_disclosure"]["confidence_dimensions_included"] is False
    assert result["signals"]["items"] == []


def test_numeric_scores_bands_dimensions_and_raw_state_reference_ids_are_not_projected():
    result, _, _ = _call()
    rendered = repr(result)
    for forbidden in (
        "ti-state:",
        "secret-pillar-snapshot",
        "secret-certificate",
        "private_dimension",
        "0.98",
        "verification_band",
        "secret blocker",
        "secret-event-ref",
        "secret-snapshot-ref",
        "private-composite-id",
        "secret-temporal-event",
    ):
        assert forbidden not in rendered
    assert "snapshot_id=secret-ref" not in rendered
    assert "Canonical limitation is present." in result["limitations"]


def test_categorical_pillar_state_is_preserved_without_internal_references_or_numeric_values():
    result, _, _ = _call()
    assert result["pillar_states"] == [
        {
            "pillar": "FINANCIAL",
            "posture": "ESTABLISHED",
            "snapshot_state": "CURRENT",
            "dependency_health": "HEALTHY",
            "analytics_state": "AVAILABLE",
            "freshness_state": "CURRENT",
            "dependency_state": "RESOLVED",
            "coverage_state": "COMPLETE",
            "authority_state": "ESTABLISHED",
            "revalidation_state": "NOT_REQUIRED",
            "limitations": ["Pillar limitation is present."],
        }
    ]


def test_cross_workspace_or_non_public_claim_is_indistinguishable_from_not_found():
    invalid_claims = (
        _claim(workspace_id=99),
        _claim(lifecycle="DRAFT"),
        _claim(visibility="PRIVATE"),
        _claim(version_number=2),
        None,
    )
    for invalid in invalid_claims:
        db = FakeDB(invalid)
        ucs = FakeUCS(_projection())
        with pytest.raises(PTLTrustIntelligenceNotFound):
            get_public_claim_trust_intelligence_disclosure(
                db, ucs=ucs, workspace_id=7, claim_id=41, version_number=3
            )
        assert ucs.calls == []


def test_locked_public_non_ti_claim_remains_eligible_when_exact_ti_identity_is_present():
    db = FakeDB(_claim(claim_type="COMPLIANCE"))
    ucs = FakeUCS(_projection())
    result = get_public_claim_trust_intelligence_disclosure(
        db, ucs=ucs, workspace_id=7, claim_id=41, version_number=3
    )
    assert ucs.calls == [{"workspace_id": 7, "claim_id": 41, "version_number": 3}]
    assert result["claim"]["claim_type"] == "COMPLIANCE"
    assert result["assessment"]["availability"] == "AVAILABLE"


def test_locked_public_non_ti_claim_with_missing_workspace_identity_remains_visible_but_unavailable():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["workspace_id"] = None
    result, _, ucs = _call(
        claim=_claim(claim_type="COMPLIANCE"),
        projection=source,
    )
    assert ucs.calls == [{"workspace_id": 7, "claim_id": 41, "version_number": 3}]
    assert result["claim"]["claim_type"] == "COMPLIANCE"
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["availability_basis"] == "CANONICAL_TI_IDENTITY_NOT_ESTABLISHED"
    assert result["assessment"]["state"] == "NOT_ESTABLISHED"
    assert result["pillar_states"] == []
    assert result["history"]["items"] == []


def test_missing_canonical_ti_projection_is_explicit_not_available_not_inferred():
    result, _, _ = _call(projection=None)
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["availability_basis"] == "CANONICAL_TI_SNAPSHOT_NOT_FOUND"
    assert result["assessment"]["state"] == "NOT_ESTABLISHED"
    assert result["coverage"]["assessment_state"] == "NOT_ASSESSED"
    assert result["pillar_states"] == []
    assert result["history"]["items"] == []
    assert result["disclosure"]["external_access_enabled"] is False


def test_cross_workspace_ti_materialization_identity_returns_unavailable_without_disclosure():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["workspace_id"] = 99
    result, _, _ = _call(projection=source)
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["availability_basis"] == "CANONICAL_TI_IDENTITY_NOT_ESTABLISHED"
    assert result["pillar_states"] == []
    assert result["history"]["items"] == []


def test_claim_version_ti_materialization_identity_mismatch_returns_unavailable():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["version_number"] = 2
    result, _, _ = _call(projection=source)
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["state"] == "NOT_ESTABLISHED"
    assert result["pillar_states"] == []


def test_missing_ti_metadata_identity_returns_unavailable_without_disclosure():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"].pop("claim_id")
    result, _, _ = _call(projection=source)
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["availability_basis"] == "CANONICAL_TI_IDENTITY_NOT_ESTABLISHED"
    assert result["history"]["items"] == []



def test_invalid_ti_metadata_identity_returns_unavailable_without_disclosure():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["workspace_id"] = "invalid"
    result, _, _ = _call(projection=source)
    assert result["assessment"]["availability"] == "NOT_AVAILABLE"
    assert result["assessment"]["availability_basis"] == "CANONICAL_TI_IDENTITY_INVALID"
    assert result["pillar_states"] == []
    assert result["history"]["items"] == []

def test_owner_snapshot_contract_methodology_and_state_consistency_are_required():
    mutations = (
        ("owner", "CLAIM_OPERATIONS"),
        ("state_id", None),
        ("snapshot_contract_version", None),
        ("current_state", "LIMITED"),
    )
    for field, value in mutations:
        source = _projection()
        source["trust_intelligence"]["canonical_state"][field] = value
        with pytest.raises(PTLTrustIntelligenceSourceUnavailable):
            _call(projection=source)


def test_ti_root_state_must_match_canonical_snapshot_state():
    source = _projection()
    source["trust_intelligence"]["current_trust_state"] = "LIMITED"
    with pytest.raises(PTLTrustIntelligenceSourceUnavailable, match="inconsistent"):
        _call(projection=source)


def test_history_is_bounded_and_contains_no_event_snapshot_or_claim_identifiers():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["historical_states"] = [
        {
            "current_trust_state": "LIMITED",
            "generated_at": f"2026-11-{day:02d}T00:00:00+00:00",
            "event_id": f"private-event-{day}",
            "snapshot_id": f"private-snapshot-{day}",
        }
        for day in range(1, 31)
    ]
    result, _, _ = _call(projection=source)
    assert len(result["history"]["items"]) == 24
    assert result["history"]["truncated"] is True
    assert "private-event-1" not in repr(result)
    assert "private-snapshot-1" not in repr(result)


def test_temporal_state_is_attributed_to_temporal_trust_and_private_reasons_are_withheld():
    result, _, _ = _call()
    assert result["temporal_context"]["authority"] == "TEMPORAL_TRUST"
    assert result["temporal_context"]["revalidation_required"] is False
    assert result["temporal_context"]["prior_state"] == "LIMITED"
    assert "private temporal reason" not in repr(result)
    assert "secret-temporal-event" not in repr(result)


def test_missing_history_and_material_delta_remain_not_established():
    source = _projection()
    source["trust_intelligence"]["engine_metadata"]["historical_states"] = []
    source["trust_intelligence"].pop("diligence_delta")
    source["trust_intelligence"]["canonical_state"].pop("diligence_delta")
    result, _, _ = _call(projection=source)
    assert result["history"]["status"] == "NO_RETAINED_HISTORY_SUPPLIED"
    assert result["assessment"]["trend"] == "NOT_ESTABLISHED"
    assert result["material_change"]["status"] == "NOT_ESTABLISHED"


def test_scores_and_bands_are_not_disclosed_even_when_present_in_canonical_input():
    source = _projection()
    source["trust_intelligence"]["canonical_state"]["methodology_version"] = None
    source["trust_intelligence"]["elite_analytics"]["methodology_version"] = None
    with pytest.raises(PTLTrustIntelligenceSourceUnavailable):
        _call(projection=source)

    source = _projection()
    source["trust_intelligence"]["canonical_state"]["score"] = 99.9
    source["trust_intelligence"]["canonical_state"]["band"] = "EXCELLENT"
    source["trust_intelligence"]["canonical_state"]["confidence_dimensions"] = {"identity": 0.99}
    result, _, _ = _call(projection=source)
    assert "99.9" not in repr(result)
    assert "EXCELLENT" not in repr(result)
    assert "private_dimension" not in repr(result)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"workspace_id": True, "claim_id": 41, "version_number": 3},
        {"workspace_id": 7, "claim_id": False, "version_number": 3},
        {"workspace_id": 7, "claim_id": 41, "version_number": 0},
        {"workspace_id": 0, "claim_id": 41, "version_number": 3},
    ],
)
def test_non_positive_or_boolean_identity_values_are_rejected(kwargs):
    db = FakeDB(_claim())
    ucs = FakeUCS(_projection())
    with pytest.raises(ValueError):
        get_public_claim_trust_intelligence_disclosure(db, ucs=ucs, **kwargs)
