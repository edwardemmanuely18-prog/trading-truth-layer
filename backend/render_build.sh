#!/usr/bin/env bash
set -euo pipefail

# Render runs this command from the configured backend root directory.
# Keep the browser cache inside the service root so build and runtime share it.
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${PWD}/.playwright-browsers}"
mkdir -p "$PLAYWRIGHT_BROWSERS_PATH"

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Install only the exact Playwright-pinned headless Chromium shell.
# Render's native build user cannot elevate to root; OS libraries must already
# be present in the base runtime. CI installs them separately before this script.
python -m playwright install --only-shell chromium

# Fail the build unless the exact headless-shell executable used by
# PDFRenderer can launch and emit a valid PDF.
python - <<'PY'
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

from app.services.reporting_v2.renderers.browser_runtime import (
    find_chromium_headless_shell,
    playwright_browser_cache_dir,
)

browser_root = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
assert browser_root == playwright_browser_cache_dir()
executable = find_chromium_headless_shell(browser_root)
if executable is None or not executable.is_file():
    raise SystemExit(
        f"Playwright Chromium headless shell is missing from {browser_root}"
    )
if not executable.is_relative_to(browser_root):
    raise SystemExit(
        f"Playwright headless shell is outside the configured cache: {executable}"
    )

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    try:
        page = browser.new_page()
        page.set_content(
            "<!doctype html><html><body>Trading Truth Layer PDF preflight</body></html>",
            wait_until="load",
        )
        pdf_bytes = page.pdf(format="A4", print_background=True)
        chromium_version = browser.version
    finally:
        browser.close()

if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
    raise SystemExit("Playwright Chromium smoke test did not return a PDF.")

print(
    "TTL_PLAYWRIGHT_CHROMIUM_BUILD_PREFLIGHT=PASS "
    f"chromium={chromium_version} executable={executable} pdf_bytes={len(pdf_bytes)}"
)
PY
