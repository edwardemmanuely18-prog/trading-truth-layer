from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable
from app.services.public_trust_layer_v2.services.evidence_transparency_service import (
    MAX_REFERENCE_CANDIDATES,
    PTLEvidenceNotFound,
    PTLEvidenceSourceUnavailable,
    get_public_claim_evidence_transparency,
)


class FakeQuery:
    def __init__(self, first=None, rows=None):
        self._first = first
        self._rows = list(rows or [])

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._first

    def all(self):
        return list(self._rows)


class FakeDB:
    def __init__(self, *, claim=None, snapshot=None, registry_rows=None):
        self.claim = claim
        self.snapshot = snapshot
        self.registry_rows = list(registry_rows or [])
        self.queries = []

    def query(self, *models):
        if len(models) > 1:
            # Mirror the production query's labelled, selected-column snapshot row.
            self.queries.append(UCSClaimSnapshotAvailable)
            if self.snapshot is None:
                return FakeQuery(first=None)
            bundle = self.snapshot.bundle_json or {}
            projected_values = {
                "workspace_id": getattr(self.snapshot, "workspace_id", None),
                "claim_id": getattr(self.snapshot, "claim_id", None),
                "version_number": getattr(self.snapshot, "version_number", None),
                "composite_snapshot_id": getattr(self.snapshot, "composite_snapshot_id", None),
                "generated_at": getattr(self.snapshot, "generated_at", None),
                "snapshot_revision_id": getattr(self.snapshot, "snapshot_revision_id", None),
                "source_relation": getattr(self.snapshot, "source_relation", None),
                "provenance_status": getattr(self.snapshot, "provenance_status", None),
                "is_current": getattr(self.snapshot, "is_current", False),
            }
            scope_fields = (
                "registry_evidence_ids", "period_start", "period_end",
                "period_timezone_state", "evidence_types", "evidence_count",
                "source_count", "resolution_status", "generated_at",
            )
            for scope_name in ("observed_scope", "observed_evidence_scope"):
                scope = bundle.get(scope_name)
                is_nonempty = isinstance(scope, dict) and bool(scope)
                projected_values[f"{scope_name}_is_nonempty"] = is_nonempty
                for field in scope_fields:
                    projected_values[f"{scope_name}_{field}"] = (
                        scope.get(field) if is_nonempty else None
                    )
            findings = bundle.get("findings") or {}
            coverage = findings.get("coverage") or {}
            coverage_fields = (
                "state", "status", "coverage_state", "basis", "coverage_ratio",
                "required_evidence_coverage_ratio", "eligible_object_coverage_ratio",
                "eligible_evidence_class_coverage_ratio", "required_evidence_class_count",
                "observed_required_evidence_class_count",
            )
            denominator_fields = (
                "registered_objects", "mapped_objects", "eligible_objects",
                "required_requirements", "required_evidence_classes",
                "observed_required_evidence_classes", "eligible_required_evidence_classes",
            )
            for field in coverage_fields:
                projected_values[f"findings_coverage_{field}"] = coverage.get(field)
            denominators = coverage.get("denominators") or {}
            for field in denominator_fields:
                projected_values[f"findings_denominator_{field}"] = denominators.get(field)
            projected_values["findings_freshness_status"] = findings.get("freshness_status")
            projected = SimpleNamespace(**projected_values)
            self.snapshot_selected_columns = tuple(getattr(column, "key", None) for column in models)
            return FakeQuery(first=projected)
        model = models[0]
        self.queries.append(model)
        if model is UCSClaim:
            return FakeQuery(first=self.claim)
        if model is EvidenceRegistryModel:
            return FakeQuery(rows=self.registry_rows)
        raise AssertionError(f"Unexpected query model: {model}")


