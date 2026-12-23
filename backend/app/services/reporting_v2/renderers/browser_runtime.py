from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ChromiumRuntimeProvisionError(RuntimeError):
    """Raised when the pinned Playwright Chromium runtime cannot be provisioned."""


@dataclass(frozen=True, slots=True)
class ChromiumRuntimeStatus:
    executable_path: str
    chromium_version: str
    smoke_pdf_bytes: int


def playwright_browser_cache_dir() -> Path:
    """Resolve Playwright's configured or default Linux browser cache."""
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".cache" / "ms-playwright"


def find_chromium_headless_shell(browser_root: str | Path | None = None) -> Path | None:
    """Find the exact headless-shell executable used by Playwright's default launch."""
    root = Path(browser_root) if browser_root is not None else playwright_browser_cache_dir()
    candidates = sorted(
        root.glob(
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
        )
    )
    return candidates[-1] if candidates else None


def _load_sync_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ChromiumRuntimeProvisionError(
            "The pinned Playwright Python package is unavailable."
        ) from exc
    return sync_playwright


def ensure_chromium_runtime(*, install_timeout_seconds: int = 300) -> ChromiumRuntimeStatus:
    """Install and smoke-test Playwright's pinned headless shell during app startup.

    This is called before FastAPI startup completes, never from an HTTP report
    request. The default Render cache is /opt/render/.cache/ms-playwright.
    """
    sync_playwright = _load_sync_playwright()
    browser_root = playwright_browser_cache_dir()
    executable = find_chromium_headless_shell(browser_root)

    if executable is None:
        command = [
            sys.executable,
            "-m",
            "playwright",
            "install",
            "chromium",
            "--only-shell",
        ]
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=install_timeout_seconds,
                env=os.environ.copy(),
            )
        except subprocess.TimeoutExpired as exc:
            raise ChromiumRuntimeProvisionError(
                "Playwright Chromium installation exceeded its startup timeout."
            ) from exc
        except Exception as exc:
            raise ChromiumRuntimeProvisionError(
                "Playwright Chromium installation could not be started."
            ) from exc

        if completed.returncode != 0:
            raise ChromiumRuntimeProvisionError(
                f"Playwright Chromium installation failed (exit_code={completed.returncode})."
            )
        executable = find_chromium_headless_shell(browser_root)

    if executable is None or not executable.is_file():
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell executable is still missing after installation."
        )

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(
                    "<!doctype html><html><body>TTL PDF renderer readiness check</body></html>",
                    wait_until="load",
                )
                pdf_bytes = page.pdf(format="A4", print_background=True)
                version = str(getattr(browser, "version", "unknown"))
            finally:
                browser.close()

        if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
            raise ChromiumRuntimeProvisionError(
                "The Chromium readiness smoke test did not produce a valid PDF."
            )

        return ChromiumRuntimeStatus(
            executable_path=str(executable),
            chromium_version=version,
            smoke_pdf_bytes=len(pdf_bytes),
        )
    except ChromiumRuntimeProvisionError:
        raise
    except Exception as exc:
        raise ChromiumRuntimeProvisionError(
            "Playwright Chromium is installed but failed its launch/PDF smoke test. "
            "Check the Linux shared libraries required by Playwright Chromium."
        ) from exc
