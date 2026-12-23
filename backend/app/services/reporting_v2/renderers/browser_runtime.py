from __future__ import annotations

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


def ensure_chromium_runtime(*, install_timeout_seconds: int = 300) -> ChromiumRuntimeStatus:
    """Install and smoke-test the exact Playwright headless shell used by PDFRenderer.

    This runs during application startup, not during an HTTP report request.
    Playwright uses its default cache path, which is /opt/render/.cache/ms-playwright
    on the current Render native Python service.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ChromiumRuntimeProvisionError(
            "The pinned Playwright Python package is unavailable."
        ) from exc

    try:
        with sync_playwright() as playwright:
            executable = Path(playwright.chromium.executable_path)
    except Exception as exc:
        raise ChromiumRuntimeProvisionError(
            "The Playwright driver could not resolve its Chromium executable."
        ) from exc

    if not executable.is_file():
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

    try:
        with sync_playwright() as playwright:
            executable = Path(playwright.chromium.executable_path)
            if not executable.is_file():
                raise ChromiumRuntimeProvisionError(
                    "The Playwright Chromium headless-shell executable is still missing "
                    "after installation."
                )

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
            "Playwright Chromium is installed but failed its launch/PDF smoke test."
        ) from exc
