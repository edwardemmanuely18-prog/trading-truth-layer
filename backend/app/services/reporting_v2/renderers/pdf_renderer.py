"""Playwright/Chromium HTML-to-PDF adapter (optional browser runtime)."""
from __future__ import annotations

from pathlib import Path
import os
import subprocess
import sys
import threading
from importlib.metadata import PackageNotFoundError, version as package_version
from time import perf_counter
from typing import Any, Callable, Optional

from ..contracts.report_document import ReportDocument
from ..presentation import format_semantic_label
from ..verification.presentation import VerificationKind
from .html_document import HTMLDocumentRenderer
from .pdf_postprocess import add_contents_page_references, add_page_frames, add_pdf_metadata
from .renderer_interface import RenderedArtifact


class PDFRendererDependencyError(RuntimeError):
    """Raised when the optional Playwright Python package is unavailable."""


class PDFRendererRuntimeError(RuntimeError):
    """Raised when the Playwright Chromium browser runtime cannot be launched."""


def _log_pdf_performance(stage: str, started_at: float, document: ReportDocument, **fields: Any) -> None:
    """Emit content-free renderer timings for PTL report performance diagnosis."""
    try:
        event = {
            "stage": str(stage),
            "elapsed_ms": round((perf_counter() - started_at) * 1000.0, 3),
            "artifact_type": str(document.metadata.report_type),
            "section_count": len(document.sections),
            **fields,
        }
        print("[PTL PERF]", event, flush=True)
    except Exception:
        pass


def _configure_playwright_browser_path() -> None:
    """Use the browser directory packaged by the Render build script.

    Render's native runtime builds this service from
    /opt/render/project/src/backend. The build script installs Playwright's
    headless Chromium shell beneath that directory so it is included in the
    deploy artifact. Outside Render, retain Playwright's normal cache behavior
    unless the caller explicitly sets PLAYWRIGHT_BROWSERS_PATH.
    """
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return

    render_backend_root = Path("/opt/render/project/src/backend")
    try:
        Path(__file__).resolve().relative_to(render_backend_root)
    except ValueError:
        return

    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
        render_backend_root / ".playwright-browsers"
    )


_PLAYWRIGHT_BROWSER_INSTALL_LOCK = threading.Lock()


def _ensure_playwright_chromium_headless_shell(executable_path: str | Path | None) -> None:
    """Provision the pinned Chromium headless shell only when the configured cache is empty.

    On Render, _configure_playwright_browser_path() points Playwright at an
    application-local directory. The browser is downloaded on the first PDF
    request and then reused for subsequent requests on that instance. Local
    environments without PLAYWRIGHT_BROWSERS_PATH retain normal Playwright
    installation behavior.
    """
    if not executable_path:
        return

    executable = Path(executable_path)
    if executable.is_file():
        return

    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return

    with _PLAYWRIGHT_BROWSER_INSTALL_LOCK:
        if executable.is_file():
            return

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
                timeout=300,
                env=os.environ.copy(),
            )
        except Exception as exc:
            raise PDFRendererRuntimeError(
                "Playwright Chromium headless-shell provisioning could not be completed."
            ) from exc

        if completed.returncode != 0 or not executable.is_file():
            raise PDFRendererRuntimeError(
                "Playwright Chromium headless shell is still unavailable after provisioning. "
                "Check browser-download access and the configured browser directory."
            )


