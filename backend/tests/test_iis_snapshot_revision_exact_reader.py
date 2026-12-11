from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.investigation_center_v2.integrations.ucs_analysis import (
    UCSAnalysisAdapter,
    UCSAnalysisUnavailable,
)
from app.services.investigation_center_v2.services.canonical_subject_resolution import (
    CanonicalSubjectResolutionError,
    _verify_exact_claim,
)


class _Rows:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _MappedResult:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return _Rows(self._row)


class _Db:
    def __init__(self, row):
        self.row = row
        self.sql = None
        self.params = None
        self.calls = 0

    def execute(self, statement, params=None):
        self.calls += 1
        self.sql = str(statement)
        self.params = params or {}
        return _MappedResult(self.row)


def _revision_row():
    return {
        "workspace_id": 17,
        "claim_id": 81,
        "version_number": 3,
        "composite_snapshot_id": "ucs-v2r:81:3:revision-a",
        "evidence_snapshot_id": "evidence-a",
        "performance_snapshot_id": "performance-a",
        "verification_snapshot_id": "verification-a",
        "generated_at": datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc),
        "bundle_json": {
            "performance_meta": {"snapshot_id": "performance-a"},
            "verification_meta": {"certificate_id": "verification-a"},
        },
        "trust_projection_json": {"projection_version": "13"},
        "snapshot_revision_id": "revision-uuid-a",
        "revision_number": 4,
        "source_claim_hash": "a" * 64,
        "snapshot_storage_kind": "REVISION",
        "exact_match_count": 1,
    }


def _canonical_claim_row(storage_kind="REVISION"):
    row = {
        "claim_id": 81,
        "workspace_id": 17,
        "version_number": 3,
        "claim_type": "INSTITUTIONAL_TRUST",
        "name": "Exact historical claim",
        "lifecycle": "LOCKED",
        "claim_hash": "current-claim-hash",
        "composite_snapshot_id": "ucs-v2r:81:3:revision-a",
        "generated_at": datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc),
        "snapshot_storage_kind": storage_kind,
        "snapshot_revision_id": "revision-uuid-a" if storage_kind == "REVISION" else None,
        "revision_number": 4 if storage_kind == "REVISION" else None,
        "source_claim_hash": "b" * 64 if storage_kind == "REVISION" else None,
        "exact_match_count": 1,
    }
    return row


def test_iis_exact_analysis_load_prefers_exact_revision_and_preserves_revision_provenance():
    db = _Db(_revision_row())
    snapshot = UCSAnalysisAdapter.load_exact(
        db,
        workspace_id=17,
        claim_id=81,
        version_number=3,
        composite_snapshot_id="ucs-v2r:81:3:revision-a",
    )

    assert snapshot["snapshot_storage_kind"] == "REVISION"
    assert snapshot["snapshot_revision_id"] == "revision-uuid-a"
    assert snapshot["revision_number"] == 4
    assert snapshot["source_claim_hash"] == "a" * 64
    assert snapshot["composite_snapshot_id"] == "ucs-v2r:81:3:revision-a"
    assert snapshot["trust_projection_json"]["projection_version"] == "13"
    assert "public.ucs_claim_snapshot_revisions" in db.sql
    assert "public.ucs_claim_snapshots" in db.sql
    assert "composite_snapshot_id=:snapshot_id" in db.sql
    assert db.params == {
        "workspace_id": 17,
        "claim_id": 81,
        "version_number": 3,
        "snapshot_id": "ucs-v2r:81:3:revision-a",
    }
    assert db.calls == 1


