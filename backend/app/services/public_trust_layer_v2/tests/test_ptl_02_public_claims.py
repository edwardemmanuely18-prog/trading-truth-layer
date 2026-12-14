from __future__ import annotations

from datetime import datetime, timezone
import pytest

from app.services.public_trust_layer_v2.services import public_claims_service
from app.services.public_trust_layer_v2.services.public_claims_service import (
    PTLClaimSourceUnavailable,
    list_public_claim_records,
)
from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import SUMMARY_VALUE_LABELS


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.joins = []
        self.ordering = []

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def outerjoin(self, *criteria):
        self.joins.extend(criteria)
        return self

    def join(self, *criteria):
        self.joins.extend(criteria)
        return self

    def order_by(self, *criteria):
        self.ordering.extend(criteria)
        return self

    def group_by(self, *criteria):
        self.grouping = list(criteria)
        return self

    def all(self):
        return self.rows


class FakeDB:
    def __init__(self, responses):
        self.responses = list(responses)
        self.queries = []

    def query(self, *columns):
        rows = self.responses.pop(0) if self.responses else []
        query = FakeQuery(rows)
        self.queries.append((columns, query))
        return query


class FakeUCS:
    def __init__(self, page):
        self.page = page
        self.kwargs = None

    def list_claim_library_page(self, **kwargs):
        self.kwargs = kwargs
        return self.page


class ForbiddenFullResolver:
    """The directory may build a route but must never resolve full records."""

    @staticmethod
    def build_verification_path(certificate_id):
        return f"/verify/claim/{certificate_id}"

    def __init__(self, *args, **kwargs):
        raise AssertionError("The PTL directory must not instantiate the full verifier.")

    def resolve(self, certificate_id):
        raise AssertionError("The PTL directory must not hydrate a full verification record.")


AS_OF = datetime(2026, 11, 3, 10, 0, tzinfo=timezone.utc)
_DEFAULT_DIRECTORY_PROJECTION = object()


def claim(claim_id=101, version=3, **overrides):
    value = {
        "id": claim_id,
        "claim_number": claim_id - 96,
        "name": f"Claim {claim_id}",
        "claim_type": "TRADING",
        "pillar_number": 4,
        "version_number": version,
        "purpose": "Performance representation",
        "institutional_question": "Is the stated performance supported?",
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
        "claim_hash": f"hash-{claim_id}",
    }
    value.update(overrides)
    if value.get("claim_type") == "GOVERNANCE" and "pillar_number" not in overrides:
        value["pillar_number"] = 6
    return value


def library_page(*claims):
    return {
        "items": [{"claim": item} for item in claims],
        "filtered_total": len(claims),
        "has_next": False,
        "next_cursor": None,
    }


def snapshot_row(
    claim_id,
    version,
    certificate_id,
    *,
    verification=None,
    evidence=None,
    observed_scope=None,
    verified_at=None,
    published_at=None,
    locked_at=None,
    snapshot_id=None,
    generated_at=AS_OF,
    canonical_workspace_id=7,
    canonical_claim_id=None,
    canonical_version_number=None,
    canonical_lifecycle="LOCKED",
    canonical_visibility="PUBLIC",
    canonical_name=None,
    canonical_claim_type="TRADING",
    canonical_purpose="Performance representation",
    canonical_institutional_question="Is the stated performance supported?",
    directory_projection_override=_DEFAULT_DIRECTORY_PROJECTION,
    projection_version=2,
):
    verification_value = verification if verification is not None else {
        "certificate_id": certificate_id,
        "state": "PARTIAL",
        "band": "B",
        "score": 72,
        "maximum": 100,
        "version": "TVS-3",
        "generated_at": AS_OF.isoformat(),
        "limitations": ["One source limitation"],
        "notes": ["Canonical TVS result applies to this exact claim version."],
    }
    evidence_value = evidence if evidence is not None else {}
    observed_scope_value = observed_scope if observed_scope is not None else {}
    snapshot_identity = snapshot_id or f"ucs-snapshot-{claim_id}-v{version}"
    if directory_projection_override is _DEFAULT_DIRECTORY_PROJECTION:
        directory_projection = {
            "projection_version": projection_version,
            "workspace_id": canonical_workspace_id,
            "claim_id": claim_id,
            "version_number": version,
            "composite_snapshot_id": snapshot_identity,
            "generated_at": generated_at.isoformat() if hasattr(generated_at, "isoformat") else generated_at,
            "certificate_id": certificate_id,
            "verification": verification_value,
            "evidence": evidence_value,
            "observed_scope": {
                key: observed_scope_value.get(key)
                for key in (
                    "period_start",
                    "period_end",
                    "asset_classes",
                    "symbols",
                    "strategies",
                    "currencies",
                    "jurisdictions",
                    "evidence_types",
                )
            },
        }
    else:
        directory_projection = directory_projection_override
    return (
        claim_id,
        version,
        str(canonical_workspace_id),
        str(canonical_claim_id if canonical_claim_id is not None else claim_id),
        str(canonical_version_number if canonical_version_number is not None else version),
        canonical_lifecycle,
        canonical_visibility,
        verified_at.isoformat() if hasattr(verified_at, "isoformat") else verified_at,
        published_at.isoformat() if hasattr(published_at, "isoformat") else published_at,
        locked_at.isoformat() if hasattr(locked_at, "isoformat") else locked_at,
        canonical_name or f"Claim {claim_id}",
        canonical_claim_type,
        canonical_purpose,
        canonical_institutional_question,
        snapshot_identity,
        generated_at,
        directory_projection,
        f"revision-{claim_id}-v{version}",
        "REVISION",
        "CURRENT_HASH_MATCH",
        True,
        f"hash-{claim_id}",
        None, None, None, None, None,
        *([None] * len(SUMMARY_VALUE_LABELS)),
    )


