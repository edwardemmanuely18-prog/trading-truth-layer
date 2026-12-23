from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.reporting_v2.renderers import browser_runtime


class _Page:
    def set_content(self, html, wait_until):
        self.html = html
        self.wait_until = wait_until

    def pdf(self, **kwargs):
        return b"%PDF-1.7\nTTL browser smoke-test PDF\n%%EOF"


class _Browser:
    version = "Chromium Test Fixture"

    def __init__(self):
        self.closed = False

    def new_page(self):
        return _Page()

    def close(self):
        self.closed = True


class _Chromium:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.options = None
        self.browser = None

    def launch(self, **kwargs):
        self.options = kwargs
        if self.fail:
            raise RuntimeError("synthetic Chromium launch failure")
        self.browser = _Browser()
        return self.browser


class _PlaywrightManager:
    def __init__(self, chromium):
        self.context = SimpleNamespace(chromium=chromium)

    def __enter__(self):
        return self.context

    def __exit__(self, exc_type, exc, tb):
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


def test_missing_chromium_is_installed_and_smoke_tested(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    chromium = _Chromium()
    monkeypatch.setattr(
        browser_runtime,
        "_load_sync_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )
    commands = []

    def fake_run(command, **kwargs):
        commands.append((command, kwargs))
        _fake_headless_shell(tmp_path)
        return subprocess.CompletedProcess(command, 0, stdout="installed", stderr="")

    monkeypatch.setattr(browser_runtime.subprocess, "run", fake_run)

    result = browser_runtime.ensure_chromium_runtime()

    assert result.executable_path.endswith(
        "chromium_headless_shell-1223/chrome-headless-shell-linux64/chrome-headless-shell"
    )
    assert result.chromium_version == "Chromium Test Fixture"
    assert result.smoke_pdf_bytes > 0
    assert chromium.options == {"headless": True}
    assert chromium.browser.closed is True
    assert len(commands) == 1
    assert commands[0][0][-3:] == ["install", "chromium", "--only-shell"]
    assert commands[0][1]["timeout"] == 300


def test_existing_chromium_skips_download_and_runs_smoke_test(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    _fake_headless_shell(tmp_path)
    chromium = _Chromium()
    monkeypatch.setattr(
        browser_runtime,
        "_load_sync_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )

    def unexpected_download(*args, **kwargs):
        raise AssertionError("Existing Chromium must be reused.")

    monkeypatch.setattr(browser_runtime.subprocess, "run", unexpected_download)

    result = browser_runtime.ensure_chromium_runtime()
    assert result.smoke_pdf_bytes > 0
    assert chromium.browser.closed is True


def test_chromium_installation_nonzero_exit_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    chromium = _Chromium()
    monkeypatch.setattr(
        browser_runtime,
        "_load_sync_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )
    monkeypatch.setattr(
        browser_runtime.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="synthetic download failure"
        ),
    )

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="installation failed",
    ):
        browser_runtime.ensure_chromium_runtime()


def test_chromium_installation_timeout_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.setattr(
        browser_runtime,
        "_load_sync_playwright",
        lambda: lambda: _PlaywrightManager(_Chromium()),
    )

    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(browser_runtime.subprocess, "run", timeout)

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="exceeded its startup timeout",
    ):
        browser_runtime.ensure_chromium_runtime()


def test_chromium_launch_failure_is_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    _fake_headless_shell(tmp_path)
    chromium = _Chromium(fail=True)
    monkeypatch.setattr(
        browser_runtime,
        "_load_sync_playwright",
        lambda: lambda: _PlaywrightManager(chromium),
    )

    with pytest.raises(
        browser_runtime.ChromiumRuntimeProvisionError,
        match="failed its launch/PDF smoke test",
    ):
        browser_runtime.ensure_chromium_runtime()
