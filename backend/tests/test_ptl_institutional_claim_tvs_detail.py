from __future__ import annotations

from app.services.public_trust_layer_v2.services import public_claims_service as service


def test_institutional_tvs_detail_uses_exact_version_and_canonical_verification_projection(monkeypatch):
    requested = []
    library_claim = {
        "id": 701,
        "claim_number": 17,
        "name": "Institution source claim",
        "claim_type": "IDENTITY",
        "pillar_number": 1,
        "version_number": 3,
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
        "claim_hash": "a" * 64,
    }
    projection = {
        "certificate_id": "TVS-CERT-701",
        "verification": {
            "certificate_id": "TVS-CERT-701",
            "state": "VERIFIED",
            "band": "A",
            "score": 95,
            "maximum": 100,
            "version": "TVS-2",
            "limitations": [],
            "notes": [],
        },
        "snapshot_revision_id": "revision-3",
        "current_snapshot_revision_id": "revision-3",
        "composite_snapshot_id": "snapshot-3",
        "current_composite_snapshot_id": "snapshot-3",
        "provenance_status": "CURRENT_HASH_MATCH",
        "current_provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
        "current_source_claim_hash": "a" * 64,
    }
    canonical = {
        "verification": {
            "available": True,
            "certificate_id": "TVS-CERT-701",
            "state": "VERIFIED",
            "band": "A",
            "score": 95,
            "maximum": 100,
            "limitations": [],
            "notes": [],
        },
        "verification_path": "/api/public/verify/ucs/TVS-CERT-701",
        "canonical_snapshot": {"is_current": True, "provenance_status": "CURRENT_HASH_MATCH"},
    }

    def read_snapshot(db, *, workspace_id, claim_versions):
        requested.append((workspace_id, claim_versions))
        return {(701, 3): projection}

    from app.services.public_trust_layer_v2.services import commercial_entitlements
    monkeypatch.setattr(commercial_entitlements, "entitlements_v2_enabled", lambda: False)
    monkeypatch.setattr(service, "_snapshot_public_claim_projections", read_snapshot)
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda db, *, certificate_ids: ({"TVS-CERT-701": (44, 701, 3)}, frozenset()),
    )
    monkeypatch.setattr(service, "_project_public_claim", lambda **kwargs: canonical)

    result = service.get_institutional_claim_tvs_detail(
        object(),
        workspace_id=44,
        library_claim=library_claim,
    )

    assert requested == [(44, ((701, 3),))]
    assert result["availability"] == "CANONICAL_VERIFICATION_AVAILABLE"
    assert result["authority"] == "TVS"
    assert result["verification"]["score"] == 95
    assert result["verification_path"] == canonical["verification_path"]


def test_institutional_tvs_detail_withholds_stale_or_hash_mismatched_snapshot(monkeypatch):
    library_claim = {
        "id": 701,
        "version_number": 3,
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
        "claim_hash": "a" * 64,
    }
    projection = {
        "certificate_id": "TVS-CERT-701",
        "verification": {"certificate_id": "TVS-CERT-701", "state": "VERIFIED"},
        "snapshot_revision_id": "revision-old",
        "current_snapshot_revision_id": "revision-new",
        "composite_snapshot_id": "snapshot-3",
        "current_composite_snapshot_id": "snapshot-3",
        "provenance_status": "CURRENT_HASH_MATCH",
        "current_provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
        "current_source_claim_hash": "a" * 64,
    }
    from app.services.public_trust_layer_v2.services import commercial_entitlements
    monkeypatch.setattr(commercial_entitlements, "entitlements_v2_enabled", lambda: False)
    monkeypatch.setattr(service, "_snapshot_public_claim_projections", lambda *args, **kwargs: {(701, 3): projection})
    monkeypatch.setattr(
        service,
        "_locate_public_verification_records",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("A stale snapshot must not reach certificate resolution")),
    )
    result = service.get_institutional_claim_tvs_detail(
        object(),
        workspace_id=44,
        library_claim=library_claim,
    )
    assert result["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert result["verification"]["available"] is False


def test_institutional_tvs_detail_does_not_query_non_locked_public_versions(monkeypatch):
    from app.services.public_trust_layer_v2.services import commercial_entitlements
    monkeypatch.setattr(commercial_entitlements, "entitlements_v2_enabled", lambda: False)

    def forbidden(*args, **kwargs):
        raise AssertionError("A non-LOCKED/PUBLIC claim must not trigger TVS projection reads")

    monkeypatch.setattr(service, "_snapshot_public_claim_projections", forbidden)
    result = service.get_institutional_claim_tvs_detail(
        object(),
        workspace_id=44,
        library_claim={
            "id": 701,
            "version_number": 1,
            "lifecycle": "DRAFT",
            "visibility": "PRIVATE",
        },
    )

    assert result["availability"] == "NOT_IN_LOCKED_PUBLIC_SCOPE"
    assert result["authority"] == "TVS"
    assert result["verification"]["available"] is False