def _claim(**overrides):
    values = {
        "workspace_id": 7,
        "id": 41,
        "claim_number": 104,
        "version_number": 3,
        "name": "Monthly Trading Record",
        "claim_type": "TRADING",
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _snapshot(bundle=None, **overrides):
    values = {
        "workspace_id": 7,
        "claim_id": 41,
        "version_number": 3,
        "composite_snapshot_id": "ucs-snapshot-41-v3",
        "generated_at": datetime(2026, 11, 20, tzinfo=timezone.utc),
        "snapshot_revision_id": "revision-41-v3",
        "source_relation": "REVISION",
        "provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
        "bundle_json": bundle or {"observed_scope": {"registry_evidence_ids": []}},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _registry(**overrides):
    values = {
        "canonical_evidence_id": "registry-secret-id-1",
        "workspace_id": 7,
        "evidence_type": "TRADE",
        "evidence_hash": "a" * 64,
        "payload_hash": "b" * 64,
        "evidence_version": 4,
        "lifecycle": "REGISTERED",
        "registered_at": datetime(2026, 11, 19, 10, 30, tzinfo=timezone.utc),
        "provider_name": "Provider Alpha",
        "provider_platform": "Platform X",
        "broker_account_id": "ACCOUNT-SECRET-77",
        "broker_account_name": "Confidential Account",
        "synchronization_batch": "BATCH-SECRET",
        "synchronization_session": "SESSION-SECRET",
        "original_ticket_id": "TICKET-SECRET",
        "metadata_payload": {"provider_source_context_id": "PSC-SECRET-1"},
        "canonical_payload": {"private": "must-not-appear"},
        "provenance_payload": {
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "acquisition_methods": ["INCREMENTAL_SYNC"],
            "observed_at": "2026-11-19T10:25:00+00:00",
            "received_at": "2026-11-19T10:28:00+00:00",
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


_UNSET = object()


def _build_db(*, bundle=None, claim=_UNSET, registry_rows=None, snapshot=_UNSET):
    return FakeDB(
        claim=_claim() if claim is _UNSET else claim,
        snapshot=_snapshot(bundle) if snapshot is _UNSET else snapshot,
        registry_rows=registry_rows,
    )


def test_projection_resolves_exact_workspace_registry_rows_and_masks_sensitive_identifiers():
    bundle = {
        "observed_scope": {
            "registry_evidence_ids": ["registry-secret-id-1", "legacy-reference-not-in-registry"],
            "period_start": "2026-01-01",
            "period_end": "2026-10-31",
            "evidence_types": ["TRADE", "ORDER"],
            "evidence_count": 22,
            "source_count": 1,
            "resolution_status": "OBSERVED",
            "generated_at": "2026-11-20T11:00:00+00:00",
        },
        "findings": {"coverage": {}, "freshness_status": "STALE_REVIEW_REQUIRED"},
    }
    row = _registry()
    wrong_workspace = _registry(workspace_id=99, provider_name="DO_NOT_DISCLOSE_OTHER_TENANT")
    db = _build_db(bundle=bundle, registry_rows=[row, wrong_workspace])

    result = get_public_claim_evidence_transparency(
        db, workspace_id=7, claim_id=41, version_number=3
    )

    assert "observed_scope_timeline_events" not in db.snapshot_selected_columns
    assert "observed_scope" not in db.snapshot_selected_columns
    assert "findings" not in db.snapshot_selected_columns
    assert "observed_scope_registry_evidence_ids" in db.snapshot_selected_columns
    assert "findings_freshness_status" in db.snapshot_selected_columns
    assert "source_claim_hash" not in db.snapshot_selected_columns
    assert "source_claim_hash" not in result["canonical_snapshot"]
    assert result["source_context"]["canonical_registry_records_matched"] == 1
    assert result["source_context"]["unmatched_reference_candidates"] == 1
    assert result["source_context"]["resolution_state"] == "PARTIAL_RESOLUTION"
    assert result["observed_evidence_scope"]["period"]["not_claim_declared_scope"] is True
    assert result["freshness"]["status"] == "STALE_REVIEW_REQUIRED"
    assert len(result["evidence_relationships"]["items"]) == 1

    item = result["evidence_relationships"]["items"][0]
    assert item["source"]["provider_name"] == "Provider Alpha"
    assert item["source"]["status"] == "EVIDENCE_REGISTRY_PROVIDER_ATTRIBUTION_ONLY"
    assert item["provenance"]["acquisition_methods"] == ["INCREMENTAL_SYNC"]
    assert item["provenance"]["source_observed_at"] == "2026-11-19T10:25:00+00:00"
    assert item["relationship"]["type"] == "INCLUDED_IN_OBSERVED_EVIDENCE_SCOPE"
    assert item["integrity"]["fingerprint_prefix"] == "a" * 12
    assert item["version_history"]["current_registry_version"] == 4
    assert item["version_history"]["supersession_chain_status"] == "NOT_ESTABLISHED_BY_CANONICAL_REGISTRY_MODEL"

    rendered = repr(result)
    for secret in (
        "registry-secret-id-1",
        "legacy-reference-not-in-registry",
        "ACCOUNT-SECRET-77",
        "Confidential Account",
        "BATCH-SECRET",
        "SESSION-SECRET",
        "TICKET-SECRET",
        "PSC-SECRET-1",
        "private",
        "DO_NOT_DISCLOSE_OTHER_TENANT",
        "a" * 64,
        "b" * 64,
    ):
        assert secret not in rendered
    assert result["disclosure"]["external_access_enabled"] is False
    assert result["disclosure"]["raw_evidence_included"] is False
    assert result["ptl_publication_created"] is False



def test_observed_evidence_scope_fallback_is_used_only_when_observed_scope_is_empty():
    fallback_bundle = {
        "observed_scope": {},
        "observed_evidence_scope": {
            "registry_evidence_ids": ["registry-secret-id-1"],
            "period_start": "2026-01-01",
        },
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=fallback_bundle, registry_rows=[_registry()]),
        workspace_id=7, claim_id=41, version_number=3,
    )
    assert result["source_context"]["canonical_registry_records_matched"] == 1
    assert result["observed_evidence_scope"]["period"]["period_start"] == "2026-01-01"

    nonempty_unrelated_bundle = {
        "observed_scope": {"unrelated_canonical_member": "present"},
        "observed_evidence_scope": {
            "registry_evidence_ids": ["registry-secret-id-1"],
        },
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=nonempty_unrelated_bundle, registry_rows=[_registry()]),
        workspace_id=7, claim_id=41, version_number=3,
    )
    assert result["source_context"]["canonical_registry_records_matched"] == 0
    assert result["observed_evidence_scope"]["period"]["period_start"] is None

def test_cross_workspace_or_non_public_claim_is_indistinguishable_from_not_found():
    for invalid_claim in (
        _claim(workspace_id=99),
        _claim(lifecycle="DRAFT"),
        _claim(visibility="PRIVATE"),
        None,
    ):
        db = _build_db(claim=invalid_claim, snapshot=_snapshot())
        with pytest.raises(PTLEvidenceNotFound):
            get_public_claim_evidence_transparency(
                db, workspace_id=7, claim_id=41, version_number=3
            )


def test_exact_claim_version_snapshot_is_required():
    db = _build_db(snapshot=None)
    with pytest.raises(PTLEvidenceSourceUnavailable):
        get_public_claim_evidence_transparency(
            db, workspace_id=7, claim_id=41, version_number=3
        )


def test_archived_records_are_withheld_without_projecting_provider_or_integrity_metadata():
    row = _registry(lifecycle="ARCHIVED", provider_name="PRIVATE-ARCHIVED-PROVIDER")
    bundle = {"observed_scope": {"registry_evidence_ids": ["registry-secret-id-1"]}}
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle, registry_rows=[row]),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    assert result["source_context"]["archived_records_withheld"] == 1
    assert result["evidence_relationships"]["items"] == []
    assert "PRIVATE-ARCHIVED-PROVIDER" not in repr(result)


def test_unknown_registry_lifecycle_is_withheld():
    row = _registry(lifecycle="QUARANTINED", provider_name="DO_NOT_SHOW")
    bundle = {"observed_scope": {"registry_evidence_ids": ["registry-secret-id-1"]}}
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle, registry_rows=[row]),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    assert result["source_context"]["other_lifecycle_records_withheld"] == 1
    assert result["evidence_relationships"]["items"] == []
    assert "DO_NOT_SHOW" not in repr(result)


