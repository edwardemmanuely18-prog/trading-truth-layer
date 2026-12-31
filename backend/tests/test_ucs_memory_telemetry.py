from __future__ import annotations

from io import StringIO
from types import SimpleNamespace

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
            "Name:\tpython\nVmRSS:\t409600 kB\nVmHWM:\t512000 kB\n"
        ),
    )

    result = memory_telemetry.process_memory_snapshot()

    assert result == {"rss_mib": 400.0, "peak_rss_mib": 500.0}


def test_process_memory_snapshot_degrades_gracefully_without_procfs(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("procfs is unavailable")

    monkeypatch.setattr("builtins.open", unavailable)
    assert memory_telemetry.process_memory_snapshot() is None



def test_trim_process_heap_calls_glibc_malloc_trim_on_linux(monkeypatch):
    calls = []

    class FakeMallocTrim:
        argtypes = None
        restype = None

        def __call__(self, pad):
            calls.append(pad)
            return 1

    malloc_trim = FakeMallocTrim()
    monkeypatch.setattr(memory_telemetry.sys, "platform", "linux")
    monkeypatch.setattr(
        memory_telemetry.ctypes,
        "CDLL",
        lambda name: SimpleNamespace(malloc_trim=malloc_trim),
    )

    assert memory_telemetry.trim_process_heap() == 1
    assert calls == [0]
    assert malloc_trim.argtypes == [memory_telemetry.ctypes.c_size_t]
    assert malloc_trim.restype is memory_telemetry.ctypes.c_int


def test_trim_process_heap_is_noop_outside_linux(monkeypatch):
    def unexpected_library_load(*args, **kwargs):
        raise AssertionError("non-Linux platforms must not load libc")

    monkeypatch.setattr(memory_telemetry.sys, "platform", "darwin")
    monkeypatch.setattr(memory_telemetry.ctypes, "CDLL", unexpected_library_load)

    assert memory_telemetry.trim_process_heap() is None


def test_trim_process_heap_degrades_gracefully_when_glibc_symbol_is_unavailable(monkeypatch):
    loaded = []

    def library_without_trim(name):
        loaded.append(name)
        return SimpleNamespace()

    monkeypatch.setattr(memory_telemetry.sys, "platform", "linux")
    monkeypatch.setattr(memory_telemetry.ctypes, "CDLL", library_without_trim)

    assert memory_telemetry.trim_process_heap() is None
    assert loaded == [None, "libc.so.6"]


def test_trim_process_heap_degrades_gracefully_when_libc_cannot_be_loaded(monkeypatch):
    monkeypatch.setattr(memory_telemetry.sys, "platform", "linux")

    def unavailable(*args, **kwargs):
        raise OSError("libc is unavailable")

    monkeypatch.setattr(memory_telemetry.sys, "platform", "linux")
    monkeypatch.setattr(memory_telemetry.ctypes, "CDLL", unavailable)

    assert memory_telemetry.trim_process_heap() is None
