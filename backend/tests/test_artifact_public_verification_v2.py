from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services.artifact_integrity_v2.public_verification import (
    PublicArtifactVerificationValidationError,
    _CERTIFICATE_RE,
    _aware_datetime,
    _validate_reason,
    _event_hash,
    _public_verification_enabled,
)


def test_canonical_certificate_id_contract():
    assert _CERTIFICATE_RE.fullmatch("TVS2-c7c08ef4cd494f6daf6d2d436b187ffa")
    assert not _CERTIFICATE_RE.fullmatch("TVS2-short")


def test_grant_reason_is_required_and_bounded():
    assert _validate_reason("Authorized integrity proof review") == "Authorized integrity proof review"
    with pytest.raises(PublicArtifactVerificationValidationError):
        _validate_reason(" ")
    with pytest.raises(PublicArtifactVerificationValidationError):
        _validate_reason("x" * 501)


def test_expiry_parser_requires_timezone_aware_value():
    assert _aware_datetime(datetime(2026, 11, 30, tzinfo=timezone.utc), "expires_at").utcoffset().total_seconds() == 0
    with pytest.raises(ValueError, match="timezone-aware"):
        _aware_datetime("2026-11-30T10:00:00", "expires_at")


def test_public_verification_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", raising=False)
    assert _public_verification_enabled() is False


def test_public_verification_requires_exact_explicit_enable(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENFORCE")
    assert _public_verification_enabled() is False
    monkeypatch.setenv("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "ENABLED")
    assert _public_verification_enabled() is True


def test_event_hash_is_reproducible_from_persisted_event_fields():
    verification_id = UUID("7d3f6b26-6f6c-4bb3-86a4-a5ad08d7e872")
    event_id = UUID("8f1fd6e0-12dd-4fd1-9cc6-1aa3d2d27ea8")
    first = _event_hash(
        workspace_id=7,
        event_id=event_id,
        verification_id=verification_id,
        certificate_id="TVS2-c7c08ef4cd494f6daf6d2d436b187ffa",
        event_type="ISSUED",
        reason="Approved proof verification",
        actor_user_id=9,
    )
    second = _event_hash(
        workspace_id=7,
        event_id=event_id,
        verification_id=verification_id,
        certificate_id="TVS2-c7c08ef4cd494f6daf6d2d436b187ffa",
        event_type="ISSUED",
        reason="Approved proof verification",
        actor_user_id=9,
    )
    assert first == second
    assert len(first) == 64


def test_artifact_verification_reference_requires_random_uuid4():
    from uuid import uuid1, uuid4
    from app.services.artifact_integrity_v2.public_verification import _validate_verification_reference

    reference = uuid4()
    assert _validate_verification_reference(str(reference)) == reference
    assert _validate_verification_reference(None) is None
    with pytest.raises(PublicArtifactVerificationValidationError, match="UUIDv4"):
        _validate_verification_reference(str(uuid1()))
    with pytest.raises(PublicArtifactVerificationValidationError, match="canonical UUID"):
        _validate_verification_reference("not-a-uuid")


def test_event_hash_supports_artifact_proof_without_certificate():
    event_id = UUID("8f1fd6e0-12dd-4fd1-9cc6-1aa3d2d27ea8")
    verification_id = UUID("7d3f6b26-6f6c-4bb3-86a4-a5ad08d7e872")
    digest = _event_hash(
        workspace_id=7,
        event_id=event_id,
        verification_id=verification_id,
        certificate_id=None,
        event_type="ISSUED",
        reason="Automatic report artifact proof enrollment",
        actor_user_id=9,
    )
    assert len(digest) == 64
    assert digest == _event_hash(
        workspace_id=7,
        event_id=event_id,
        verification_id=verification_id,
        certificate_id=None,
        event_type="ISSUED",
        reason="Automatic report artifact proof enrollment",
        actor_user_id=9,
    )
