from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class ChromiumRuntimeProvisionError(RuntimeError):
    """Raised when the pinned Playwright Chromium runtime is unavailable."""

    def __init__(
        self,
        message: str,
        *,
        stage: str,
        detail: str,
        executable_path: str | None = None,
        missing_libraries: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.detail = _sanitize_runtime_detail(detail)
        self.executable_path = executable_path
        self.missing_libraries = tuple(missing_libraries)


@dataclass(frozen=True, slots=True)
class ChromiumRuntimeStatus:
    executable_path: str
    chromium_version: str
    smoke_pdf_bytes: int


def _sanitize_runtime_detail(value: str, *, max_length: int = 500) -> str:
    """Keep operational diagnostics useful without echoing credentials."""
    detail = " ".join(str(value).split())
    # Handle Authorization: Bearer <token> as one credential so the word
    # "Bearer" itself is not retained as a misleading placeholder.
    detail = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+",
        r"\1[redacted]",
        detail,
    )
    detail = re.sub(
        r"(?i)(access[_ -]?token|secret|password)(\s*[:=]\s*)[^\s,;]+",
        r"\1\2[redacted]",
        detail,
    )
    detail = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [redacted]", detail)
    return detail[:max_length]


def _missing_shared_libraries(executable: str | Path) -> tuple[str, ...]:
    """Return shared-library names that ldd cannot resolve for Chromium."""
    try:
        result = subprocess.run(
            ["ldd", str(executable)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception:
        return ()

    if result.returncode not in (0, 1):
        return ()

    missing = re.findall(
        r"^\s*(\S+)\s+=>\s+not found\s*$",
        result.stdout or "",
        flags=re.MULTILINE,
    )
    return tuple(sorted(set(missing)))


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


def _load_async_playwright():
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise ChromiumRuntimeProvisionError(
            "The pinned Playwright Python package is unavailable.",
            stage="playwright_import",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return async_playwright


def verify_chromium_runtime_installed() -> ChromiumRuntimeStatus:
    """Verify the build-provisioned headless shell without starting a browser.

    Render's build command remains responsible for the pinned Playwright
    installation and full Chromium/PDF smoke test. Runtime startup performs
    only filesystem and executable-permission checks so each API restart does
    not spawn Chromium or allocate a second browser working set.
    """
    browser_root = playwright_browser_cache_dir()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_root)
    executable = find_chromium_headless_shell(browser_root)

    if executable is None or not executable.is_file():
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell executable is missing.",
            stage="headless_shell_missing",
            detail=(
                f"browser_root={browser_root}; "
                f"browser_root_exists={browser_root.is_dir()}; "
                "headless_shell_found=false"
            ),
        )

    executable_path = str(executable)
    if not os.access(executable, os.X_OK):
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell is not executable.",
            stage="headless_shell_not_executable",
            detail=f"executable={executable_path}; executable_permission=false",
            executable_path=executable_path,
        )

    return ChromiumRuntimeStatus(
        executable_path=executable_path,
        chromium_version="BUILD_PREFLIGHTED",
        smoke_pdf_bytes=0,
    )


async def ensure_chromium_runtime() -> ChromiumRuntimeStatus:
    """Verify the build-provisioned Playwright headless shell at app startup.

    The Render build command installs the pinned browser into the project-local
    cache. Startup checks the cache, launches that browser, and generates a
    minimal PDF. It does not download browsers or install operating-system
    packages.
    """
    browser_root = playwright_browser_cache_dir()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_root)
    async_playwright = _load_async_playwright()
    executable = find_chromium_headless_shell(browser_root)

    if executable is None or not executable.is_file():
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell executable is missing.",
            stage="headless_shell_missing",
            detail=(
                f"browser_root={browser_root}; "
                f"browser_root_exists={browser_root.is_dir()}; "
                "headless_shell_found=false"
            ),
        )

    executable_path = str(executable)
    executable_mode = os.access(executable, os.X_OK)
    missing_libraries = _missing_shared_libraries(executable)

    if not executable_mode:
        raise ChromiumRuntimeProvisionError(
            "The Playwright Chromium headless-shell is not executable.",
            stage="headless_shell_not_executable",
            detail=f"executable={executable_path}; executable_permission=false",
            executable_path=executable_path,
            missing_libraries=missing_libraries,
        )

    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(
                    "<!doctype html><html><body>TTL PDF renderer readiness check</body></html>",
                    wait_until="load",
                )
                pdf_bytes = await page.pdf(format="A4", print_background=True)
                version = str(getattr(browser, "version", "unknown"))
            finally:
                await browser.close()

        if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
            raise ChromiumRuntimeProvisionError(
                "The Chromium readiness smoke test did not produce a valid PDF.",
                stage="pdf_smoke_test_invalid",
                detail=(
                    f"executable={executable_path}; "
                    f"pdf_bytes_type={type(pdf_bytes).__name__}; "
                    f"pdf_header_valid={isinstance(pdf_bytes, bytes) and pdf_bytes.startswith(b'%PDF-')}"
                ),
                executable_path=executable_path,
                missing_libraries=missing_libraries,
            )

        return ChromiumRuntimeStatus(
            executable_path=executable_path,
            chromium_version=version,
            smoke_pdf_bytes=len(pdf_bytes),
        )
    except ChromiumRuntimeProvisionError:
        raise
    except Exception as exc:
        error_detail = f"{type(exc).__name__}: {exc}"
        missing_text = (
            ", ".join(missing_libraries) if missing_libraries else "none reported by ldd"
        )
        raise ChromiumRuntimeProvisionError(
            "Playwright Chromium is installed but failed its launch/PDF smoke test.",
            stage="chromium_launch_or_pdf_smoke_test",
            detail=(
                f"executable={executable_path}; "
                f"executable_permission={executable_mode}; "
                f"missing_shared_libraries={missing_text}; "
                f"playwright_error={error_detail}"
            ),
            executable_path=executable_path,
            missing_libraries=missing_libraries,
        ) from exc
