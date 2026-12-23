#!/usr/bin/env bash
set -euo pipefail

# Render runs this command from the configured backend root directory.
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Install the exact Playwright-pinned headless Chromium shell and its Debian
# system dependencies. PDFRenderer uses headless=True without a browser channel.
python -m playwright install --with-deps --only-shell chromium

# Fail the build if the same cache/runtime used by PDFRenderer cannot launch
# Chromium and produce a valid PDF.
python - <<'PY'
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    executable = Path(playwright.chromium.executable_path)
    if not executable.is_file():
        raise SystemExit(
            f"Playwright Chromium headless shell is missing: {executable}"
        )

    browser = playwright.chromium.launch(headless=True)
    try:
        page = browser.new_page()
        page.set_content(
            "<!doctype html><html><body>Trading Truth Layer PDF preflight</body></html>",
            wait_until="load",
        )
        pdf_bytes = page.pdf(format="A4", print_background=True)
    finally:
        browser.close()

if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
    raise SystemExit("Playwright Chromium smoke test did not return a PDF.")

print(
    "TTL_PLAYWRIGHT_CHROMIUM_BUILD_PREFLIGHT=PASS "
    f"executable={executable} pdf_bytes={len(pdf_bytes)}"
)
PY
