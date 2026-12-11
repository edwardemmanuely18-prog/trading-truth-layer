from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.public_trust_layer_v2.services import artifact_service


class _FakeSession:
    def __init__(self, events, *, refresh_error=None, commit_error=None):
        self.events = events
        self.refresh_error = refresh_error
        self.commit_error = commit_error

    def flush(self):
        self.events.append("flush")

    def refresh(self, row):
        self.events.append("refresh")
        if self.refresh_error is not None:
            raise self.refresh_error

    def commit(self):
        self.events.append("commit")
        if self.commit_error is not None:
            raise self.commit_error


def _commit_args(commit_state):
    return {
        "workspace_id": 1,
        "artifact_id": uuid4(),
        "artifact_version": 1,
        "artifact_type": "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "commit_state": commit_state,
    }


def test_commit_boundary_prepares_response_before_commit(monkeypatch):
    events = []
    db = _FakeSession(events)
    row = SimpleNamespace(artifact_id=uuid4())
    commit_state = {"attempted": False}

    def serialize(_row):
        events.append("serialize")
        return {"artifact_status": "GENERATED_INTERNAL_PREVIEW"}

    monkeypatch.setattr(artifact_service, "_serialize", serialize)

    result = artifact_service._commit_artifact_response(
        db, row, **_commit_args(commit_state)
    )

    assert events == ["flush", "refresh", "serialize", "commit"]
    assert result["artifact_status"] == "GENERATED_INTERNAL_PREVIEW"
    assert commit_state["attempted"] is True


def test_uncertain_commit_failure_never_deletes_stored_artifact(monkeypatch):
    events = []
    commit_error = RuntimeError("simulated connection loss during COMMIT")
    db = _FakeSession(events, commit_error=commit_error)
    row = SimpleNamespace(artifact_id=uuid4())
    commit_state = {"attempted": False}
    deleted = []

    monkeypatch.setattr(
        artifact_service,
        "_serialize",
        lambda _row: {"artifact_status": "GENERATED_INTERNAL_PREVIEW"},
    )
    monkeypatch.setattr(
        artifact_service,
        "_delete_uncommitted_legacy_artifact",
        lambda key: deleted.append(key),
    )

    with pytest.raises(RuntimeError, match="connection loss during COMMIT"):
        artifact_service._commit_artifact_response(
            db, row, **_commit_args(commit_state)
        )

    assert commit_state["attempted"] is True

    artifact_service._cleanup_artifact_only_before_commit(
        "reports/example/v1/report.pdf",
        commit_attempted=commit_state["attempted"],
        workspace_id=1,
        artifact_id=row.artifact_id,
        artifact_version=1,
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
    )

    assert deleted == []
    assert events == ["flush", "refresh", "commit"]


def test_precommit_failure_allows_cleanup_of_uncommitted_local_artifact(monkeypatch):
    events = []
    db = _FakeSession(
        events,
        refresh_error=RuntimeError("simulated precommit refresh failure"),
    )
    row = SimpleNamespace(artifact_id=uuid4())
    commit_state = {"attempted": False}
    deleted = []

    monkeypatch.setattr(
        artifact_service,
        "_serialize",
        lambda _row: pytest.fail("Serialization must not run when refresh fails"),
    )
    monkeypatch.setattr(
        artifact_service,
        "_delete_uncommitted_legacy_artifact",
        lambda key: deleted.append(key),
    )

    with pytest.raises(RuntimeError, match="precommit refresh failure"):
        artifact_service._commit_artifact_response(
            db, row, **_commit_args(commit_state)
        )

    assert commit_state["attempted"] is False

    artifact_service._cleanup_artifact_only_before_commit(
        "reports/example/v1/report.pdf",
        commit_attempted=commit_state["attempted"],
        workspace_id=1,
        artifact_id=row.artifact_id,
        artifact_version=1,
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
    )

    assert deleted == ["reports/example/v1/report.pdf"]
    assert events == ["flush", "refresh"]


def test_commit_boundary_is_used_by_bundle_and_pdf_paths():
    from pathlib import Path

    service_path = (
        Path(__file__).resolve().parents[4]
        / "app/services/public_trust_layer_v2/services/artifact_service.py"
    )
    source = service_path.read_text(encoding="utf-8")

    assert source.count("return _commit_artifact_response(") == 2
    assert source.count("_cleanup_artifact_only_before_commit(") == 3
    assert 'commit_attempted=commit_state["attempted"]' in source
    assert "db.commit()\n        db.refresh(row)" not in source
    assert "PTL_ARTIFACT_COMMIT_BOUNDARY_FIX_1_0_0" in source
