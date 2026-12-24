from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.reporting_v2.renderers import browser_runtime


class _Page:
    async def set_content(self, html, wait_until):
        self.html = html
        self.wait_until = wait_until

    async def pdf(self, **kwargs):
        return b"%PDF-1.7\nTTL browser smoke-test PDF\n%%EOF"


class _Browser:
    version = "Chromium Test Fixture"

    def __init__(self):
        self.closed = False

    async def new_page(self):
        return _Page()

    async def close(self):
        self.closed = True


class _Chromium:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.options = None
        self.browser = None

    async def launch(self, **kwargs):
        self.options = kwargs
        if self.fail:
            raise RuntimeError("synthetic Chromium launch failure")
        self.browser = _Browser()
        return self.browser


class _PlaywrightManager:
    def __init__(self, chromium):
        self.context = SimpleNamespace(chromium=chromium)

    async def __aenter__(self):
        return self.context

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _fake_headless_shell(root: Path) -> Path:
    executable = (
        root
        / "chromium_headless_shell-1223"
        / "chrome-headless-shell-linux64"
        / "chrome-headless-shell"
    )
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_bytes(b"synthetic browser executable")
    executable.chmod(executable.stat().st_mode | 0o111)
    return executable


def test_playwright_browser_cache_uses_explicit_override(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "pw-cache"))
    assert browser_runtime.playwright_browser_cache_dir() == tmp_path / "pw-cache"


def test_playwright_browser_cache_defaults_to_home_cache(monkeypatch, tmp_path):
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    monkeypatch.setattr(browser_runtime.Path, "home", lambda: tmp_path)
    assert browser_runtime.playwright_browser_cache_dir() == tmp_path / ".cache" / "ms-playwright"


def test_find_chromium_headless_shell_returns_matching_executable(tmp_path):
    expected = _fake_headless_shell(tmp_path)
    assert browser_runtime.find_chromium_headless_shell(tmp_path) == expected


def test_startup_smoke_test_launches_chromium_and_emits_pdf(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    executable = _fake_headless_shell(tmp_path)
    chromium = _Chromium()
    monkeypatch.setattr(
        browser_runtime,
        "_load_async_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )

    result = asyncio.run(browser_runtime.ensure_chromium_runtime())

    assert result.executable_path == str(executable)
    assert result.chromium_version == "Chromium Test Fixture"
    assert result.smoke_pdf_bytes > 0
    assert chromium.options == {"headless": True}
    assert chromium.browser.closed is True


def test_startup_smoke_test_fails_if_headless_shell_is_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    chromium = _Chromium()
    monkeypatch.setattr(
        browser_runtime,
        "_load_async_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="headless-shell executable is missing",
    ):
        asyncio.run(browser_runtime.ensure_chromium_runtime())


def test_startup_smoke_test_reports_missing_linux_libraries(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    _fake_headless_shell(tmp_path)
    chromium = _Chromium(fail=True)
    monkeypatch.setattr(
        browser_runtime,
        "_load_async_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="failed its launch/PDF smoke test",
    ):
        asyncio.run(browser_runtime.ensure_chromium_runtime())


def test_runtime_error_detail_redacts_bearer_and_secret_values():
    error = browser_runtime.ChromiumRuntimeProvisionError(
        "Chromium unavailable",
        stage="chromium_launch_or_pdf_smoke_test",
        detail=(
            "launch failed Authorization: Bearer very-secret-token "
            "access_token=another-secret"
        ),
    )

    assert error.stage == "chromium_launch_or_pdf_smoke_test"
    assert "very-secret-token" not in error.detail
    assert "another-secret" not in error.detail
    assert "Authorization: [redacted]" in error.detail
    assert "access_token=[redacted]" in error.detail


def test_missing_shared_libraries_extracts_only_unresolved_library_names(
    monkeypatch, tmp_path
):
    executable = tmp_path / "chrome-headless-shell"

    class _Result:
        returncode = 0
        stdout = (
            "linux-vdso.so.1 (0x0000)\n"
            "libnss3.so => not found\n"
            "libatk-1.0.so.0 => /lib/libatk-1.0.so.0 (0x0000)\n"
            "libgbm.so.1 => not found\n"
        )

    monkeypatch.setattr(
        browser_runtime.subprocess,
        "run",
        lambda *args, **kwargs: _Result(),
    )

    assert browser_runtime._missing_shared_libraries(executable) == (
        "libgbm.so.1",
        "libnss3.so",
    )


def test_chromium_launch_error_records_runtime_stage_and_executable(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    executable = _fake_headless_shell(tmp_path)
    chromium = _Chromium(fail=True)
    monkeypatch.setattr(
        browser_runtime,
        "_load_async_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )
    monkeypatch.setattr(
        browser_runtime,
        "_missing_shared_libraries",
        lambda path: ("libnss3.so", "libgbm.so.1"),
    )

    with pytest.raises(browser_runtime.ChromiumRuntimeProvisionError) as captured:
        asyncio.run(browser_runtime.ensure_chromium_runtime())

    assert captured.value.stage == "chromium_launch_or_pdf_smoke_test"
    assert captured.value.executable_path == str(executable)
    assert captured.value.missing_libraries == ("libnss3.so", "libgbm.so.1")
    assert "missing_shared_libraries=libnss3.so, libgbm.so.1" in captured.value.detail



def test_runtime_installation_preflight_does_not_launch_chromium(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    executable = _fake_headless_shell(tmp_path)

    def unexpected_launch():
        raise AssertionError("Runtime preflight must not import or launch Chromium.")

    monkeypatch.setattr(browser_runtime, "_load_async_playwright", unexpected_launch)

    result = browser_runtime.verify_chromium_runtime_installed()

    assert result.executable_path == str(executable)
    assert result.chromium_version == "BUILD_PREFLIGHTED"
    assert result.smoke_pdf_bytes == 0


def test_runtime_installation_preflight_fails_if_browser_executable_is_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="headless-shell executable is missing",
    ):
        browser_runtime.verify_chromium_runtime_installed()
