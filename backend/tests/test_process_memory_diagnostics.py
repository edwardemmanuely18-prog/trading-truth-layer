from __future__ import annotations

from io import StringIO

from app import process_memory_diagnostics


def test_process_memory_snapshot_reads_resident_and_peak_rss(monkeypatch):
    monkeypatch.setattr(
        "builtins.open",
        lambda *args, **kwargs: StringIO(
            "Name:\tpython\nVmRSS:\t409600 kB\nVmHWM:\t512000 kB\n"
        ),
    )

    assert process_memory_diagnostics.process_memory_snapshot() == {
        "rss_mib": 400.0,
        "peak_rss_mib": 500.0,
    }


def test_process_memory_snapshot_degrades_without_procfs(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("procfs unavailable")

    monkeypatch.setattr("builtins.open", unavailable)
    assert process_memory_diagnostics.process_memory_snapshot() is None


def test_loaded_module_counts_do_not_import_modules(monkeypatch):
    monkeypatch.setattr(
        process_memory_diagnostics.sys,
        "modules",
        {
            "app.api.routes.dashboard": object(),
            "app.api.routes.public_trust_layer_v2": object(),
            "app.services.pdf.guidebooks.volume_1": object(),
            "app.services.claim_operations_v2.claim_service": object(),
            "app.services.trust_intelligence_v2.service": object(),
            "app.services.analytics_v2.analytics_service": object(),
            "app.services.performance_v2.performance_service": object(),
            "app.services.public_trust_layer_v2.services.profile": object(),
            "app.services.artifact_integrity_v2.provider": object(),
            "json": object(),
        },
    )

    assert process_memory_diagnostics.loaded_module_counts() == {
        "total": 10,
        "routes": 2,
        "pdf": 1,
        "claim_ops": 1,
        "trust_intelligence": 1,
        "analytics_v2": 1,
        "performance_v2": 1,
        "ptl": 2,
        "artifact_integrity": 1,
    }


def test_emit_process_memory_snapshot_reports_stage_rss_and_module_counts(
    monkeypatch,
    capsys,
):
    monkeypatch.setattr(
        process_memory_diagnostics,
        "process_memory_snapshot",
        lambda: {"rss_mib": 123.45, "peak_rss_mib": 130.0},
    )
    monkeypatch.setattr(
        process_memory_diagnostics,
        "loaded_module_counts",
        lambda: {"total": 100, "routes": 12, "pdf": 3},
    )

    report = process_memory_diagnostics.emit_process_memory_snapshot(
        "route imports loaded"
    )

    output = capsys.readouterr().out
    assert report["stage"] == "routeimportsloaded"
    assert report["memory"]["rss_mib"] == 123.45
    assert "stage=routeimportsloaded" in output
    assert "rss_mib=123.45" in output
    assert "pdf_modules=3" in output
