from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ChromiumRuntimeProvisionError(RuntimeError):
    """Raised when the pinned Playwright Chromium runtime is unavailable."""


@dataclass(frozen=True, slots=True)
class ChromiumRuntimeStatus:
    executable_path: str
    chromium_version: str
    smoke_pdf_bytes: int


def playwright_browser_cache_dir() -> Path:
    """Resolve the same browser cache used in Render's build and runtime."""
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured).expanduser()

    if os.getenv("RENDER", "").strip().lower() == "true":
        # browser_runtime.py lives under backend/app/services/reporting_v2/renderers.
        # parents[4] is the Render service root directory (backend/).
        backend_root = Path(__file__).resolve().parents[4]
        configured = str(backend_root / ".playwright-browsers")
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = configured
        return Path(configured)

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


def ensure_chromium_runtime() -> ChromiumRuntimeStatus:
    """Verify the build-provisioned Playwright headless shell at app startup.

    The Render build command installs Chromium and its Debian dependencies
    through render_build.sh. Startup does not download browsers or install
    operating-system packages; it only checks the executable, launches it,
    and produces a minimal PDF to prove the renderer is ready.
    """
    browser_root = playwright_browser_cache_dir()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_root)
    sync_playwright = _load_sync_playwright()
    executable = find_chromium_headless_shell(browser_root)
    if executable is None or not executable.is_file():
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell executable is missing. "
            "Configure the Render build command as bash render_build.sh and redeploy."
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
            "Check the Render build output and required Debian browser libraries."
        ) from exc