def locator_row(certificate_id, workspace_id, claim_id, version):
    return (certificate_id, workspace_id, claim_id, version)


def test_directory_uses_two_batched_reads_and_preserves_canonical_projection(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    evidence = {
        "evidence_profile": {
            "registered_object_count": 12,
            "evidence_types": ["TRADE", "POSITION", "ACCOUNT", "ORDER"],
            "evidence_type_counts": {"TRADE": 5, "POSITION": 3, "ACCOUNT": 2, "ORDER": 2},
            "evidence_quality": "PARTIAL",
            "coverage": {
                "coverage_ratio": 0.9,
                "required_evidence_coverage_ratio": 0.8,
            },
        },
        "observed_scope": {"source_count": 2},
        "provenance": {"source_count": 99, "evidence_quality": "FALLBACK"},
    }
    observed_scope = {
        "period_start": "2025-01-01",
        "period_end": "2025-12-31",
        "asset_classes": ["METALS"],
        "symbols": ["XAUUSD"],
        "strategies": ["STRAT-A"],
        "currencies": ["USD"],
        "jurisdictions": ["GB"],
        "evidence_types": ["TRADE", "POSITION"],
    }
    db = FakeDB([
        [
            snapshot_row(
                101,
                3,
                "cert-001",
                evidence=evidence,
                observed_scope=observed_scope,
                projection_version=1,
                directory_projection_override={
                    "projection_version": 1,
                    "workspace_id": 7,
                    "claim_id": 101,
                    "version_number": 3,
                    "composite_snapshot_id": "ucs-snapshot-101-v3",
                    "generated_at": AS_OF.isoformat(),
                    "certificate_id": "cert-001",
                    "verification": {
                        "certificate_id": "cert-001",
                        "verification_state": "PARTIAL",
                        "verification_band": "B",
                        "verification_score": 72,
                        "verification_maximum": 100,
                        "version": "TVS-3",
                        "generated_at": AS_OF.isoformat(),
                        "limitations": ["One source limitation"],
                        "notes": ["Canonical TVS result applies to this exact claim version."],
                    },
                    "evidence": evidence,
                    "observed_scope": {
                        key: observed_scope.get(key)
                        for key in ("period_start", "period_end", "asset_classes", "symbols", "strategies", "currencies", "jurisdictions", "evidence_types")
                    },
                },
                verified_at=AS_OF,
                published_at=AS_OF,
                locked_at=AS_OF,
            ),
            snapshot_row(102, 1, None, verification={"verification_state": "UNAVAILABLE"}),
        ],
        [locator_row("cert-001", 7, 101, 3)],
    ])
    ucs = FakeUCS(library_page(claim(101), claim(102, 1, claim_type="GOVERNANCE")))

    result = list_public_claim_records(
        db,
        ucs=ucs,
        workspace_id=7,
        page_size=20,
        search="portfolio",
        claim_type="TRADING",
    )

    assert ucs.kwargs["lifecycle"] == "LOCKED"
    assert ucs.kwargs["visibility"] == "PUBLIC"
    assert ucs.kwargs["workspace_id"] == 7
    assert ucs.kwargs["claim_type"] == "TRADING"
    assert len(db.queries) == 2, "List work must stay bounded as claim count increases."
    # The directory query selects bounded JSON scalar paths from the exact
    # current snapshot; it never selects the entire bundle_json column.
    assert all(str(column).strip() != "ucs_claim_snapshot_current.bundle_json" for column in db.queries[0][0])
    assert all("claim_evidence_intelligence" not in str(column) for column in db.queries[1][0])
    assert any("public_claim_directory_projection_json" in str(column) for column in db.queries[0][0])
    assert any("public_claim_directory_projection_json" in str(column) for column in db.queries[1][0])
    assert len(db.queries[0][1].joins) == 4  # directory and current hash-matched snapshot, each with exact composite-key ON predicates
    assert len(db.queries[0][1].filters) == 4
    assert len(db.queries[1][1].filters) == 1

    first = result["items"][0]
    assert first["public_record_id"] == "cert-001"
    assert first["verification_path"] == "/verify/claim/cert-001"
    assert first["verification"]["available"] is True
    assert first["verification"]["state"] == "PARTIAL"
    assert first["verification"]["band"] == "B"
    assert first["verification"]["score"] == 72
    assert first["claim_lifecycle"]["verified_at"] == AS_OF.isoformat()
    assert first["claim_lifecycle"]["published_at"] == AS_OF.isoformat()
    assert first["claim_lifecycle"]["locked_at"] == AS_OF.isoformat()
    assert first["claim"]["pillar_number"] == 4
    assert first["claim_evidence_intelligence"]["availability"] == "NO_CURRENT_HASH_MATCH"
    assert first["observed_scope"]["scope_kind"] == "OBSERVED_EVIDENCE_SCOPE"
    assert first["observed_scope"]["symbols"] == ["XAUUSD"]
    assert first["evidence_basis"]["evidence_count"] == 12
    assert first["evidence_basis"]["evidence_type_count"] == 4
    assert first["evidence_basis"]["source_count"] == 2
    assert first["evidence_basis"]["coverage_ratio"] == 0.9
    assert first["evidence_basis"]["required_coverage_ratio"] == 0.8
    assert first["evidence_basis"]["quality"] == "PARTIAL"
    assert first["evidence_basis"]["condition_status"] == "NOT_CLASSIFIED_BY_PTL"
    assert first["verification"]["authority"] == "TVS"
    assert first["ptl_publication"]["status"] == "NOT_A_PTL_PUBLICATION"

    second = result["items"][1]
    assert second["public_record_id"] is None
    assert second["verification"]["available"] is False
    assert second["verification"]["state"] == "UNAVAILABLE"
    assert second["verification_path"] is None
    assert second["claim"]["pillar_number"] == 6
    assert second["claim_evidence_intelligence"]["availability"] == "NO_CURRENT_HASH_MATCH"
    assert result["ptl_publication_created"] is False
    assert result["external_access_enabled"] is False


def test_tvs_projection_uses_canonical_ucs_adapter_for_nested_certificate_shapes(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    verification = {
        "certificate_id": "cert-001",
        "tvs_version": "TVS-4",
        "result": {
            "verification_state": "VERIFIED",
            "verification_band": "A",
            "verification_score": 88,
            "verification_maximum": 100,
            "generated_at": AS_OF.isoformat(),
            "limitations": ["A canonical limitation"],
            "notes": ["TVS-issued result"],
        },
    }
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001", verification=verification, projection_version=1)],
        [locator_row("cert-001", 7, 101, 3)],
    ])
    ucs = FakeUCS(library_page(claim(101)))

    result = list_public_claim_records(db, ucs=ucs, workspace_id=7)
    projected = result["items"][0]["verification"]

    assert projected["available"] is True
    assert projected["state"] == "VERIFIED"
    assert projected["band"] == "A"
    assert projected["score"] == 88
    assert projected["maximum"] == 100
    assert projected["version"] == "TVS-4"
    assert projected["generated_at"] == AS_OF.isoformat()
    assert projected["limitations"] == ["A canonical limitation"]
    assert projected["notes"] == ["TVS-issued result"]
    assert len(db.queries) == 2