class PDFRenderer:  # PTL_PERFORMANCE_INSTRUMENTATION_1_0_0
    """Render a self-contained report document to PDF using headless Chromium.

    Playwright is imported lazily so contract validation, HTML previews and storage
    tests do not require a browser process. No network resources are inserted by the
    built-in report components.
    """

    def __init__(
        self,
        html_renderer: Optional[HTMLDocumentRenderer] = None,
        *,
        executable_path: Optional[str] = None,
        launch_args: Optional[list[str]] = None,
        playwright_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self._html_renderer = html_renderer or HTMLDocumentRenderer()
        self._executable_path = executable_path
        self._launch_args = list(launch_args) if launch_args is not None else []
        self._playwright_factory = playwright_factory

    def render(self, document: ReportDocument) -> RenderedArtifact:
        return self._render(document)

    def render_with_verification(
        self,
        document: ReportDocument,
        *,
        verification_uri: str,
        verification_ref: str,
        verification_kind: VerificationKind = "REPORT_ARTIFACT",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> RenderedArtifact:
        if not verification_uri.strip() or not verification_ref.strip():
            raise ValueError("verification URI and reference are required")
        return self._render(
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        )

    def _render(
        self,
        document: ReportDocument,
        *,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = "REPORT_ARTIFACT",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> RenderedArtifact:
        render_started = perf_counter()
        html_started = perf_counter()
        html = self._html_renderer.render_html(
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        )
        _log_pdf_performance("pdf.html_render", html_started, document, html_bytes=len(html.encode("utf-8")))
        _configure_playwright_browser_path()
        playwright_factory = self._playwright_factory
        if playwright_factory is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as exc:  # pragma: no cover - environment dependent
                raise PDFRendererDependencyError(
                    "Playwright is required for PDF rendering. Install the project's pinned Playwright dependency "
                    "and its Chromium browser runtime."
                ) from exc
            playwright_factory = sync_playwright

        browser = None
        engine_version = "unknown"
        driver_started = perf_counter()
        with playwright_factory() as playwright:
            _log_pdf_performance("pdf.playwright_driver_start", driver_started, document)
            launch_options: dict[str, Any] = {
                "headless": True,
                "args": list(self._launch_args),
            }
            if self._executable_path:
                launch_options["executable_path"] = str(Path(self._executable_path))
            launch_started = perf_counter()
            try:
                if not self._executable_path:
                    _ensure_playwright_chromium_headless_shell(
                        getattr(playwright.chromium, "executable_path", None)
                    )
                browser = playwright.chromium.launch(**launch_options)
            except Exception as exc:
                raise PDFRendererRuntimeError(
                    "Chromium could not be launched after checking the configured headless-shell runtime."
                ) from exc
            _log_pdf_performance("pdf.chromium_launch", launch_started, document)
            try:
                page_started = perf_counter()
                page = browser.new_page(viewport={"width": 1240, "height": 1754}, device_scale_factor=1)
                _log_pdf_performance("pdf.new_page", page_started, document)
                content_started = perf_counter()
                page.set_content(html, wait_until="load")
                page.emulate_media(media="print")
                _log_pdf_performance("pdf.page_content_and_print_media", content_started, document)
                engine_version = self._engine_version(browser)
                pdf_started = perf_counter()
                pdf_bytes = page.pdf(
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                    display_header_footer=True,
                    outline=True,
                    tagged=True,
                    header_template=self._header_template(document),
                    footer_template=self._footer_template(document),
                    margin={"top": "18mm", "right": "16mm", "bottom": "18mm", "left": "16mm"},
                )
                _log_pdf_performance("pdf.chromium_pdf_emit", pdf_started, document, pdf_bytes=len(pdf_bytes))
            finally:
                # Close the browser while the Playwright driver context is still alive.
                close_started = perf_counter()
                browser.close()
                _log_pdf_performance("pdf.chromium_close", close_started, document)

        if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
            raise RuntimeError("Chromium did not return a valid PDF artifact")
        if document.include_contents and len(document.sections) > 1:
            contents_started = perf_counter()
            pdf_bytes = add_contents_page_references(
                pdf_bytes,
                contents_start_page=1 if document.include_cover else 0,
            )
            _log_pdf_performance("pdf.contents_reference_postprocess", contents_started, document, pdf_bytes=len(pdf_bytes))
        # Add frames after pagination and contents references are final. Drawing
        # them as a PDF underlay keeps them inside the page margins and behind
        # all report content instead of relying on a fixed HTML overlay.
        frames_started = perf_counter()
        pdf_bytes = add_page_frames(pdf_bytes)
        _log_pdf_performance("pdf.page_frames_postprocess", frames_started, document, pdf_bytes=len(pdf_bytes))
        metadata_started = perf_counter()
        pdf_bytes = add_pdf_metadata(
            pdf_bytes,
            title=document.metadata.title,
            author=document.metadata.issuer or "Trading Truth Layer",
            subject=document.metadata.subject or document.metadata.purpose or document.metadata.title,
            keywords=", ".join(dict.fromkeys((
                "Trading Truth Layer",
                format_semantic_label(document.metadata.domain),
                format_semantic_label(document.metadata.report_type),
                format_semantic_label(document.metadata.classification),
                *(format_semantic_label(tag) for tag in document.metadata.tags),
            ))),
        )
        _log_pdf_performance("pdf.metadata_postprocess", metadata_started, document, pdf_bytes=len(pdf_bytes))
        safe_report_id = "".join(ch for ch in document.metadata.report_id if ch.isalnum() or ch in "-_")[:80]
        file_name = f"{safe_report_id or 'ttl-report'}_v{document.metadata.version}.pdf"
        artifact_create_started = perf_counter()
        rendered_artifact = RenderedArtifact.create(
            content=pdf_bytes,
            media_type="application/pdf",
            file_name=file_name,
            document=document,
            renderer_id="playwright-html-pdf",
            renderer_version="1.3.0",
            engine_version=engine_version,
        )
        _log_pdf_performance("pdf.rendered_artifact_create", artifact_create_started, document, pdf_bytes=len(pdf_bytes))
        _log_pdf_performance("pdf.renderer_total", render_started, document, pdf_bytes=len(pdf_bytes))
        return rendered_artifact

    @staticmethod
    def _engine_version(browser: Any) -> str:
        browser_version = getattr(browser, "version", "unknown")
        try:
            playwright_version = package_version("playwright")
        except PackageNotFoundError:
            playwright_version = "unknown"
        return f"playwright={playwright_version}; chromium={browser_version}"

    @staticmethod
    def _header_template(document: ReportDocument) -> str:
        from html import escape
        return (
            '<div style="font:7px Arial,sans-serif;color:#64748b;width:calc(100% - 32mm);margin:0 16mm;'
            'padding:0 0 3.5mm;box-sizing:border-box;border-bottom:0.6px solid #cbd3df;'
            'display:flex;justify-content:space-between;">'
            f'<span>TRADING TRUTH LAYER</span><span>{escape(format_semantic_label(document.metadata.classification))}</span></div>'
        )

    @staticmethod
    def _footer_template(document: ReportDocument) -> str:
        from html import escape
        footer = escape(document.footer_note or document.metadata.report_id)
        return (
            '<div style="font:7px Arial,sans-serif;color:#64748b;width:calc(100% - 32mm);margin:0 16mm;'
            'padding:3.5mm 0 0;box-sizing:border-box;border-top:0.6px solid #cbd3df;'
            'display:flex;justify-content:space-between;">'
            f'<span>{footer}</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'
        )
