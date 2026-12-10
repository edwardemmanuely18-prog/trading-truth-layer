from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from app.services.provider_reporting_engine.models import AcquisitionMethod, ReportRequest, ReportArtifact
from app.services.provider_reporting_engine.registry import reporting_provider_registry
from app.services.provider_reporting_engine.direct_account_sources import report_artifact_from_bytes


def test_all_initial_adapters_have_direct_acquisition():
    seen = set()
    for provider_id in reporting_provider_registry.providers():
        adapter = reporting_provider_registry.get(provider_id)
        if id(adapter) in seen:
            continue
        seen.add(id(adapter))
        assert callable(getattr(adapter, "acquire_direct", None))


def test_all_initial_report_definitions_have_machine_path():
    seen = set()
    for provider_id in reporting_provider_registry.providers():
        adapter = reporting_provider_registry.get(provider_id)
        if id(adapter) in seen:
            continue
        seen.add(id(adapter))
        for report in adapter.reports:
            assert (
                AcquisitionMethod.API_REPORTING in report.acquisition_methods
                or AcquisitionMethod.OAUTH_REPORTING_API in report.acquisition_methods
                or AcquisitionMethod.SFTP in report.acquisition_methods
                or AcquisitionMethod.PORTAL_EXPORT in report.acquisition_methods
            )


def test_exact_bytes_are_hashed_and_preserved():
    payload = b"provider-report-bytes\n123\n"
    request = ReportRequest(
        connection_id="1:test",
        provider_id="mt5",
        report_id="mt5_trading_report",
        workspace_id=1,
        acquisition_method=AcquisitionMethod.API_REPORTING,
    )
    artifact = report_artifact_from_bytes(
        request=request,
        content=payload,
        filename="provider-report.json",
        mime_type="application/json",
        source_kind="AUTHENTICATED_PROVIDER_ACCOUNT_RUNTIME",
        source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
        provider_account_id="123",
    )
    assert artifact.content == payload
    assert artifact.sha256 == hashlib.sha256(payload).hexdigest()
    assert artifact.immutable is True
    assert artifact.user_mediated is False
    assert artifact.metadata["direct_from_authenticated_account"] is True


def test_report_artifact_new_requires_acquisition_method():
    request = ReportRequest(
        connection_id="1:test",
        provider_id="mt5",
        report_id="mt5_trading_report",
        workspace_id=1,
        acquisition_method=AcquisitionMethod.API_REPORTING,
    )
    artifact = ReportArtifact.new(
        request=request,
        content=b"x",
        filename="x.json",
        mime_type="application/json",
        user_mediated=False,
    )
    assert artifact.acquisition_method is AcquisitionMethod.API_REPORTING