def test_legacy_direct_evidence_summary_preserves_explicit_canonical_type_count(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    evidence = {
        "evidence_count": 12,
        "evidence_type_count": 7,
        "source_count": 3,
        "coverage_ratio": 0.71,
        "required_evidence_coverage_ratio": 0.55,
        "evidence_quality": "PARTIAL",
    }
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001", evidence=evidence)],
        [locator_row("cert-001", 7, 101, 3)],
    ])
    ucs = FakeUCS(library_page(claim(101)))

    result = list_public_claim_records(db, ucs=ucs, workspace_id=7)
    basis = result["items"][0]["evidence_basis"]

    assert basis["evidence_count"] == 12
    assert basis["evidence_type_count"] == 7
    assert basis["source_count"] == 3
    assert basis["coverage_ratio"] == 0.71
    assert basis["required_coverage_ratio"] == 0.55
    assert basis["quality"] == "PARTIAL"


def test_compact_evidence_projection_preserves_unknown_values_and_explicit_zeroes():
    unknown = public_claims_service._evidence_basis_projection({
        "evidence": {
            "evidence_count": None,
            "evidence_type_count": None,
            "source_count": None,
            "coverage_ratio": None,
            "required_evidence_coverage_ratio": None,
            "evidence_quality": None,
        }
    })
    assert unknown["evidence_count"] is None
    assert unknown["evidence_type_count"] is None
    assert unknown["source_count"] is None
    assert unknown["coverage_ratio"] is None
    assert unknown["required_coverage_ratio"] is None
    assert unknown["quality"] is None

    observed_zero = public_claims_service._evidence_basis_projection({
        "evidence": {
            "evidence_count": 0,
            "evidence_type_count": 0,
            "source_count": 0,
            "coverage_ratio": 0.0,
            "required_evidence_coverage_ratio": 0.0,
            "evidence_quality": "UNAVAILABLE",
        }
    })
    assert observed_zero["evidence_count"] == 0
    assert observed_zero["evidence_type_count"] == 0
    assert observed_zero["source_count"] == 0
    assert observed_zero["coverage_ratio"] == 0.0
    assert observed_zero["required_coverage_ratio"] == 0.0
    assert observed_zero["quality"] == "UNAVAILABLE"


