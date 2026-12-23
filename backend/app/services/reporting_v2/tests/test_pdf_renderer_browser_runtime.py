from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.reporting_v2.renderers import pdf_renderer


def test_render_service_uses_application_local_browser_path_on_render(monkeypatch):
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    monkeypatch.setattr(
        pdf_renderer,
        "__file__",
        "/opt/render/project/src/backend/app/services/reporting_v2/renderers/pdf_renderer.py",
    )

    pdf_renderer._configure_playwright_browser_path()

    assert pdf_renderer.os.environ["PLAYWRIGHT_BROWSERS_PATH"] == (
        "/opt/render/project/src/backend/.playwright-browsers"
    )


def test_missing_render_chromium_headless_shell_is_installed_once(tmp_path, monkeypatch):
    browser_path = tmp_path / "playwright-browsers"
    executable = (
        browser_path
        / "chromium_headless_shell-1223"
        / "chrome-headless-shell-linux64"
        / "chrome-headless-shell"
    )
    calls = []

    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(browser_path))

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_bytes(b"test-browser-binary")
        return subprocess.CompletedProcess(command, 0, stdout="installed", stderr="")

    monkeypatch.setattr(pdf_renderer.subprocess, "run", fake_run)

    pdf_renderer._ensure_playwright_chromium_headless_shell(executable)
    pdf_renderer._ensure_playwright_chromium_headless_shell(executable)

    assert executable.is_file()
    assert len(calls) == 1
    assert calls[0][0][-3:] == ["install", "chromium", "--only-shell"]
    assert calls[0][1]["env"]["PLAYWRIGHT_BROWSERS_PATH"] == str(browser_path)
    assert calls[0][1]["timeout"] == 300


def test_existing_chromium_headless_shell_is_not_reinstalled(tmp_path, monkeypatch):
    executable = tmp_path / "chromium" / "chrome-headless-shell"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"existing-browser")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))

    def unexpected_install(*args, **kwargs):
        raise AssertionError("Installed Chromium must be reused.")

    monkeypatch.setattr(pdf_renderer.subprocess, "run", unexpected_install)

    pdf_renderer._ensure_playwright_chromium_headless_shell(executable)


def test_local_default_playwright_cache_is_not_modified(tmp_path, monkeypatch):
    executable = tmp_path / "missing" / "chrome-headless-shell"
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)

    def unexpected_install(*args, **kwargs):
        raise AssertionError("Local default Playwright cache must remain caller-managed.")

    monkeypatch.setattr(pdf_renderer.subprocess, "run", unexpected_install)

    pdf_renderer._ensure_playwright_chromium_headless_shell(executable)
    assert not executable.exists()


def test_failed_chromium_installation_is_reported_as_renderer_runtime_error(
    tmp_path, monkeypatch
):
    executable = tmp_path / "chromium" / "chrome-headless-shell"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.setattr(
        pdf_renderer.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="download failed"
        ),
    )

    with pytest.raises(
        pdf_renderer.PDFRendererRuntimeError,
        match="still unavailable after provisioning",
    ):
        pdf_renderer._ensure_playwright_chromium_headless_shell(executable)
