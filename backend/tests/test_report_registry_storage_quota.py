from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.report_registry import registry
from app.services.report_registry.models import ReportType


class _DB:
    def __init__(self, events):
        self.events = events

    def commit(self):
        self.events.append("db.commit")

    def rollback(self):
        self.events.append("db.rollback")


class _Repository:
    def __init__(self, db):
        self.db = db

    def create(self, *, report, report_title, report_version="1.0",
               claim_id=None, generated_by=None, commit=True):
        self.db.events.append(("repository.create", commit, report_title, report_version))
        return report


def test_legacy_report_registration_reserves_before_storage_and_commits_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    events: list[object] = []
    db = _DB(events)
    content = b"%PDF-1.7\nquota-test"
    stored_path = tmp_path / "INV-TEST-001.pdf"

    def reserve(_db, **kwargs):
        events.append((
            "reserve",
            kwargs["workspace_id"],
            kwargs["report_id"],
            len(kwargs["pdf_bytes"]),
        ))
        return {"usage_reservation_id": "reservation-1", "reservation_status": "reserved"}

    def store(**kwargs):
        events.append(("store", len(kwargs["pdf_bytes"])))
        stored_path.write_bytes(kwargs["pdf_bytes"])
        return SimpleNamespace(
            storage_key="INV-TEST-001.pdf",
            file_name=kwargs["file_name"],
            absolute_path=stored_path,
        )

    def commit_storage(_db, **kwargs):
        events.append(("settle", kwargs["reservation"]["usage_reservation_id"], len(kwargs["pdf_bytes"])))
        return {"reservation_status": "committed", "idempotent_replay": False}

    monkeypatch.setattr(registry, "generate_report_id", lambda _kind: "INV-TEST-001")
    monkeypatch.setattr(registry, "reserve_report_pdf_storage", reserve)
    monkeypatch.setattr(registry, "store_report", store)
    monkeypatch.setattr(registry, "commit_report_pdf_storage", commit_storage)
    monkeypatch.setattr(registry, "ReportRegistryRepository", _Repository)

    result = registry.register_report(
        db=db,
        report_type=ReportType.INVESTIGATION,
        workspace_id=17,
        file_name="investigation.pdf",
        pdf_bytes=content,
        metadata={"report_title": "Investigation"},
    )

    assert result.report_id == "INV-TEST-001"
    assert result.file_size == len(content)
    assert stored_path.exists()
    assert events == [
        ("reserve", 17, "INV-TEST-001", len(content)),
        ("store", len(content)),
        ("repository.create", False, "Investigation", "1.0"),
        ("settle", "reservation-1", len(content)),
        "db.commit",
    ]


def test_report_quota_rejection_happens_before_local_storage_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    events: list[str] = []
    db = _DB(events)

    def reject(_db, **_kwargs):
        events.append("reserve.rejected")
        raise RuntimeError("quota_exceeded:quota.storage.bytes")

    def store(**_kwargs):
        events.append("store")
        raise AssertionError("report bytes must not be stored after quota rejection")

    monkeypatch.setattr(registry, "generate_report_id", lambda _kind: "INV-TEST-002")
    monkeypatch.setattr(registry, "reserve_report_pdf_storage", reject)
    monkeypatch.setattr(registry, "store_report", store)

    with pytest.raises(RuntimeError, match="quota.storage.bytes"):
        registry.register_report(
            db=db,
            report_type=ReportType.INVESTIGATION,
            workspace_id=17,
            file_name="investigation.pdf",
            pdf_bytes=b"%PDF-1.7\nquota-test",
        )

    assert events == ["reserve.rejected"]
    assert list(tmp_path.iterdir()) == []


def test_report_registration_removes_unpublished_file_on_precommit_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    events: list[str] = []
    db = _DB(events)
    stored_path = tmp_path / "INV-TEST-003.pdf"

    monkeypatch.setattr(registry, "generate_report_id", lambda _kind: "INV-TEST-003")
    monkeypatch.setattr(
        registry,
        "reserve_report_pdf_storage",
        lambda _db, **_kwargs: {"usage_reservation_id": "reservation-3", "reservation_status": "reserved"},
    )

    def store(**kwargs):
        stored_path.write_bytes(kwargs["pdf_bytes"])
        return SimpleNamespace(
            storage_key="INV-TEST-003.pdf",
            file_name=kwargs["file_name"],
            absolute_path=stored_path,
        )

    class _FailingRepository:
        def __init__(self, _db):
            pass

        def create(self, **_kwargs):
            raise RuntimeError("registry_insert_failed")

    monkeypatch.setattr(registry, "store_report", store)
    monkeypatch.setattr(registry, "ReportRegistryRepository", _FailingRepository)

    with pytest.raises(RuntimeError, match="registry_insert_failed"):
        registry.register_report(
            db=db,
            report_type=ReportType.INVESTIGATION,
            workspace_id=17,
            file_name="investigation.pdf",
            pdf_bytes=b"%PDF-1.7\nquota-test",
        )

    assert events == ["db.rollback"]
    assert not stored_path.exists()