def test_certificate_locator_must_match_exact_workspace_claim_and_version(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001")],
        [locator_row("cert-001", 99, 101, 3)],
    ])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="outside the exact workspace claim version"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_same_certificate_on_another_version_is_not_resolved_to_the_wrong_version(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001")],
        [
            locator_row("cert-001", 7, 101, 4),
            locator_row("cert-001", 7, 101, 3),
        ],
    ])
    ucs = FakeUCS(library_page(claim(101, 3)))

    with pytest.raises(PTLClaimSourceUnavailable, match="outside the exact workspace claim version"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_ambiguous_top_version_certificate_locator_fails_closed(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001")],
        [
            locator_row("cert-001", 7, 101, 3),
            locator_row("cert-001", 8, 202, 3),
        ],
    ])
    ucs = FakeUCS(library_page(claim(101, 3)))

    with pytest.raises(PTLClaimSourceUnavailable, match="locator is ambiguous"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)



def test_canonical_claim_identity_must_match_relational_workspace_version(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([[
        snapshot_row(101, 3, "cert-001", canonical_workspace_id=99)
    ]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="canonical UCS claim identity does not match"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_canonical_claim_lifecycle_must_match_locked_public_projection(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([[
        snapshot_row(101, 3, "cert-001", canonical_visibility="PRIVATE")
    ]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="not LOCKED and PUBLIC"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_canonical_lifecycle_token_must_match_exact_public_verifier_state(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([[
        snapshot_row(101, 3, "cert-001", canonical_lifecycle="locked")
    ]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="not LOCKED and PUBLIC"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)

def test_unavailable_canonical_locator_never_creates_verification_link(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([
        [snapshot_row(101, 3, "cert-001")],
        [],
    ])
    ucs = FakeUCS(library_page(claim(101)))

    result = list_public_claim_records(db, ucs=ucs, workspace_id=7)
    record = result["items"][0]
    assert record["public_record_id"] == "cert-001"
    assert record["verification_path"] is None
    assert record["verification"]["available"] is False
    assert record["verification"]["state"] == "PARTIAL"
    assert record["verification"]["score"] == 72
    assert record["observed_scope"]["symbols"] == []


def test_verification_certificate_projection_must_match_bundle_certificate(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([
        [
            snapshot_row(
                101,
                3,
                "bundle-cert",
                verification={
                    "certificate_id": "different-cert",
                    "verification_state": "PARTIAL",
                },
            )
        ],
        [],
    ])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="does not match the canonical snapshot"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_directory_fails_closed_when_exact_snapshot_projection_is_missing(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([[
        snapshot_row(
            101,
            3,
            "cert-001",
            directory_projection_override=None,
        )
    ]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="directory projection does not match"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_directory_fails_closed_when_projection_snapshot_id_is_mismatched(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    row = snapshot_row(101, 3, "cert-001")
    projection = dict(row[16])
    projection["composite_snapshot_id"] = "different-snapshot"
    db = FakeDB([[(*row[:16], projection)]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="snapshot identity does not match"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_directory_fails_closed_when_projection_component_is_not_an_object(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    row = snapshot_row(101, 3, "cert-001")
    projection = dict(row[16])
    projection["evidence"] = ["not", "an", "object"]
    db = FakeDB([[(*row[:16], projection)]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="evidence component is invalid"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_directory_fails_closed_when_certificate_identity_is_internally_inconsistent(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    row = snapshot_row(101, 3, "cert-001")
    projection = dict(row[16])
    projection["certificate_id"] = "different-cert"
    db = FakeDB([[(*row[:16], projection)]])
    ucs = FakeUCS(library_page(claim(101)))

    with pytest.raises(PTLClaimSourceUnavailable, match="internally inconsistent"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_upstream_result_outside_locked_public_filter_is_rejected():
    db = FakeDB([[], []])
    ucs = FakeUCS(library_page(claim(101, visibility="PRIVATE")))
    with pytest.raises(PTLClaimSourceUnavailable, match="outside the LOCKED/PUBLIC filter"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7)


def test_invalid_claim_type_fails_closed_before_upstream_read():
    db = FakeDB([])
    ucs = FakeUCS(library_page())
    with pytest.raises(ValueError, match="Unsupported canonical claim type"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7, claim_type="NOT_A_CLAIM_TYPE")
    assert ucs.kwargs is None
    assert db.queries == []


def test_search_length_and_page_size_are_bounded_before_upstream_read():
    db = FakeDB([])
    ucs = FakeUCS(library_page())
    with pytest.raises(ValueError, match="page_size"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7, page_size=51)
    with pytest.raises(ValueError, match="200 characters"):
        list_public_claim_records(db, ucs=ucs, workspace_id=7, search="x" * 201)
    assert ucs.kwargs is None
    assert db.queries == []


def test_batch_read_count_does_not_grow_with_page_claim_count(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    claims = [claim(200 + index, 1) for index in range(20)]
    projection_rows = [
        snapshot_row(200 + index, 1, f"cert-{index:03d}")
        for index in range(20)
    ]
    locator_rows = [
        locator_row(f"cert-{index:03d}", 7, 200 + index, 1)
        for index in range(20)
    ]
    db = FakeDB([projection_rows, locator_rows])
    ucs = FakeUCS(library_page(*claims))

    result = list_public_claim_records(db, ucs=ucs, workspace_id=7, page_size=20)

    assert len(result["items"]) == 20
    assert len(db.queries) == 2
    assert all(item["verification"]["available"] is True for item in result["items"])


def test_no_certificate_uses_only_one_projection_read(monkeypatch):
    monkeypatch.setattr(
        public_claims_service,
        "PublicClaimVerificationService",
        ForbiddenFullResolver,
    )
    db = FakeDB([[
        snapshot_row(101, 3, None, verification={"verification_state": "UNAVAILABLE"}, projection_version=1)
    ]])
    ucs = FakeUCS(library_page(claim(101)))

    result = list_public_claim_records(db, ucs=ucs, workspace_id=7)

    assert len(db.queries) == 1
    assert result["items"][0]["verification"]["available"] is False
    assert result["items"][0]["verification_path"] is None


def test_artifact_service_snapshot_projection_compatibility_is_preserved():
    """The artifact service imports this narrow helper from this module."""
    verification = {
        "certificate_id": "cert-artifact-001",
        "verification_state": "PARTIAL",
        "verification_band": "B",
    }
    db = FakeDB([[
        (
            101,
            3,
            "ucs-snapshot-101-v3",
            AS_OF,
            verification,
            "revision-artifact-101-v3",
            "REVISION",
            "CURRENT_HASH_MATCH",
            True,
            "hash-101",
        )
    ]])

    result = public_claims_service._snapshot_verification_projections(
        db,
        workspace_id=7,
        claim_versions=((101, 3),),
    )

    assert result == {
        (101, 3): {
            "verification": verification,
            "composite_snapshot_id": "ucs-snapshot-101-v3",
            "snapshot_generated_at": AS_OF.isoformat(),
            "snapshot_revision_id": "revision-artifact-101-v3",
            "source_relation": "REVISION",
            "provenance_status": "CURRENT_HASH_MATCH",
            "is_current": True,
            "source_claim_hash": "hash-101",
        }
    }
    assert len(db.queries) == 1


def test_artifact_service_snapshot_projection_returns_empty_for_no_versions():
    db = FakeDB([])
    result = public_claims_service._snapshot_verification_projections(
        db,
        workspace_id=7,
        claim_versions=(),
    )
    assert result == {}
    assert db.queries == []


def test_claim_cei_summary_is_bound_to_exact_current_hash_matched_claim_version():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "101",
        "cei_claim_version": "3",
        "cei_composite_snapshot_id": "snapshot-101-v3",
        "decision_state": "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED",
        "decision_title": "Provisional - profile alignment required",
        "applicable_requirement_count": "3",
        "evaluated_applicable_requirement_count": "3",
        "requirements_with_evidence_gaps": "3",
        "key_findings_item_count": "4",
        "weaknesses_limitations_item_count": "7",
    }
    summary = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id="snapshot-101-v3",
        source_claim_hash="a" * 64,
        canonical_claim_hash="a" * 64,
        provenance_status="CURRENT_HASH_MATCH",
        values=values,
    )
    assert summary["availability"] == "CURRENT_HASH_MATCH"
    assert summary["decision_state"] == "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED"
    assert summary["applicable_requirement_count"] == 3
    assert summary["requirements_with_evidence_gaps"] == 3
    assert summary["sections"]["key_findings"]["item_count"] == 4
    assert summary["sections"]["weaknesses_limitations"]["item_count"] == 7

    stale = summary_from_values(workspace_id=7, claim_id=101, version_number=3)
    assert stale["availability"] == "NO_CURRENT_HASH_MATCH"
    assert stale["sections"] == {}

    mismatched = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9", composite_snapshot_id="snapshot-101-v3",
        source_claim_hash="a" * 64, canonical_claim_hash="a" * 64, provenance_status="CURRENT_HASH_MATCH",
        values={**values, "cei_claim_id": "102"},
    )
    assert mismatched["availability"] == "IDENTITY_MISMATCH"
    assert mismatched["decision_state"] is None


def test_profile_cei_summary_loader_accepts_revision_and_upstream_ids_with_canonical_hash():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        SUMMARY_VALUE_LABELS,
        load_claim_cei_summaries,
    )

    upstream_id = "ucs-v2:50:1:registry-workspace-1:claim-50:type-IDENTITY"
    revision_id = "ucs-v2r:50:1:df22ddce-483a-5683-88d0-1276f26730fc"
    source_hash = "4a514ef768d7feb5ade2a7140e3f9c93d5c1e7cb8e9cdaecddfac1ea27a3e4cf"
    scalar_values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "50",
        "cei_claim_version": "1",
        "cei_claim_type": "IDENTITY",
        "cei_composite_snapshot_id": upstream_id,
        "decision_state": "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED",
        "applicable_requirement_count": "3",
        "evaluated_applicable_requirement_count": "3",
        "requirements_with_evidence_gaps": "3",
    }
    row = (
        50, 1, "df22ddce-483a-5683-88d0-1276f26730fc", revision_id,
        source_hash, "CURRENT_HASH_MATCH", AS_OF, "IDENTITY", source_hash,
        *(scalar_values.get(label) for label in SUMMARY_VALUE_LABELS),
    )
    db = FakeDB([[row]])

    summaries = load_claim_cei_summaries(
        db, workspace_id=1, claim_versions=((50, 1),),
    )

    summary = summaries[(50, 1)]
    assert summary["availability"] == "CURRENT_HASH_MATCH"
    assert summary["decision_state"] == "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED"
    assert summary["applicable_requirement_count"] == 3
    assert summary["snapshot"]["composite_snapshot_id"] == revision_id
    assert summary["snapshot"]["upstream_composite_snapshot_id"] == upstream_id
    assert len(db.queries) == 1
    assert len(db.queries[0][1].joins) == 2  # one join(target, onclause) call in FakeQuery



def test_claim_cei_summary_accepts_only_exact_opaque_snapshot_identity():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    base = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "101",
        "cei_claim_version": "3",
    }
    exact = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-opaque-9",
        composite_snapshot_id="snapshot-101-v3",
        source_claim_hash="a" * 64, canonical_claim_hash="a" * 64,
        provenance_status="CURRENT_HASH_MATCH",
        values={**base, "cei_composite_snapshot_id": "snapshot-101-v3"},
    )
    assert exact["availability"] == "CURRENT_HASH_MATCH"

    revision_namespace = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="a" * 64, canonical_claim_hash="a" * 64,
        provenance_status="CURRENT_HASH_MATCH",
        values={**base, "cei_composite_snapshot_id": "ucs-v2r:101:3:revision-9"},
    )
    assert revision_namespace["availability"] == "IDENTITY_MISMATCH"


def test_claim_cei_summary_accepts_upstream_id_bound_to_claim_version_and_preserves_both_ids():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    upstream_id = "ucs-v2:101:3:registry-workspace-7:claim-101:type-TRADING"
    revision_id = "ucs-v2r:101:3:revision-9"
    values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "101",
        "cei_claim_version": "3",
        "cei_composite_snapshot_id": upstream_id,
        "decision_state": "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED",
    }
    result = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id=revision_id,
        source_claim_hash="c" * 64, canonical_claim_hash="c" * 64,
        provenance_status="CURRENT_HASH_MATCH", values=values,
    )

    assert result["availability"] == "CURRENT_HASH_MATCH"
    assert result["snapshot"]["composite_snapshot_id"] == revision_id
    assert result["snapshot"]["upstream_composite_snapshot_id"] == upstream_id


@pytest.mark.parametrize(
    "upstream_id",
    [
        "ucs-v2:102:3:registry-workspace-7:claim-101",
        "ucs-v2:101:2:registry-workspace-7:claim-101",
        "ucs-v2:101:3",
        "ucs-v2r:101:3:revision-9",
        "snapshot-101-v4",
        "",
    ],
)
def test_claim_cei_summary_rejects_invalid_upstream_claim_version_identity(upstream_id):
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "101",
        "cei_claim_version": "3",
        "cei_composite_snapshot_id": upstream_id,
    }
    result = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="d" * 64, canonical_claim_hash="d" * 64,
        provenance_status="CURRENT_HASH_MATCH", values=values,
    )
    assert result["availability"] == "IDENTITY_MISMATCH"
    assert result["sections"] == {}


def test_claim_cei_summary_rejects_canonical_claim_type_mismatch():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    result = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="a" * 64, canonical_claim_hash="a" * 64,
        canonical_claim_type="GOVERNANCE", provenance_status="CURRENT_HASH_MATCH",
        values={
            "cei_schema_version": "1.8.0",
            "cei_claim_id": "101",
            "cei_claim_version": "3",
            "cei_claim_type": "TRADING",
            "cei_composite_snapshot_id": "ucs-v2:101:3:registry-workspace-7:claim-101",
        },
    )
    assert result["availability"] == "IDENTITY_MISMATCH"
    assert result["decision_state"] is None


def test_claim_cei_summary_rejects_source_hash_that_differs_from_canonical_claim():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        summary_from_values,
    )

    result = summary_from_values(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="e" * 64, canonical_claim_hash="f" * 64,
        provenance_status="CURRENT_HASH_MATCH",
        values={
            "cei_schema_version": "1.8.0",
            "cei_claim_id": "101",
            "cei_claim_version": "3",
            "cei_composite_snapshot_id": "ucs-v2:101:3:registry-workspace-7:claim-101",
        },
    )
    assert result["availability"] == "NO_CURRENT_HASH_MATCH"
    assert result["decision_state"] is None


def test_portfolio_summary_uses_upstream_identity_and_current_hash_guards():
    from sqlalchemy.dialects import postgresql

    db = FakeDB([[(1, 1, 1, 1)]])
    summary = public_claims_service._portfolio_summary(db, workspace_id=7)
    valid_cei_expression = db.queries[0][0][3]
    compiled = str(valid_cei_expression.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    ))

    assert "split_part" in compiled
    assert "ucs-v2" in compiled
    assert "ucs-v2r" in compiled
    assert " OR " in compiled
    assert "NOT IN" in compiled
    assert "source_claim_hash" in compiled
    assert "claim_hash" in compiled
    assert "CURRENT_HASH_MATCH" in compiled
    assert summary["current_cei_projection_count"] == 1


def test_claim_cei_detail_projection_is_bounded_and_preserves_four_display_groups():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        project_claim_cei_detail,
    )

    cei = {
        "schema_version": "1.8.0",
        "engine_version": "1.8.0",
        "composite_snapshot_id": "ucs-v2:101:3:registry-workspace-7:claim-101:type-TRADING",
        "materialized_at": AS_OF.isoformat(),
        "claim": {"claim_id": 101, "version_number": 3, "claim_type": "TRADING"},
        "questions": {"canonical_question": "Canonical question", "effective_decision_question": "Effective question", "alignment_state": "ALIGNED"},
        "decision_summary": {"state": "MIXED_PROFILE_OUTCOMES", "title": "Mixed profile outcomes", "summary": "A bounded assessment.", "applicable_requirement_count": 3, "evaluated_applicable_requirement_count": 3, "requirements_with_missing_expected_classes": 3, "observed_registry_object_count": 68},
        "requirement_summary": {"profile_requirement_count": 3, "evaluated_requirement_count": 3, "not_evaluated_requirement_count": 0},
        "scope": {"declared_period": {"start": "2026-10-01", "end": "2026-10-31"}, "observed_evidence_period": {"start": "2026-10-21", "end": "2026-10-21"}},
        "requirement_assessments": [{"requirement_id": "REQ-1", "requirement_title": "Identity / access controls", "assessment_state": "NOT_SUPPORTED", "evidence_coverage": {"expected_class_count": 4, "observed_class_count": 0, "eligible_class_count": 0, "missing_expected_classes": ["USER", "ACCOUNT"]}}],
        "sections": {
            "key_findings": {"state": "MATERIALIZED", "item_count": 1, "items": [{"item_id": "F-1", "title": "Finding one", "text": "A claim-specific finding.", "registry_object_id": "DO_NOT_EXPOSE"}]},
            "strengths": {"state": "NO_QUALIFYING_ITEMS", "item_count": 0, "items": [], "empty_state_explanation": "No support gate met."},
            "weaknesses_limitations": {"state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Source gap", "limitation": "Expected class not represented."}]},
            "observed_controls": {"state": "NO_QUALIFYING_ITEMS", "item_count": 0, "items": []},
            "observed_risks": {"state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Risk candidate", "status": "REVIEW_REQUIRED"}]},
            "revalidation_impact": {"state": "NO_QUALIFYING_ITEMS", "item_count": 0, "items": []},
            "trust_drivers": {"state": "NO_QUALIFYING_ITEMS", "item_count": 0, "items": []},
            "revalidation_triggers": {"state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Scheduled review", "status": "CONFIGURED_NOT_OBSERVED"}]},
            "evidence_timeline": {"state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Filing receipt", "event_type": "SOURCE_OBSERVATION"}]},
            "relationship_dependencies": {"state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Lineage dependency"}]},
        },
        "follow_up_actions": [{"action_id": "A-1", "title": "Acquire missing Registry evidence", "status": "OPEN"}],
        "revalidation": {"temporal_state": "REVIEW_REQUIRED", "revalidation_required": True},
        "evidence_timeline": {"items": [{"title": "Filing receipt", "event_type": "SOURCE_OBSERVATION"}], "display_timezone": "UTC"},
        "relationship_dependencies": {"evidence_backed_edges": [{"title": "Lineage edge", "registry_object_id": "DO_NOT_EXPOSE"}], "graph_summary": {"node_count": 3, "edge_count": 2, "unresolved_candidate_edge_count": 1}, "boundary": "Candidates do not establish a relationship."},
    }
    result = project_claim_cei_detail(
        cei, workspace_id=7, claim_id=101, version_number=3, claim={"claim_id": 101, "claim_type": "TRADING"},
        snapshot_revision_id="revision-9", composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="b" * 64, generated_at=AS_OF,
    )
    assert result["availability"] == "AVAILABLE"
    assert result["snapshot"]["composite_snapshot_id"] == "ucs-v2r:101:3:revision-9"
    assert result["snapshot"]["upstream_composite_snapshot_id"] == "ucs-v2:101:3:registry-workspace-7:claim-101:type-TRADING"
    assert set(result["groups"]) == {"assessment", "decision_intelligence", "evidence_quality", "continuous_assurance"}
    assert result["groups"]["decision_intelligence"]["key_findings"]["item_count"] == 1
    assert result["groups"]["continuous_assurance"]["follow_up_actions"]["item_count"] == 1
    assert "registry_object_id" not in result["groups"]["decision_intelligence"]["key_findings"]["items"][0]
    relationship_projection = result["groups"]["continuous_assurance"]["relationship_dependencies"]
    assert "graph" not in relationship_projection
    assert "graph_summary" in relationship_projection
    assert relationship_projection["graph_summary"]["node_count"] == 3


