from __future__ import annotations

import asyncio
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


def test_reclaim_process_heap_skips_below_memory_threshold(monkeypatch):
    monkeypatch.setattr(
        memory_telemetry,
        "process_memory_snapshot",
        lambda: {"rss_mib": 459.9, "peak_rss_mib": 500.0},
    )

    def unexpected(*args, **kwargs):
        raise AssertionError("GC must not run below the memory threshold")

    monkeypatch.setattr(memory_telemetry.gc, "collect", unexpected)
    monkeypatch.setattr(memory_telemetry, "trim_process_heap", unexpected)

    assert memory_telemetry.reclaim_process_heap_if_needed(threshold_mib=460.0) is None


def test_reclaim_process_heap_collects_and_trims_above_memory_threshold(monkeypatch):
    samples = iter([
        {"rss_mib": 480.0, "peak_rss_mib": 500.0},
        {"rss_mib": 470.0, "peak_rss_mib": 500.0},
        {"rss_mib": 430.0, "peak_rss_mib": 500.0},
    ])
    monkeypatch.setattr(
        memory_telemetry,
        "process_memory_snapshot",
        lambda: next(samples),
    )
    monkeypatch.setattr(memory_telemetry.gc, "collect", lambda: 23)
    monkeypatch.setattr(memory_telemetry, "trim_process_heap", lambda: 1)

    report = memory_telemetry.reclaim_process_heap_if_needed(threshold_mib=460.0)

    assert report == {
        "threshold_mib": 460.0,
        "memory_before": {"rss_mib": 480.0, "peak_rss_mib": 500.0},
        "memory_before_heap_trim": {"rss_mib": 470.0, "peak_rss_mib": 500.0},
        "memory_after": {"rss_mib": 430.0, "peak_rss_mib": 500.0},
        "gc_collected_objects": 23,
        "heap_trim_result": 1,
    }


def test_ucs_read_middleware_reclaims_only_after_final_response_and_app_return(monkeypatch):
    order = []
    sent = []

    async def app(scope, receive, send):
        order.append("app-start")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"part-1", "more_body": True})
        await send({"type": "http.response.body", "body": b"part-2", "more_body": False})
        order.append("app-return")

    def reclaim(*, threshold_mib):
        order.append(("reclaim", threshold_mib))
        return {"memory_after": {"rss_mib": 430.0}}

    monkeypatch.setattr(memory_telemetry, "reclaim_process_heap_if_needed", reclaim)

    async def send(message):
        sent.append(message)

    middleware = memory_telemetry.UcsReadMemoryReclamationMiddleware(
        app,
        threshold_mib=460.0,
    )
    asyncio.run(
        middleware(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/workspaces/1/claims/50/ucs",
            },
            None,
            send,
        )
    )

    assert order == [
        "app-start",
        "app-return",
        ("reclaim", 460.0),
    ]
    assert sent == [
        {"type": "http.response.start", "status": 200, "headers": []},
        {"type": "http.response.body", "body": b"part-1", "more_body": True},
        {"type": "http.response.body", "body": b"part-2", "more_body": False},
    ]


def test_ucs_read_middleware_does_not_run_on_other_routes_or_methods(monkeypatch):
    calls = []

    async def app(scope, receive, send):
        calls.append((scope["method"], scope["path"]))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    def unexpected(*args, **kwargs):
        raise AssertionError("non-UCS read requests must not reclaim the heap")

    monkeypatch.setattr(memory_telemetry, "reclaim_process_heap_if_needed", unexpected)
    middleware = memory_telemetry.UcsReadMemoryReclamationMiddleware(app)

    async def send(message):
        return None

    async def run():
        await middleware(
            {"type": "http", "method": "GET", "path": "/api/workspaces/1/notifications/v2/inbox"},
            None,
            send,
        )
        await middleware(
            {"type": "http", "method": "POST", "path": "/api/workspaces/1/claims/50/ucs"},
            None,
            send,
        )

    asyncio.run(run())
    assert calls == [
        ("GET", "/api/workspaces/1/notifications/v2/inbox"),
        ("POST", "/api/workspaces/1/claims/50/ucs"),
    ]


def test_ucs_read_middleware_does_not_fail_completed_response_when_reclaim_errors(monkeypatch, capsys):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    def fail_reclamation(*args, **kwargs):
        raise RuntimeError("test-only allocator failure")

    monkeypatch.setattr(
        memory_telemetry,
        "reclaim_process_heap_if_needed",
        fail_reclamation,
    )
    sent = []

    async def send(message):
        sent.append(message)

    middleware = memory_telemetry.UcsReadMemoryReclamationMiddleware(app)
    asyncio.run(
        middleware(
            {"type": "http", "method": "GET", "path": "/api/workspaces/1/claims/50/ucs"},
            None,
            send,
        )
    )

    assert [message["type"] for message in sent] == [
        "http.response.start",
        "http.response.body",
    ]
    assert "POST_RESPONSE_MEMORY_RECLAIM_WARNING" in capsys.readouterr().out