def test_missing_coverage_contract_does_not_infer_complete_partial_or_sufficiency():
    bundle = {
        "observed_scope": {"registry_evidence_ids": ["registry-secret-id-1"], "evidence_count": 1},
        "findings": {"coverage": {}},
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle, registry_rows=[_registry()]),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    assert result["coverage"]["assessment_state"] == "NOT_ASSESSED"
    assert result["coverage"]["ptl_reassessment_performed"] is False
    assert result["coverage"]["coverage_ratio"] is None
    assert "claim sufficiency" in result["coverage"]["interpretation"].lower()


def test_explicit_canonical_coverage_projection_is_reproduced_without_reclassification():
    bundle = {
        "observed_scope": {"registry_evidence_ids": []},
        "findings": {
            "coverage": {
                "coverage_state": "PARTIAL",
                "basis": "UCS_REQUIREMENT_PROFILE_V3",
                "coverage_ratio": 0.75,
                "required_evidence_coverage_ratio": 0.5,
                "required_evidence_class_count": 4,
                "observed_required_evidence_class_count": 3,
                "denominators": {"required_requirements": 4, "registered_objects": 10},
            }
        },
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle), workspace_id=7, claim_id=41, version_number=3
    )
    assert result["coverage"]["assessment_state"] == "PARTIAL"
    assert result["coverage"]["coverage_ratio"] == 0.75
    assert result["coverage"]["required_evidence_class_count"] == 4
    assert result["coverage"]["denominators"]["registered_objects"] == 10


