#!/usr/bin/env bash
set -euo pipefail

# Render runs this command from the configured backend root directory.
# Keep the browser cache inside the service root so build and runtime share it.
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-${PWD}/.playwright-browsers}"
mkdir -p "$PLAYWRIGHT_BROWSERS_PATH"

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Install the exact Playwright-pinned headless Chromium shell and the Debian
# shared libraries required to launch it. PDFRenderer launches headless=True.
python -m playwright install --with-deps --only-shell chromium

# Fail the build unless the same cache/runtime used by PDFRenderer can launch
# Chromium and emit a valid PDF.
python - <<'PY'
from pathlib import Path
from playwright.sync_api import sync_playwright
import os

browser_root = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
with sync_playwright() as playwright:
    executable = Path(playwright.chromium.executable_path)
    if not executable.is_file():
        raise SystemExit(
            f"Playwright Chromium headless shell is missing: {executable}"
        )
    if not executable.is_relative_to(browser_root):
        raise SystemExit(
            f"Playwright is using an unexpected browser cache: {executable}"
        )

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
