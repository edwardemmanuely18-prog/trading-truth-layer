from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class ChromiumRuntimeProvisionError(RuntimeError):
    """Raised when the pinned Playwright Chromium runtime cannot be provisioned."""


@dataclass(frozen=True, slots=True)
class ChromiumRuntimeStatus:
    executable_path: str
    chromium_version: str
    smoke_pdf_bytes: int


def playwright_browser_cache_dir() -> Path:
    """Resolve the same browser cache path used by Playwright at runtime."""
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".cache" / "ms-playwright"


def find_chromium_headless_shell(browser_root: str | Path | None = None) -> Path | None:
    """Return the exact executable used by Playwright's default headless mode."""
    root = Path(browser_root) if browser_root is not None else playwright_browser_cache_dir()
    candidates = sorted(
        root.glob(
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
        )
    )
    return candidates[-1] if candidates else None


def ensure_chromium_runtime(*, install_timeout_seconds: int = 300) -> ChromiumRuntimeStatus:
    """Install and smoke-test the pinned Playwright headless shell during app startup.

    This runs before FastAPI reports startup complete, never inside a report request.
    Playwright's normal Linux cache is /opt/render/.cache/ms-playwright for the
    current Render service account. The Python package is pinned in requirements.txt,
    so the CLI installs the matching browser revision.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ChromiumRuntimeProvisionError(
            "The pinned Playwright Python package is unavailable."
        ) from exc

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
            "Verify the host has the Chromium shared libraries required by Playwright."
        ) from exc