def test_no_registry_ids_returns_explicit_not_found_in_observed_scope_state_not_false_zero():
    result = get_public_claim_evidence_transparency(
        _build_db(bundle={"observed_scope": {"evidence_count": 7}}),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    assert result["source_context"]["resolution_state"] == "NO_REGISTRY_REFERENCES_IN_CANONICAL_OBSERVED_SCOPE"
    assert result["source_context"]["canonical_registry_records_matched"] == 0
    assert any("not proof that evidence is absent" in item for item in result["limitations"])


def test_registry_reference_scan_is_bounded_and_marks_unscanned_candidates():
    ids = [f"registry-{index}" for index in range(MAX_REFERENCE_CANDIDATES + 10)]
    bundle = {"observed_scope": {"registry_evidence_ids": ids}}
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle), workspace_id=7, claim_id=41, version_number=3
    )
    assert result["source_context"]["evidence_reference_candidates"] == MAX_REFERENCE_CANDIDATES + 10
    assert result["source_context"]["references_scanned"] == MAX_REFERENCE_CANDIDATES
    assert result["source_context"]["unscanned_reference_candidates"] == 10
    assert result["source_context"]["unmatched_reference_candidates"] is None
    assert result["source_context"]["resolution_state"] == "PARTIAL_RESOLUTION"


def test_duplicate_and_non_string_reference_candidates_are_normalized_without_disclosing_values():
    bundle = {
        "observed_scope": {
            "registry_evidence_ids": ["registry-secret-id-1", "registry-secret-id-1", None, 17, {"id": "raw"}, ""]
        }
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle, registry_rows=[_registry()]),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    assert result["source_context"]["evidence_reference_candidates"] == 1
    assert result["source_context"]["canonical_registry_records_matched"] == 1
    assert "registry-secret-id-1" not in repr(result)


def test_provider_source_context_link_is_not_misrepresented_as_resolved():
    bundle = {"observed_scope": {"registry_evidence_ids": ["registry-secret-id-1"]}}
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle, registry_rows=[_registry()]),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    item = result["evidence_relationships"]["items"][0]
    assert item["source"]["status"] == "EVIDENCE_REGISTRY_PROVIDER_ATTRIBUTION_ONLY"
    assert item["source"]["provider_name"] == "Provider Alpha"
    assert "PSC-SECRET-1" not in repr(result)



def test_hash_and_payload_hash_are_not_exposed_as_full_values_or_truth_claims():
    row = _registry(evidence_hash="not-a-sha256", payload_hash="c" * 64)
    result = get_public_claim_evidence_transparency(
        _build_db(
            bundle={"observed_scope": {"registry_evidence_ids": ["registry-secret-id-1"]}},
            registry_rows=[row],
        ),
        workspace_id=7,
        claim_id=41,
        version_number=3,
    )
    integrity = result["evidence_relationships"]["items"][0]["integrity"]
    assert integrity["reference_type"] == "REGISTERED_PAYLOAD_FINGERPRINT"
    assert integrity["fingerprint_prefix"] == "c" * 12
    assert "factual truth" in integrity["semantic_limit"]
    assert "c" * 64 not in repr(result)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"workspace_id": 0, "claim_id": 41, "version_number": 3},
        {"workspace_id": 7, "claim_id": 0, "version_number": 3},
        {"workspace_id": 7, "claim_id": 41, "version_number": 0},
        {"workspace_id": True, "claim_id": 41, "version_number": 3},
    ],
)
def test_invalid_scope_identifiers_are_rejected(kwargs):
    with pytest.raises(ValueError):
        get_public_claim_evidence_transparency(FakeDB(), **kwargs)


def test_coverage_projection_allows_only_documented_numeric_values_and_denominators():
    bundle = {
        "observed_scope": {"registry_evidence_ids": [], "evidence_count": "PRIVATE_COUNT", "source_count": True},
        "findings": {
            "coverage": {
                "coverage_state": "PARTIAL",
                "coverage_ratio": "PRIVATE_METADATA",
                "required_evidence_coverage_ratio": 0.5,
                "required_evidence_class_count": 4,
                "observed_required_evidence_class_count": -1,
                "denominators": {
                    "registered_objects": 12,
                    "required_requirements": 4,
                    "internal_debug_payload": {"secret": "must-not-escape"},
                    "provider_reference": "PRIVATE-PROVIDER-ID",
                    "mapped_objects": -3,
                    "unlisted_count": 91,
                },
            }
        },
    }
    result = get_public_claim_evidence_transparency(
        _build_db(bundle=bundle), workspace_id=7, claim_id=41, version_number=3
    )
    assert result["coverage"]["assessment_state"] == "PARTIAL"
    assert result["coverage"]["coverage_ratio"] is None
    assert result["coverage"]["required_evidence_coverage_ratio"] == 0.5
    assert result["coverage"]["required_evidence_class_count"] == 4
    assert result["coverage"]["observed_required_evidence_class_count"] is None
    assert result["coverage"]["denominators"] == {
        "registered_objects": 12,
        "required_requirements": 4,
    }
    assert result["observed_evidence_scope"]["evidence_count_reported_by_ucs"] is None
    assert result["observed_evidence_scope"]["source_count_reported_by_ucs"] is None
    assert "PRIVATE_METADATA" not in repr(result)
    assert "must-not-escape" not in repr(result)
    assert "PRIVATE-PROVIDER-ID" not in repr(result)