def test_iis_exact_analysis_load_keeps_legacy_exact_reference_compatible():
    legacy = _revision_row()
    legacy.update({
        "snapshot_revision_id": None,
        "revision_number": None,
        "source_claim_hash": None,
        "snapshot_storage_kind": "LEGACY",
    })
    db = _Db(legacy)
    snapshot = UCSAnalysisAdapter.load_exact(
        db,
        workspace_id=17,
        claim_id=81,
        version_number=3,
        composite_snapshot_id="ucs-v2r:81:3:revision-a",
    )
    assert snapshot["snapshot_storage_kind"] == "LEGACY"
    assert snapshot["snapshot_revision_id"] is None
    assert snapshot["source_claim_hash"] is None
    assert snapshot["composite_snapshot_id"] == "ucs-v2r:81:3:revision-a"


def test_iis_exact_analysis_refuses_ambiguous_same_id_across_storage_relations():
    row = _revision_row()
    row["exact_match_count"] = 2
    with pytest.raises(UCSAnalysisUnavailable, match="ambiguous"):
        UCSAnalysisAdapter.load_exact(
            _Db(row),
            workspace_id=17,
            claim_id=81,
            version_number=3,
            composite_snapshot_id="ucs-v2r:81:3:revision-a",
        )


def test_iis_exact_analysis_does_not_fall_back_when_exact_revision_payload_is_invalid():
    row = _revision_row()
    row["bundle_json"] = "{not-json"
    db = _Db(row)
    with pytest.raises(UCSAnalysisUnavailable, match="valid JSON"):
        UCSAnalysisAdapter.load_exact(
            db,
            workspace_id=17,
            claim_id=81,
            version_number=3,
            composite_snapshot_id="ucs-v2r:81:3:revision-a",
        )
    assert db.calls == 1


def test_canonical_iis_claim_subject_resolves_exact_revision_without_latest_substitution():
    db = _Db(_canonical_claim_row("REVISION"))
    verified = _verify_exact_claim(
        db,
        workspace_id=17,
        claim_id=81,
        claim_version=3,
        composite_snapshot_id="ucs-v2r:81:3:revision-a",
    )

    assert verified["composite_snapshot_id"] == "ucs-v2r:81:3:revision-a"
    assert verified["snapshot_storage_kind"] == "REVISION"
    assert verified["snapshot_revision_id"] == "revision-uuid-a"
    assert verified["snapshot_revision_number"] == 4
    assert verified["source_claim_hash"] == "b" * 64
    assert "public.ucs_claim_snapshot_revisions" in db.sql
    assert "public.ucs_claim_snapshots" in db.sql
    assert "r.composite_snapshot_id=:snapshot_id" in db.sql
    assert "ORDER BY source_priority" in db.sql
    assert db.calls == 1


def test_canonical_iis_claim_subject_preserves_exact_legacy_reference():
    verified = _verify_exact_claim(
        _Db(_canonical_claim_row("LEGACY")),
        workspace_id=17,
        claim_id=81,
        claim_version=3,
        composite_snapshot_id="ucs-v2r:81:3:revision-a",
    )
    assert verified["snapshot_storage_kind"] == "LEGACY"
    assert verified["snapshot_revision_id"] is None
    assert verified["source_claim_hash"] is None


def test_canonical_iis_claim_subject_rejects_cross_storage_duplicate_exact_ids():
    row = _canonical_claim_row("REVISION")
    row["exact_match_count"] = 2
    with pytest.raises(CanonicalSubjectResolutionError, match="ambiguous"):
        _verify_exact_claim(
            _Db(row),
            workspace_id=17,
            claim_id=81,
            claim_version=3,
            composite_snapshot_id="ucs-v2r:81:3:revision-a",
        )


def test_canonical_iis_claim_subject_keeps_exact_workspace_claim_version_and_id_parameters():
    db = _Db(_canonical_claim_row("REVISION"))
    _verify_exact_claim(
        db,
        workspace_id=17,
        claim_id=81,
        claim_version=3,
        composite_snapshot_id="ucs-v2r:81:3:revision-a",
    )
    assert db.params == {
        "workspace_id": 17,
        "claim_id": 81,
        "claim_version": 3,
        "snapshot_id": "ucs-v2r:81:3:revision-a",
    }
