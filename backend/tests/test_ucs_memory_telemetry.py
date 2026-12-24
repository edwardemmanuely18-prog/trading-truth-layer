from __future__ import annotations

from io import StringIO

from app.services.claim_operations_v2 import memory_telemetry


def test_process_memory_snapshot_converts_linux_status_kib_to_mib(monkeypatch):
    class FakeFile(StringIO):
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            self.close()
            return False

    monkeypatch.setattr(
        "builtins.open",
        lambda *args, **kwargs: FakeFile(
            "Name:\\tpython\\nVmRSS:\\t409600 kB\\nVmHWM:\\t512000 kB\\n"
        ),
    )

    result = memory_telemetry.process_memory_snapshot()

    assert result == {"rss_mib": 400.0, "peak_rss_mib": 500.0}


def test_process_memory_snapshot_degrades_gracefully_without_procfs(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("procfs is unavailable")

    monkeypatch.setattr("builtins.open", unavailable)
    assert memory_telemetry.process_memory_snapshot() is None