def test_claim_cei_detail_rejects_upstream_snapshot_id_for_another_claim_version():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        project_claim_cei_detail,
    )

    result = project_claim_cei_detail(
        {
            "schema_version": "1.8.0",
            "composite_snapshot_id": "ucs-v2:102:3:registry-workspace-7:claim-101",
            "claim": {"claim_id": 101, "version_number": 3},
        },
        workspace_id=7, claim_id=101, version_number=3,
        claim={"claim_id": 101},
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="a" * 64, generated_at=AS_OF,
    )
    assert result["availability"] == "IDENTITY_MISMATCH"
    assert result["groups"] == {}


def test_claim_cei_detail_rejects_claim_type_mismatch_when_canonical_type_is_known():
    from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
        project_claim_cei_detail,
    )

    result = project_claim_cei_detail(
        {
            "schema_version": "1.8.0",
            "composite_snapshot_id": "ucs-v2:101:3:registry-workspace-7:claim-101",
            "claim": {"claim_id": 101, "version_number": 3, "claim_type": "TRADING"},
        },
        workspace_id=7, claim_id=101, version_number=3,
        claim={"claim_id": 101, "claim_type": "GOVERNANCE"},
        snapshot_revision_id="revision-9",
        composite_snapshot_id="ucs-v2r:101:3:revision-9",
        source_claim_hash="a" * 64, generated_at=AS_OF,
    )
    assert result["availability"] == "IDENTITY_MISMATCH"
    assert result["groups"] == {}
