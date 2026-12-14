from __future__ import annotations

from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.provider_reporting_engine.artifact_integrity_bridge import (
    ProviderReportingLegacyArtifactStorage,
    register_provider_report_artifact,
    resolve_provider_reporting_artifact_classification,
)
from app.services.provider_reporting_engine.exceptions import ProviderReportingArtifactIntegrityError
from app.services.provider_reporting_engine.models import AcquisitionMethod, ReportArtifact, ReportRequest


class FakeRuntime:
    workspace_id = 17

    def __init__(self, fail_commit=False):
        self.request = None
        self.commits = 0
        self.rollbacks = 0
        self.fail_commit = fail_commit

    def register(self, request):
        self.request = request
        return SimpleNamespace(
            artifact_id=uuid4(),
            artifact_version=1,
            registration_key=uuid4(),
            manifest_sha256=sha256(b"signed-manifest").hexdigest(),
        )

    def commit_integrity(self):
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("commit failed")

    def rollback_integrity(self):
        self.rollbacks += 1


def _inputs():
    content = b"provider-report-content"
    artifact = ReportArtifact.new(
        provider_id="sample_broker",
        report_id="account_statement",
        connection_id="provider-connection-1",
        acquisition_method=AcquisitionMethod.API_REPORTING,
        content=content,
        filename="statement.csv",
        mime_type="text/csv",
        user_mediated=False,
    )
    request = ReportRequest(
        connection_id="provider-connection-1",
        provider_id="sample_broker",
        report_id="account_statement",
        workspace_id=17,
        acquisition_method=AcquisitionMethod.API_REPORTING,
        parameters={"provider_source_context_id": "psc-123"},
    )
    return request, artifact


def test_bridge_registers_original_bytes_and_keeps_source_and_aiv2_identity_distinct():
    request, artifact = _inputs()
    runtime = FakeRuntime()

    lineage = register_provider_report_artifact(
        runtime,
        report_request=request,
        artifact=artifact,
        reporting_connection_id="reporting-connection-1",
        actor_user_id=29,
        classification="CONFIDENTIAL",
    )

    assert runtime.commits == 1
    assert runtime.rollbacks == 0
    assert runtime.request.workspace_id == 17
    assert runtime.request.producer_domain == "PROVIDER_REPORTING"
    assert runtime.request.producer_kind == "RAW_PROVIDER_REPORT"
    assert runtime.request.producer_artifact_ref == artifact.artifact_id
    assert runtime.request.content == artifact.content
    assert runtime.request.source_lineage == ()
    assert lineage["source_artifact_id"] == artifact.artifact_id
    assert lineage["source_artifact_sha256"] == artifact.sha256
    assert lineage["artifact_integrity_artifact_id"] != artifact.artifact_id
    assert lineage["provider_connection_id"] == request.connection_id
    assert lineage["reporting_connection_id"] == "reporting-connection-1"
    assert lineage["provider_source_context_id"] == "psc-123"


def test_bridge_rejects_runtime_workspace_mismatch_before_registration():
    request, artifact = _inputs()
    runtime = FakeRuntime()
    runtime.workspace_id = 18
    with pytest.raises(ProviderReportingArtifactIntegrityError, match="workspace"):
        register_provider_report_artifact(
            runtime,
            report_request=request,
            artifact=artifact,
            reporting_connection_id="reporting-connection-1",
            actor_user_id=29,
            classification="INTERNAL",
        )
    assert runtime.request is None
    assert runtime.commits == 0


def test_bridge_rolls_back_integrity_session_when_commit_fails():
    request, artifact = _inputs()
    runtime = FakeRuntime(fail_commit=True)
    with pytest.raises(ProviderReportingArtifactIntegrityError, match="durably registered"):
        register_provider_report_artifact(
            runtime,
            report_request=request,
            artifact=artifact,
            reporting_connection_id="reporting-connection-1",
            actor_user_id=29,
            classification="INTERNAL",
        )
    assert runtime.commits == 1
    assert runtime.rollbacks == 1


def test_classification_is_explicit_and_fail_closed():
    assert resolve_provider_reporting_artifact_classification(
        {"TTL_PROVIDER_REPORTING_ARTIFACT_CLASSIFICATION": "restricted"}
    ) == "RESTRICTED"
    with pytest.raises(ProviderReportingArtifactIntegrityError, match="must be explicitly set"):
        resolve_provider_reporting_artifact_classification({})


def test_legacy_storage_adapter_has_no_writable_or_fallback_legacy_store():
    storage = ProviderReportingLegacyArtifactStorage()
    with pytest.raises(FileNotFoundError):
        storage.get("legacy-key")
    with pytest.raises(ProviderReportingArtifactIntegrityError):
        storage.delete("legacy-key")


def test_bridge_rejects_path_like_filename_without_sanitizing_it():
    request, artifact = _inputs()
    artifact.filename = "../statement.csv"
    runtime = FakeRuntime()
    with pytest.raises(ProviderReportingArtifactIntegrityError, match="leaf filename"):
        register_provider_report_artifact(
            runtime,
            report_request=request,
            artifact=artifact,
            reporting_connection_id="reporting-connection-1",
            actor_user_id=29,
            classification="INTERNAL",
        )
    assert runtime.request is None


def test_engine_fails_closed_in_enforce_mode_without_runtime(monkeypatch):
    from app.services.provider_reporting_engine.engine import ProviderReportingEngine

    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    engine = ProviderReportingEngine()
    request = ReportRequest(
        connection_id="provider-connection-1",
        provider_id="sample_broker",
        report_id="account_statement",
        workspace_id=17,
        acquisition_method=AcquisitionMethod.API_REPORTING,
    )
    with pytest.raises(ProviderReportingArtifactIntegrityError, match="ENFORCE mode"):
        engine.acquire(request)
