from app.services.public_trust_layer_v2.services import public_claims_service as service


def _claim(*, lifecycle="LOCKED", visibility="PUBLIC", claim_id=101, version=1, claim_hash=None):
    return {
        "claim_id": claim_id,
        "version_number": version,
        "lifecycle": lifecycle,
        "visibility": visibility,
        "claim_hash": claim_hash or ("a" * 64),
    }


def _snapshot(*, claim_hash=None, certificate_id="certificate-101"):
    return {
        "is_current": True,
        "provenance_status": "CURRENT_HASH_MATCH",
        "source_claim_hash": claim_hash or ("a" * 64),
        "verification": {"certificate_id": certificate_id},
        "snapshot_revision_id": "snapshot-revision-101",
        "composite_snapshot_id": "composite-snapshot-101",
        "snapshot_generated_at": "2026-12-14T18:00:00Z",
        "current_snapshot_revision_id": "snapshot-revision-101",
        "current_composite_snapshot_id": "composite-snapshot-101",
        "current_source_claim_hash": claim_hash or ("a" * 64),
        "current_snapshot_generated_at": "2026-12-14T18:00:00Z",
        "current_provenance_status": "CURRENT_HASH_MATCH",
    }


def test_institutional_tvs_availability_requires_exact_current_hash_and_certificate_locator(monkeypatch):
    requested = {}
    monkeypatch.setattr(
        service,
        "_snapshot_public_claim_projections",
        lambda _db, **kwargs: requested.update(kwargs) or {(101, 1): _snapshot()},
    )
    monkeypatch.setattr(
        service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda _db, **kwargs: ({"certificate-101": (7, 101, 1)}, frozenset()),
    )
    monkeypatch.setattr(
        service.PublicClaimVerificationService,
        "build_verification_path",
        staticmethod(lambda certificate_id: f"/public/verify/ucs/{certificate_id}"),
    )

    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(),)
    )

    summary = result[(101, 1)]
    assert requested["workspace_id"] == 7
    assert requested["claim_versions"] == ((101, 1),)
    assert summary["availability"] == "CANONICAL_VERIFICATION_AVAILABLE"
    assert summary["authority"] == "TVS"
    assert summary["verification_path"] == "/public/verify/ucs/certificate-101"
    assert summary["snapshot"]["provenance_status"] == "CURRENT_HASH_MATCH"
    assert "state" not in summary and "band" not in summary and "score" not in summary


def test_draft_private_claim_is_outside_ptl02_scope_not_a_negative_tvs_result(monkeypatch):
    def unexpected_snapshot_read(*_args, **_kwargs):
        raise AssertionError("Draft/private claims must not enter the PTL-02 TVS directory projection")

    monkeypatch.setattr(service, "_snapshot_public_claim_projections", unexpected_snapshot_read)
    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(lifecycle="DRAFT", visibility="PRIVATE"),)
    )

    summary = result[(101, 1)]
    assert summary["availability"] == "NOT_IN_LOCKED_PUBLIC_SCOPE"
    assert "not a negative TVS result" in summary["notice"]
    assert summary["verification_path"] is None


def test_tvs_availability_fails_closed_on_snapshot_hash_mismatch(monkeypatch):
    monkeypatch.setattr(
        service,
        "_snapshot_public_claim_projections",
        lambda _db, **_kwargs: {(101, 1): _snapshot(claim_hash="b" * 64)},
    )
    monkeypatch.setattr(
        service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Locator must not be queried after hash mismatch")),
    )

    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(),)
    )

    assert result[(101, 1)]["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert "snapshot hashes do not both match" in result[(101, 1)]["notice"]


def test_tvs_availability_fails_closed_when_certificate_locator_resolves_to_another_version(monkeypatch):
    monkeypatch.setattr(
        service,
        "_snapshot_public_claim_projections",
        lambda _db, **_kwargs: {(101, 1): _snapshot()},
    )
    monkeypatch.setattr(
        service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda _db, **_kwargs: ({"certificate-101": (7, 101, 2)}, frozenset()),
    )

    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(),)
    )

    assert result[(101, 1)]["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert "could not be resolved uniquely" in result[(101, 1)]["notice"]


def test_tvs_availability_fails_closed_when_available_revision_is_not_the_current_ucs_snapshot(monkeypatch):
    mismatched = _snapshot()
    mismatched["current_snapshot_revision_id"] = "different-current-revision"
    monkeypatch.setattr(
        service,
        "_snapshot_public_claim_projections",
        lambda _db, **_kwargs: {(101, 1): mismatched},
    )
    monkeypatch.setattr(
        service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("TVS locator must not run for a non-current revision")),
    )

    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(),)
    )

    assert result[(101, 1)]["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert "current immutable UCS snapshot" in result[(101, 1)]["notice"]


def test_tvs_availability_fails_closed_when_current_ucs_hash_differs_from_available_revision(monkeypatch):
    mismatched = _snapshot()
    mismatched["current_source_claim_hash"] = "b" * 64
    monkeypatch.setattr(
        service,
        "_snapshot_public_claim_projections",
        lambda _db, **_kwargs: {(101, 1): mismatched},
    )
    monkeypatch.setattr(
        service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("TVS locator must not run for a current-snapshot hash mismatch")),
    )

    result = service.load_institutional_claim_tvs_availability_summaries(
        object(), workspace_id=7, claims=(_claim(),)
    )

    assert result[(101, 1)]["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert "snapshot hashes do not both match" in result[(101, 1)]["notice"]
