from __future__ import annotations

from app.services.institutional_evidence_connectivity import performance_diagnostics


def test_performance_logger_emits_when_explicitly_enabled(monkeypatch, capsys):
    monkeypatch.setattr(performance_diagnostics, "_PERF_ENABLED", True)
    logger = performance_diagnostics.get_performance_logger("test.enabled")

    logger.info("TTL_PERF event=test_probe elapsed_ms=1.250")

    captured = capsys.readouterr()
    assert "TTL_PERF event=test_probe elapsed_ms=1.250" in captured.err


def test_performance_logger_is_silent_when_disabled(monkeypatch, capsys):
    monkeypatch.setattr(performance_diagnostics, "_PERF_ENABLED", False)
    logger = performance_diagnostics.get_performance_logger("test.disabled")

    logger.info("TTL_PERF event=must_not_emit")
    logger.warning("TTL_PERF event=must_not_emit_warning")

    captured = capsys.readouterr()
    assert "TTL_PERF event=must_not_emit" not in captured.err
