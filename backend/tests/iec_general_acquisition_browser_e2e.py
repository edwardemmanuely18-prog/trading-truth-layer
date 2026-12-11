"""Wave 17F browser E2E for the general IEC acquisition operator UI.

The test scaffolds a disposable synthetic tenant in the reviewed iec-staging
PostgreSQL database, serves the real FastAPI app and local Next.js UI, then uses
Microsoft Edge + Playwright to navigate the profile page, select a discovered
sample institutional source and persisted DRAFT claim, submit general
acquisition, inspect raw/metric references, and replay the same idempotency key.

The source API is in-memory and loopback-only. The only mapping is injected into
this Python process and restored in finally; production mapping bindings remain
empty. The PowerShell parent enforces explicit staging identity and restores all
process-level gates. No production API or database is used.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
except ImportError:
    print("PLAYWRIGHT_DEPENDENCY_MISSING: run 'python -m pip install playwright' using the same Python executable.")
    raise SystemExit(2)

from sqlalchemy import text

API_HOST = "127.0.0.1"
API_PORT = 8765
API_BASE_URL = f"http://{API_HOST}:{API_PORT}"
FRONTEND_HOST = "127.0.0.1"
FRONTEND_PORT = 3000
FRONTEND_BASE_URL = f"http://{FRONTEND_HOST}:{FRONTEND_PORT}"
SAMPLE_PORT = 8877
E2E_CONFIRMATION = "RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_STAGING"


class BrowserE2EFailure(RuntimeError):
    """Safe, non-credential-bearing E2E failure."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BrowserE2EFailure(message)


def _safe_exception(exc: BaseException) -> str:
    message = str(exc or "")
    for name in ("DATABASE_URL", "TTL_IEC_CURSOR_ENCRYPTION_KEY"):
        secret = str(os.environ.get(name, "") or "")
        if secret:
            message = message.replace(secret, "[REDACTED]")
    message = re.sub(r"(?i)postgres(?:ql)?(?:\+[a-z0-9_]+)?://\S+", "[REDACTED_DATABASE_URL]", message)
    message = re.sub(r"(?i)(password|token|secret|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", message)
    return message[:700]


class _SafeRouteTraceMiddleware:
    """Trace selected workspace API requests without logging bodies, headers, or queries."""

    def __init__(self, app: Any, observations: list[dict[str, Any]]) -> None:
        self.app = app
        self.observations = observations

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "").upper()
        path = str(scope.get("path") or "")
        watched = (
            path.startswith("/api/workspaces/")
            and method in {"GET", "OPTIONS"}
            and (
                path.endswith("/claims/ucs")
                or "/institutional-sources" in path
                or path.endswith("/entitlements")
                or path.endswith("/events")
                or path.endswith("/provider-connections/connections")
                or "/institutional-evidence-connectivity/profiles/" in path
            )
        )
        if not watched or len(self.observations) >= 160:
            await self.app(scope, receive, send)
            return

        record: dict[str, Any] = {
            "method": method,
            "path": path[:240],
            "outcome": "IN_PROGRESS",
            "status": None,
        }
        self.observations.append(record)
        started = time.monotonic()

        async def traced_send(message) -> None:
            if message.get("type") == "http.response.start":
                record["status"] = int(message.get("status", 0))
            await send(message)
            if message.get("type") == "http.response.body" and not message.get("more_body", False):
                record["outcome"] = "COMPLETED"
                record["duration_ms"] = int((time.monotonic() - started) * 1000)

        try:
            await self.app(scope, receive, traced_send)
            if record["outcome"] == "IN_PROGRESS":
                record["outcome"] = "APP_RETURNED_WITHOUT_FINAL_BODY"
                record["duration_ms"] = int((time.monotonic() - started) * 1000)
        except BaseException as exc:
            record["outcome"] = "EXCEPTION"
            record["exception_type"] = type(exc).__name__
            record["duration_ms"] = int((time.monotonic() - started) * 1000)
            raise


def _wait_http(url: str, *, process: subprocess.Popen | None = None, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = "not reachable yet"
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise BrowserE2EFailure(f"Local Next.js process exited before readiness (exit={process.returncode}).")
        try:
            request = Request(url, headers={"Accept": "application/json,text/html,*/*"})
            with urlopen(request, timeout=2.0) as response:
                if 200 <= int(response.status) < 500:
                    return
                last_error = f"HTTP {response.status}"
        except (URLError, TimeoutError, OSError) as exc:
            last_error = type(exc).__name__
        time.sleep(0.4)
    raise BrowserE2EFailure(f"Local service did not become ready at {url} ({last_error}).")


def _start_next(frontend_root: Path, run_id: str) -> tuple[subprocess.Popen, Any, Path]:
    npm = os.environ.get("TTL_IEC_NPM_EXECUTABLE", "npm")
    log_path = Path(os.environ.get("TEMP", str(Path.home()))) / f"TTL_IEC_Wave17F_Next_{run_id[:8]}.log"
    log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    env = os.environ.copy()
    # The UI server needs only the local API base URL. Never pass backend
    # database credentials, cursor keys, or fixture tokens into the Node process.
    for sensitive_name in ("DATABASE_URL", "TTL_IEC_CURSOR_ENCRYPTION_KEY", "TTL_FIXTURE_BEARER_TOKEN"):
        env.pop(sensitive_name, None)
    env["NEXT_PUBLIC_API_BASE_URL"] = API_BASE_URL
    env["NEXT_TELEMETRY_DISABLED"] = "1"
    env["PORT"] = str(FRONTEND_PORT)
    env.setdefault("CORS_ALLOW_ORIGINS", f"http://127.0.0.1:{FRONTEND_PORT},http://localhost:{FRONTEND_PORT}")
    # Use Webpack for this recovery run to rule out a stale Turbopack route matcher.
    # Next.js 16 supports the documented --webpack dev flag.
    command = [npm, "run", "dev", "--", "--hostname", FRONTEND_HOST, "--port", str(FRONTEND_PORT), "--webpack"]
    if os.name == "nt":
        # npm is normally a .cmd shim on Windows; route it through cmd.exe.
        command_text = " ".join(f'"{part}"' if (" " in part or "&" in part) else part for part in command)
        proc = subprocess.Popen(
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command_text],
            cwd=str(frontend_root), env=env, stdout=log_handle, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    else:
        proc = subprocess.Popen(command, cwd=str(frontend_root), env=env, stdout=log_handle, stderr=subprocess.STDOUT)
    return proc, log_handle, log_path


def _stop_process_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        else:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _visible_reference_count(result_section, label: str) -> int:
    heading = result_section.get_by_text(label, exact=True)
    container = heading.locator("xpath=..")
    return container.locator("ul li").count()


def _browser_journey(*, token: str, workspace_id: int, profile_id: str, claim_name: str, system_name: str, run_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    headless = str(os.environ.get("TTL_IEC_BROWSER_HEADLESS", "false")).strip().lower() in {"1", "true", "yes"}
    browser_errors: list[str] = []
    browser_console_errors: list[str] = []
    external_api_requests: list[str] = []
    local_api_requests: list[dict[str, Any]] = []
    local_api_request_failures: list[dict[str, Any]] = []
    local_api_response_summaries: list[dict[str, Any]] = []
    source_list_observations: list[dict[str, Any]] = []
    local_api_errors: list[dict[str, Any]] = []
    screenshot_path = Path(os.environ.get("TEMP", str(Path.home()))) / f"TTL_IEC_Wave17F_Browser_Failure_{run_id[:8]}.png"
    profile_url = f"{FRONTEND_BASE_URL}/workspace/{workspace_id}/institutional-evidence-connectivity/{quote(profile_id, safe='')}"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=headless)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        context.add_init_script(
            "(() => {"
            f"window.localStorage.setItem('ttl_access_token', {json.dumps(token)});"
            f"window.localStorage.setItem('ttl_active_workspace_id', {json.dumps(str(workspace_id))});"
            "})();"
        )
        page = context.new_page()
        page.on("pageerror", lambda exc: browser_errors.append(type(exc).__name__))

        def _safe_browser_request_metadata(request) -> dict[str, Any]:
            """Record request identity without query strings, headers or bodies."""
            parsed = urlsplit(request.url)
            return {
                "host": parsed.hostname or "",
                "port": parsed.port,
                "method": request.method.upper(),
                "path": parsed.path[:240],
                "resource_type": str(request.resource_type)[:30],
            }

        def observe_local_api_request(request):
            try:
                parsed = urlsplit(request.url)
                if parsed.hostname in {"127.0.0.1", "localhost"} and parsed.port == API_PORT:
                    if len(local_api_requests) < 100:
                        local_api_requests.append(_safe_browser_request_metadata(request))
                elif (parsed.hostname or "").lower() == "trading-truth-layer.onrender.com":
                    # Keep only host/path; never log query strings or headers.
                    safe_target = f"{parsed.hostname}{parsed.path[:180]}"
                    if safe_target not in external_api_requests and len(external_api_requests) < 30:
                        external_api_requests.append(safe_target)
            except Exception:
                return

        def observe_local_api_request_failure(request):
            try:
                parsed = urlsplit(request.url)
                if parsed.hostname in {"127.0.0.1", "localhost"} and parsed.port == API_PORT:
                    reason = str(request.failure or "")
                    match = re.search(r"net::ERR_[A-Z_]+", reason)
                    safe_reason = match.group(0) if match else ("request_failed" if reason else "unknown")
                    if len(local_api_request_failures) < 100:
                        local_api_request_failures.append({
                            **_safe_browser_request_metadata(request),
                            "failure": safe_reason,
                        })
                elif (parsed.hostname or "").lower() == "trading-truth-layer.onrender.com":
                    safe_target = f"{parsed.hostname}{parsed.path[:180]}"
                    if safe_target not in external_api_requests and len(external_api_requests) < 30:
                        external_api_requests.append(safe_target)
            except Exception:
                return

        def observe_browser_console(message):
            if message.type != "error":
                return
            try:
                # Console text is bounded and redacted; no request headers/body are collected.
                text_value = _safe_exception(message.text)[:240]
                if text_value and len(browser_console_errors) < 20:
                    browser_console_errors.append(text_value)
            except Exception:
                return

        page.on("request", observe_local_api_request)
        page.on("requestfailed", observe_local_api_request_failure)
        page.on("console", observe_browser_console)

        def observe_local_api_response(response):
            """Capture only safe status/identity metadata for selector diagnosis."""
            try:
                parsed = urlsplit(response.url)
                if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.port != API_PORT:
                    return
                path = parsed.path
                method = response.request.method.upper()
                if len(local_api_response_summaries) < 120:
                    local_api_response_summaries.append({
                        "status": int(response.status),
                        **_safe_browser_request_metadata(response.request),
                    })
                if method == "GET" and path.rstrip("/").endswith("/institutional-sources"):
                    try:
                        payload = response.json()
                    except Exception:
                        payload = None
                    systems = payload.get("systems") if isinstance(payload, dict) else None
                    safe_systems = []
                    if isinstance(systems, list):
                        for system in systems[:20]:
                            if not isinstance(system, dict):
                                continue
                            safe_systems.append({
                                "system_key": str(system.get("system_key") or "")[:100],
                                "system_name": str(system.get("system_name") or "")[:120],
                                "source_role": str(system.get("source_role") or "")[:30],
                                "environment": str(system.get("environment") or "")[:30],
                                "state": str(system.get("state") or "")[:50],
                                "has_last_test_at": bool(system.get("last_test_at")),
                                "has_last_discovery_at": bool(system.get("last_discovery_at")),
                                "expected_schema_version": str(system.get("expected_schema_version") or "")[:80],
                            })
                    source_list_observations.append({
                        "status": int(response.status),
                        "path": path[:240],
                        "system_count": len(systems) if isinstance(systems, list) else None,
                        "systems": safe_systems,
                    })
                elif int(response.status) >= 400:
                    safe_detail = ""
                    try:
                        body = response.json()
                        if isinstance(body, dict):
                            safe_detail = str(body.get("detail") or body.get("message") or body.get("code") or "")
                    except Exception:
                        pass
                    local_api_errors.append({
                        "status": int(response.status),
                        "method": method,
                        "path": path[:240],
                        "detail": _safe_exception(safe_detail)[:220],
                    })
            except Exception:
                # Diagnostics must never replace the primary test failure.
                return

        page.on("response", observe_local_api_response)

        def block_production_backend(route, request):
            if "trading-truth-layer.onrender.com" in request.url.lower():
                parsed = urlsplit(request.url)
                safe_target = f"{parsed.hostname}{parsed.path[:180]}"
                if safe_target not in external_api_requests and len(external_api_requests) < 30:
                    external_api_requests.append(safe_target)
                route.abort("blockedbyclient")
                return
            route.continue_()

        # Prevent any accidental fallback to the configured production API from
        # reaching the network; an attempted request still fails the E2E gate.
        page.route("https://trading-truth-layer.onrender.com/**", block_production_backend)
        try:
            page.goto(profile_url, wait_until="domcontentloaded", timeout=120_000)
            console_link = page.get_by_role("link", name=re.compile(r"Open general acquisition console", re.I))
            console_link.wait_for(state="visible", timeout=120_000)
            console_link.click()
            page.wait_for_url(re.compile(r"/general-acquisitions(?:\?.*)?$"), timeout=60_000)
            print("WAVE_17F_PROFILE_TO_CONSOLE_NAVIGATION: PASS")

            form = page.locator("section[aria-labelledby='general-acquisition-form-title'] form")
            form.wait_for(state="visible", timeout=60_000)
            source_select = form.locator("select").nth(0)
            claim_select = form.locator("select").nth(1)
            source_option_value = None
            claim_option_value = None
            source_options: list[str] = []
            claim_options: list[str] = []
            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                source_option_nodes = source_select.locator("option").all()
                claim_option_nodes = claim_select.locator("option").all()
                source_options = [item.inner_text() for item in source_option_nodes]
                claim_options = [item.inner_text() for item in claim_option_nodes]
                for item in source_option_nodes:
                    text_value = item.inner_text().strip()
                    value = item.get_attribute("value")
                    if value and system_name.casefold() in text_value.casefold():
                        source_option_value = value
                        break
                for item in claim_option_nodes:
                    text_value = item.inner_text().strip()
                    value = item.get_attribute("value")
                    if value and claim_name.casefold() in text_value.casefold():
                        claim_option_value = value
                        break
                if source_option_value and claim_option_value:
                    break
                if page.get_by_role("alert").count() > 0:
                    break
                page.wait_for_timeout(300)
            if source_option_value is None or claim_option_value is None:
                try:
                    source_dom_snapshot = source_select.evaluate(
                        "el => ({disabled: el.disabled, options: Array.from(el.options).slice(0, 16).map(o => ({value: String(o.value || '').slice(0, 160), text: String(o.textContent || '').trim().slice(0, 180)}))})"
                    )
                except Exception as exc:
                    source_dom_snapshot = {"snapshot_error": type(exc).__name__}
                try:
                    claim_dom_snapshot = claim_select.evaluate(
                        "el => ({disabled: el.disabled, options: Array.from(el.options).slice(0, 16).map(o => ({value: String(o.value || '').slice(0, 160), text: String(o.textContent || '').trim().slice(0, 180)}))})"
                    )
                except Exception as exc:
                    claim_dom_snapshot = {"snapshot_error": type(exc).__name__}
                try:
                    visible_alerts = [str(value).strip()[:300] for value in page.get_by_role("alert").all_inner_texts()[:8]]
                except Exception:
                    visible_alerts = []
                print("WAVE_17F_SELECTOR_DOM_SNAPSHOT:", json.dumps({
                    "page_path": urlsplit(page.url).path[:240],
                    "source_select": source_dom_snapshot,
                    "claim_select": claim_dom_snapshot,
                    "visible_alerts": visible_alerts,
                    "loading_indicator_count": page.get_by_text(re.compile(r"Loading persisted source connections", re.I)).count(),
                }, sort_keys=True)[:5000])
                print("WAVE_17F_SOURCE_LIST_RESPONSE_DIAGNOSTICS:", json.dumps(source_list_observations, sort_keys=True)[:5000])
                print("WAVE_17F_LOCAL_API_ERROR_DIAGNOSTICS:", json.dumps(local_api_errors[-12:], sort_keys=True)[:3500])
                print("WAVE_17F_LOCAL_API_REQUEST_DIAGNOSTICS:", json.dumps(local_api_requests[-50:], sort_keys=True)[:6000])
                print("WAVE_17F_LOCAL_API_REQUEST_FAILURES:", json.dumps(local_api_request_failures[-30:], sort_keys=True)[:5000])
                print("WAVE_17F_LOCAL_API_RESPONSE_STATUSES:", json.dumps(local_api_response_summaries[-60:], sort_keys=True)[:6000])
                print("WAVE_17F_BLOCKED_PRODUCTION_API_REQUESTS:", json.dumps(external_api_requests[:20], sort_keys=True)[:2500])
                print("WAVE_17F_BROWSER_CONSOLE_ERRORS:", json.dumps(browser_console_errors[:12], sort_keys=True)[:3000])
                print("WAVE_17F_BROWSER_PAGE_ERRORS:", json.dumps(browser_errors[:12], sort_keys=True)[:1500])
                try:
                    alert_texts = [text.strip()[:300] for text in page.get_by_role("alert").all_inner_texts() if text.strip()]
                except Exception:
                    alert_texts = []
                print("WAVE_17F_VISIBLE_ALERT_TEXT:", json.dumps(alert_texts[:8], ensure_ascii=True)[:1800])
            require(source_option_value is not None, "Synthetic institutional source was not available in the operator source selector. Available options: " + " | ".join(source_options[:12]))
            require(claim_option_value is not None, "Persisted DRAFT claim was not available in the claim selector. Available options: " + " | ".join(claim_options[:12]))
            source_select.select_option(source_option_value)
            claim_select.select_option(claim_option_value)
            print("WAVE_17F_DISCOVERED_SOURCE_SELECTION: PASS")
            print("WAVE_17F_PERSISTED_DRAFT_CLAIM_SELECTION: PASS")

            corr_label = form.locator("label").filter(has_text="Correlation ID (optional)")
            corr_input = corr_label.locator("input")
            corr_input.fill(f"iec-browser-{run_id[:12]}")
            idem_label = form.locator("label").filter(has_text="Idempotency key")
            idem_input = idem_label.locator("input")
            idempotency_key = idem_input.input_value().strip()
            require(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{7,127}", idempotency_key)), "UI-generated idempotency key failed the expected format.")

            submit_button = form.get_by_role("button", name=re.compile(r"Submit general acquisition", re.I))
            route_predicate = lambda response: "/general-acquisitions" in response.url and response.request.method.upper() == "POST"
            with page.expect_response(route_predicate, timeout=180_000) as first_info:
                submit_button.click()
            first_response = first_info.value
            require(first_response.status == 200, f"First browser acquisition returned HTTP {first_response.status}.")
            first = first_response.json()
            if first.get("status") != "COMPLETED":
                # Print only bounded status and reason tokens, never source payloads or metric values.
                wave16 = __import__("iec_general_acquisition_sample_api_e2e")
                wave16._print_safe_diagnostic(first)
            require(first.get("status") == "COMPLETED", f"Browser acquisition status was {str(first.get('status') or 'UNKNOWN')}; expected COMPLETED.")
            require(first.get("transport_outcome") == "SUCCEEDED" and first.get("registration_outcome") == "REGISTERED", "Browser acquisition response did not report successful transport and registration.")
            require(len(first.get("registered_evidence_refs") or []) == 2, "Browser response did not return exactly two raw evidence references.")
            require(len(first.get("registered_source_metric_refs") or []) == 2, "Browser response did not return exactly two source-metric references.")
            require(first.get("claim_sufficiency_evaluated") is False and first.get("tvs_verdict") is None and first.get("claim_lifecycle_mutated") is False, "Browser response crossed the acquisition/verification/lifecycle boundary.")
            require(set(first_response.request.post_data_json.keys()) <= {"idempotency_key", "correlation_id"}, "Browser sent a client-controlled field outside the request contract.")
            print("WAVE_17F_BROWSER_GENERAL_ACQUISITION: PASS")

            result_section = page.locator("section[aria-labelledby='general-acquisition-result-title']")
            result_section.wait_for(state="visible", timeout=60_000)
            page.get_by_text("Acquisition outcome", exact=True).wait_for(state="visible", timeout=30_000)
            result_section.get_by_text("COMPLETED", exact=True).wait_for(state="visible", timeout=30_000)
            require(_visible_reference_count(result_section, "Canonical raw-evidence references") == 2, "UI did not render exactly two canonical raw-evidence references.")
            require(_visible_reference_count(result_section, "Canonical source-metric references") == 2, "UI did not render exactly two canonical source-metric references.")
            require(page.get_by_text("Claim sufficiency evaluated:", exact=False).count() > 0 and page.get_by_text("TVS verdict:", exact=False).count() > 0, "UI did not render the acquisition/verification boundary disclosure.")
            print("WAVE_17F_UI_RAW_REFERENCES_VISIBLE: 2")
            print("WAVE_17F_UI_METRIC_REFERENCES_VISIBLE: 2")
            print("WAVE_17F_UI_BOUNDARY_DISCLOSURE: PASS")

            # The same UI controls and same idempotency key are intentionally reused.
            require(idem_input.input_value().strip() == idempotency_key, "UI idempotency key changed before replay.")
            with page.expect_response(route_predicate, timeout=180_000) as replay_info:
                submit_button.click()
            replay_response = replay_info.value
            require(replay_response.status == 200, f"Browser replay returned HTTP {replay_response.status}.")
            replay = replay_response.json()
            require(replay.get("status") == "COMPLETED", "Browser replay did not return COMPLETED.")
            require(replay.get("request_id") == first.get("request_id") and replay.get("correlation_id") == first.get("correlation_id"), "Browser replay changed request/correlation identity.")
            require(replay.get("registered_evidence_refs") == first.get("registered_evidence_refs"), "Browser replay changed raw references.")
            require(replay.get("registered_source_metric_refs") == first.get("registered_source_metric_refs"), "Browser replay changed metric references.")
            require((replay_response.request.post_data_json or {}).get("idempotency_key") == idempotency_key, "Browser replay did not reuse the original idempotency key.")
            result_section = page.locator("section[aria-labelledby='general-acquisition-result-title']")
            result_section.get_by_text("COMPLETED", exact=True).wait_for(state="visible", timeout=30_000)
            require(_visible_reference_count(result_section, "Canonical raw-evidence references") == 2, "Replay UI no longer displays the two raw references.")
            require(_visible_reference_count(result_section, "Canonical source-metric references") == 2, "Replay UI no longer displays the two metric references.")
            print("WAVE_17F_BROWSER_REPLAY_IDEMPOTENT: PASS")
            require(not external_api_requests, "Browser made requests to the configured production API host; aborting this E2E.")
            print("WAVE_17F_NO_PRODUCTION_API_REQUESTS: PASS")
            return first, replay
        except BaseException:
            try:
                page.screenshot(path=str(screenshot_path), full_page=True, timeout=15_000)
                print("WAVE_17F_FAILURE_SCREENSHOT:", str(screenshot_path))
            except Exception:
                pass
            if browser_errors:
                print("WAVE_17F_BROWSER_PAGE_ERRORS:", ",".join(browser_errors[:8]))
            # Failure output must identify pending/failed fetches too; response-only
            # diagnostics cannot explain an infinite loading state.
            print("WAVE_17F_LOCAL_API_REQUEST_DIAGNOSTICS:", json.dumps(local_api_requests[-50:], sort_keys=True)[:6000])
            print("WAVE_17F_LOCAL_API_REQUEST_FAILURES:", json.dumps(local_api_request_failures[-30:], sort_keys=True)[:5000])
            print("WAVE_17F_LOCAL_API_RESPONSE_STATUSES:", json.dumps(local_api_response_summaries[-60:], sort_keys=True)[:6000])
            print("WAVE_17F_BLOCKED_PRODUCTION_API_REQUESTS:", json.dumps(external_api_requests[:20], sort_keys=True)[:2500])
            print("WAVE_17F_BROWSER_CONSOLE_ERRORS:", json.dumps(browser_console_errors[:12], sort_keys=True)[:3000])
            if source_list_observations:
                print("WAVE_17F_SOURCE_LIST_RESPONSE_DIAGNOSTICS:", json.dumps(source_list_observations, sort_keys=True)[:5000])
            if local_api_errors:
                print("WAVE_17F_LOCAL_API_ERROR_DIAGNOSTICS:", json.dumps(local_api_errors[-12:], sort_keys=True)[:3500])
            raise
        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass


def main() -> int:
    required_flags = (
        "ENVIRONMENT", "TTL_IEC_CLAIM_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED", "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING", "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    )
    if str(os.environ.get("ENVIRONMENT", "")).strip().lower() != "test" or any(
        str(os.environ.get(name, "")).strip().lower() != "true" for name in required_flags[1:]
    ):
        print("WAVE_17F_ENVIRONMENT_GATE: BLOCKED (required test-only gates are not set)")
        return 2
    if not os.environ.get("TTL_IEC_CURSOR_ENCRYPTION_KEY", "").strip():
        print("WAVE_17F_CURSOR_KEY_GATE: BLOCKED (stable cursor key is missing; do not generate a replacement)")
        return 2

    # The Wave 16 helper checks target host/database, schema, feature gates and
    # app wiring before creating any tenant rows. Import helpers only after the
    # parent runner has established the explicit test environment.
    import iec_general_acquisition_sample_api_e2e as wave16
    base_helpers = wave16.base_helpers
    risk_helpers = wave16.risk_helpers
    from fastapi.testclient import TestClient
    from sqlalchemy import text as sql_text

    run_id = uuid4().hex
    now = datetime.now(timezone.utc).replace(microsecond=0)
    account_id = f"wave17f-account-{run_id[:10]}"
    claim_name = f"Wave 17F browser raw risk + VaR {run_id[:8]}"
    fixture_state = wave16.SampleInstitutionalSourceState(run_id=run_id, account_id=account_id, now=now)
    source_server = source_thread = None
    app = auth_bundle = None
    client = None
    owner_id = workspace_id = None
    profile_id = source_node_id = psc_id = connection_id = grant_id = None
    authorization_scope_ref = None
    claim_id = claim_version = None
    registry_before = checkpoint_before = None
    original_binding_lookup = None
    general_route_module = None
    uvicorn_server = uvicorn_thread = None
    next_process = next_log_handle = None
    next_log_path = None
    server_api_request_trace: list[dict[str, Any]] = []
    engine = None
    success = False
    failure: BaseException | None = None
    stage = "START"

    try:
        stage = "SAMPLE_SOURCE_PREFLIGHT"
        source_server, source_thread = wave16.start_sample_api(fixture_state)
        wave16._sample_api_preflight(fixture_state)
        print("WAVE_17F_SAMPLE_SOURCE_API: PASS")
        print("WAVE_17F_SAMPLE_SOURCE_PERSISTENCE: NONE")

        stage = "STAGING_AND_SCHEMA_PREFLIGHT"
        from app.services.institutional_evidence_connectivity.pagination_checkpoint import FernetCursorProtector
        FernetCursorProtector.from_environment()
        app, auth_bundle, registry_before = base_helpers._preflight_staging(readiness_only=False)
        SessionLocal, create_access_token, User, Workspace, WorkspaceMembership, _RegistryModel, engine = auth_bundle
        checkpoint_before = risk_helpers._staging_checkpoint_preflight(engine)
        require(registry_before == 0, "Canonical Registry baseline is not empty; do not run the browser E2E over unrelated evidence.")
        frontend_root = Path(os.environ["TTL_IEC_REPO_ROOT"]) / "frontend"
        require((frontend_root / "package.json").is_file(), "Frontend package.json is missing.")
        require((frontend_root / "node_modules" / "next" / "dist" / "bin" / "next").is_file(), "Frontend Next.js dependencies are not installed; run npm install in frontend first.")
        print("WAVE_17F_STAGING_SCHEMA_AND_KEY_PREFLIGHT: PASS")

        stage = "CREATE_SYNTHETIC_TENANT"
        print("WAVE_17F_FIXTURE_SETUP_METHOD: AUTHENTICATED_API_SEEDING")
        owner_email = f"iec-wave17f-{run_id}@example.invalid"
        with SessionLocal() as db:
            owner = User(email=owner_email, name=f"IEC Wave17F {run_id[:10]}", role="member", password_hash=None, email_verified=True)
            workspace = Workspace(name=f"IEC Wave17F Browser {run_id[:10]}")
            db.add_all([owner, workspace])
            db.flush()
            # Capture identities before commit so cleanup can still be scoped if
            # the commit succeeds but a subsequent operation fails.
            owner_id, workspace_id = int(owner.id), int(workspace.id)
            db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=owner.id, role="owner"))
            db.commit()
        token = create_access_token(str(owner_id))
        headers = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)
        base = f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"
        print("WAVE_17F_SYNTHETIC_TENANT: PASS")

        stage = "CREATE_PROFILE_AND_CONNECTION"
        profile_doc = base_helpers._api(
            client, "post", f"{base}/profiles", headers=headers, expected=201,
            json_body={
                "legal_name": f"Wave 17F sample institutional risk source {run_id[:8]}",
                "institution_type": "TEST", "jurisdiction": "TEST",
                "operating_model": "WAVE17F_BROWSER_E2E",
                "metadata": {"fixture_marker": wave16.FIXTURE_MARKER, "purpose": "test_only_browser_general_acquisition"},
            }, label="Create Wave17F sample profile",
        )
        profile_id = str(profile_doc.get("institutional_profile_id") or "")
        require(profile_id.startswith("institution:"), "Profile API did not return a canonical institutional profile ID.")
        connection_doc = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources", headers=headers, expected=201,
            json_body={
                "system_key": wave16.SYSTEM_KEY, "system_name": wave16.SYSTEM_NAME,
                "vendor_name": "TTL Wave 17F In-Memory Sample Institutional API",
                "source_role": "RISK", "environment": "TEST", "base_url": wave16.BASE_URL,
                "health_path": wave16.HEALTH_PATH, "capabilities_path": wave16.CAPABILITIES_PATH,
                "acquisition_path": wave16.ACQUISITION_PATH, "auth_mode": "NONE", "credential_reference": None,
                "expected_schema_version": wave16.SCHEMA_VERSION, "evidence_families": ["RISK_POSITION"],
                "record_types": ["RISK_SNAPSHOT"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
                "source_metric_keys": ["var_99_1d"],
            }, label="Register Wave17F sample system",
        )
        connection_id = str(connection_doc.get("system_connection_id") or "")
        source_node_id = str(connection_doc.get("source_node_id") or "")
        psc_id = str(connection_doc.get("psc_id") or "")
        require(connection_id.startswith("iec-inst-api:") and source_node_id.startswith("iec-source:") and psc_id.startswith("psc:"), "Connection response did not return canonical connection/source/PSC identifiers.")
        require(connection_doc.get("acquisition_enabled") is False, "Acquisition unexpectedly enabled before capability discovery and grant.")
        print("WAVE_17F_PROFILE_AND_SOURCE_SETUP: PASS")

        stage = "SOURCE_HEALTH_AND_DISCOVERY"
        tested = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{wave16.FIXTURE_MARKER}: Wave17F browser E2E health proof"},
            label="Test Wave17F source without acquisition",
        )
        require(tested.get("evidence_acquired") is False and int((tested.get("test") or {}).get("http_status", 0)) == 200, "Source health test did not pass without acquiring evidence.")
        discovered = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/discover",
            headers=headers, expected=200,
            json_body={"reason": f"{wave16.FIXTURE_MARKER}: Wave17F browser E2E capability discovery"},
            label="Discover Wave17F source capabilities",
        )
        require(discovered.get("evidence_acquired") is False and discovered.get("acquisition_enabled") is False, "Capability discovery acquired evidence or enabled general acquisition implicitly.")
        require(int(discovered.get("psc_capability_profiles_registered", 0)) >= 1, "No family-scoped PSC capability was persisted.")
        require((discovered.get("system") or {}).get("state") == "CAPABILITIES_DISCOVERED", "Source connection is not capability-discovered.")
        print("WAVE_17F_SOURCE_HEALTH_AND_DISCOVERY: PASS")

        stage = "GRANT_AND_DRAFT_CLAIM"
        start = now - timedelta(hours=2)
        end = now
        start_iso, end_iso = wave16.iso(start), wave16.iso(end)
        authorization_scope_ref = f"wave17f-browser-grant:{run_id}"
        grant_doc = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/authorization-grants", headers=headers, expected=201,
            json_body={
                "source_node_ids": [source_node_id], "psc_ids": [psc_id], "operations": ["ACQUIRE_EVIDENCE"],
                "evidence_families": ["RISK_POSITION"], "record_types": ["RISK_SNAPSHOT"],
                "fields": ["portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
                "source_metric_keys": ["var_99_1d"], "authorized_scope": {"account_ids": [account_id]},
                "authorized_time_scope": {"start": start_iso, "end": end_iso, "as_of": None},
                "authorization_scope_ref": authorization_scope_ref,
                "expires_at": wave16.iso(now + timedelta(minutes=30)), "license_state": "UNKNOWN",
                "consent_reference": f"{wave16.FIXTURE_MARKER}: explicit read-only browser test scope {run_id[:8]}",
                "metadata": {"fixture_marker": wave16.FIXTURE_MARKER, "test_only": True, "purpose": "wave17f_browser_general_acquisition_e2e"},
            }, label="Create Wave17F read-only source grant",
        )
        grant_id = str(grant_doc.get("grant_id") or "")
        require(grant_id and str(grant_doc.get("state", "ACTIVE")).upper() == "ACTIVE" and grant_doc.get("read_only") is True, "Wave17F grant is not active and read-only.")
        claim_doc = base_helpers._api(
            client, "post", f"/api/workspaces/{workspace_id}/claims/ucs", headers=headers, expected=201,
            json_body={
                "claim_type": "RISK", "name": claim_name,
                "institutional_question": "Does the sample institutional risk API expose bounded risk snapshots and a source-computed 1-day 99% VaR metric?",
                "purpose": "Wave17F browser-driven validation of the general IEC acquisition console.",
                "business_context": f"Synthetic in-memory source only; {wave16.FIXTURE_MARKER}.",
                "decision_supported": "No verification or sufficiency decision is performed by acquisition.",
                "evidence_classes": "RISK_SNAPSHOT and source-computed var_99_1d",
                "source_classes": "In-memory synthetic institutional risk API",
                "temporal_scope": {"mode": "PERIOD", "period_start": start_iso, "period_end": end_iso, "as_of_date": None,
                    "lookback_value": None, "lookback_unit": None, "freshness_requirement": "30 days", "temporal_notes": wave16.FIXTURE_MARKER},
                "account_ids": [account_id],
                "boundaries": [
                    {"boundary_type": "ACCOUNT", "values": [account_id], "mode": "INCLUDE", "source": wave16.FIXTURE_MARKER, "required": True, "notes": "Exact synthetic test account scope."},
                    {"boundary_type": "SOURCE_ENVIRONMENT", "values": ["TEST"], "mode": "INCLUDE", "source": wave16.FIXTURE_MARKER, "required": True, "notes": "Test-only source environment."},
                ],
                "verification_method": "Not run in acquisition-only browser E2E.",
                "sufficiency_rules": "No sufficiency evaluation is performed by IEC acquisition.",
                "methodology_notes": f"{wave16.FIXTURE_MARKER}; Wave17F browser E2E only.",
            }, label="Create canonical UCS risk DRAFT",
        )
        nav = claim_doc.get("navigation") or {}
        claim_id = int(nav.get("claim_id") or (claim_doc.get("claim") or {}).get("claim_id") or 0)
        claim_version = int(nav.get("version_number") or (claim_doc.get("claim") or {}).get("version_number") or 0)
        require(claim_id > 0 and claim_version > 0, "Canonical UCS claim API omitted the persisted claim/version identity.")
        require(str((claim_doc.get("metadata") or {}).get("lifecycle", "")).upper() == "DRAFT", "UCS sample claim is not a DRAFT.")

        # Prove the newly created canonical DRAFT is discoverable through the same
        # authenticated read endpoint used by the operator UI before launching a browser.
        # This separates a backend inventory/API problem from browser transport or rendering.
        stage = "CLAIM_INVENTORY_READBACK"
        inventory_doc = base_helpers._api(
            client, "get", f"/api/workspaces/{workspace_id}/claims/ucs",
            headers=headers, expected=200,
            label="Read canonical UCS claim inventory after DRAFT creation",
        )
        inventory_items = inventory_doc.get("claims")
        require(isinstance(inventory_items, list), "Canonical UCS claim inventory response did not contain a claims list.")
        exact_versions = []
        for inventory_item in inventory_items:
            if not isinstance(inventory_item, dict):
                continue
            try:
                same_identity = (
                    int(inventory_item.get("id") or 0) == claim_id
                    and int(inventory_item.get("version_number") or 0) == claim_version
                )
            except (TypeError, ValueError):
                same_identity = False
            if same_identity:
                exact_versions.append(inventory_item)
        matching_drafts = [
            item for item in exact_versions
            if int(item.get("workspace_id") or 0) == workspace_id
            and str(item.get("lifecycle") or "").strip().upper() == "DRAFT"
        ]
        require(
            len(matching_drafts) == 1,
            "Canonical UCS claim inventory did not return exactly one matching persisted DRAFT version; "
            f"total={len(inventory_items)} exact_identity_versions={len(exact_versions)} matching_drafts={len(matching_drafts)}.",
        )
        print("WAVE_17F_PERSISTED_DRAFT_INVENTORY_READBACK: PASS")
        print("WAVE_17F_CLAIM_INVENTORY_READBACK_COUNTS:", json.dumps({
            "total": len(inventory_items),
            "exact_identity_versions": len(exact_versions),
            "matching_drafts": len(matching_drafts),
            "workspace_match": int(matching_drafts[0].get("workspace_id") or 0) == workspace_id,
            "lifecycle": str(matching_drafts[0].get("lifecycle") or "").strip().upper(),
        }, sort_keys=True))
        print("WAVE_17F_READ_ONLY_GRANT_AND_DRAFT: PASS")

        stage = "FRESH_SOURCE_PROOF"
        refreshed = base_helpers._api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{wave16.FIXTURE_MARKER}: refresh source proof immediately before browser E2E"},
            label="Refresh Wave17F source connection proof",
        )
        require(refreshed.get("evidence_acquired") is False and int((refreshed.get("test") or {}).get("http_status", 0)) == 200, "Fresh source test failed or acquired evidence.")
        print("WAVE_17F_FRESH_SOURCE_PROOF: PASS")

        stage = "PROCESS_ONLY_MAPPING"
        from app.api.routes import iec_general_acquisition as general_route
        general_route_module = general_route
        from app.services.institutional_evidence_connectivity.general_acquisition_policy import GENERAL_SOURCE_MAPPING_BINDINGS
        require(GENERAL_SOURCE_MAPPING_BINDINGS == (), "Production mapping binding tuple is not empty; stop without browser acquisition.")
        binding = wave16._build_process_only_test_binding()
        original_binding_lookup = general_route.approved_general_mapping_binding_for

        def process_only_binding(connection):
            if (
                str(getattr(connection, "system_key", "") or "").strip().casefold() == wave16.SYSTEM_KEY
                and str(getattr(connection, "expected_schema_version", "") or "").strip() == wave16.SCHEMA_VERSION
                and str(getattr(connection, "source_role", "") or "").strip().upper() == "RISK"
            ):
                return binding
            return original_binding_lookup(connection)

        general_route.approved_general_mapping_binding_for = process_only_binding
        print("WAVE_17F_PROCESS_ONLY_TEST_MAPPING: PASS")
        client.close()
        client = None

        stage = "START_LOCAL_FASTAPI"
        import uvicorn
        traced_app = _SafeRouteTraceMiddleware(app, server_api_request_trace)
        uvicorn_config = uvicorn.Config(traced_app, host=API_HOST, port=API_PORT, log_level="error", access_log=False)
        print("WAVE_17F_SERVER_API_TRACE: ENABLED (safe method/path/status/duration only)")
        uvicorn_server = uvicorn.Server(uvicorn_config)
        uvicorn_thread = threading.Thread(target=uvicorn_server.run, name="ttl-iec-wave17f-fastapi", daemon=True)
        uvicorn_thread.start()
        _wait_http(API_BASE_URL + "/openapi.json", timeout=90.0)
        print("WAVE_17F_LOCAL_FASTAPI_READY: PASS")

        stage = "START_LOCAL_NEXT"
        next_process, next_log_handle, next_log_path = _start_next(frontend_root, run_id)
        _wait_http(FRONTEND_BASE_URL, process=next_process, timeout=150.0)
        print("WAVE_17F_LOCAL_NEXTJS_READY: PASS")
        print("WAVE_17F_FRONTEND_API_BASE: LOCALHOST_ONLY")

        stage = "BROWSER_INTERACTION"
        first, replay = _browser_journey(
            token=token, workspace_id=workspace_id, profile_id=profile_id,
            claim_name=claim_name, system_name=wave16.SYSTEM_NAME, run_id=run_id,
        )
        require(len(fixture_state.requests) == 2, f"Sample source observed {len(fixture_state.requests)} acquisition page requests; expected exactly two even after replay.")
        require([request.get("cursor") for request in fixture_state.requests] == [None, fixture_state.second_page_cursor], "Sample API page requests did not follow the expected two-page cursor order.")
        print("WAVE_17F_SAMPLE_API_REQUESTS_AFTER_REPLAY: 2")

        stage = "CANONICAL_PERSISTENCE_ASSERTIONS"
        raw_refs = tuple(first.get("registered_evidence_refs") or ())
        metric_refs = tuple(first.get("registered_source_metric_refs") or ())
        require(base_helpers._count_registry(engine) == registry_before + 4, "Global canonical Registry count does not equal baseline + four durable records.")
        with engine.connect() as conn:
            workspace_rows = int(conn.execute(sql_text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
            checkpoint_rows = conn.execute(sql_text(
                f"SELECT state,pages_committed,records_committed,metrics_committed,cursor_ciphertext FROM public.{wave16.CHECKPOINT_TABLE} WHERE workspace_id=:wid"
            ), {"wid": workspace_id}).mappings().all()
        require(workspace_rows == 4, f"Expected four workspace Registry records, observed {workspace_rows}.")
        require(len(checkpoint_rows) == 1, f"Expected one durable checkpoint row, observed {len(checkpoint_rows)}.")
        checkpoint = checkpoint_rows[0]
        require(str(checkpoint.get("state") or "").upper() == "COMPLETED", "Durable browser-test checkpoint is not COMPLETED.")
        require(int(checkpoint.get("pages_committed") or 0) == 2 and int(checkpoint.get("records_committed") or 0) == 2 and int(checkpoint.get("metrics_committed") or 0) == 2, "Durable browser-test checkpoint counters are not 2 pages / 2 records / 2 metrics.")
        from app.services.institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry
        registry_reader = UEASourceMetricRegistry()
        raw_records = registry_reader.read_institutional_raw_evidence_by_canonical_refs(workspace_id=workspace_id, canonical_refs=raw_refs)
        source_metrics = registry_reader.read_source_metrics_by_canonical_refs(workspace_id=workspace_id, canonical_refs=metric_refs)
        require(len(raw_records) == 2 and len(source_metrics) == 2, "Direct canonical Registry readback did not return both evidence classes.")
        require(all(record.record_type == "RISK_SNAPSHOT" for record in raw_records), "Registry raw readback includes a wrong record type.")
        require([metric.metric_key for metric in source_metrics] == ["var_99_1d", "var_99_1d"], "Registry metric readback did not preserve var_99_1d source metric keys.")
        require([tuple(metric.input_evidence_refs) for metric in source_metrics] == [(raw_refs[0],), (raw_refs[1],)], "Metric input lineage is not a deterministic same-page reference to raw evidence.")
        require(replay.get("registered_evidence_refs") == first.get("registered_evidence_refs") and replay.get("registered_source_metric_refs") == first.get("registered_source_metric_refs"), "Completed UI replay changed canonical references.")
        print("WAVE_17F_CANONICAL_REGISTRY_READBACK: PASS")
        print("WAVE_17F_TYPED_METRIC_LINEAGE: PASS")
        print("WAVE_17F_DURABLE_TWO_PAGE_CHECKPOINT: PASS")
        print("WAVE_17F_BROWSER_REPLAY_IDEMPOTENCY: PASS")
        success = True

    except BaseException as exc:
        failure = exc
        print("TRACEBACK_STAGE:", stage)
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            frames.append((Path(tb.tb_frame.f_code.co_filename).name, tb.tb_lineno, tb.tb_frame.f_code.co_name))
            tb = tb.tb_next
        for name, line, func in frames[-10:]:
            print(f"TRACEBACK_FRAME: {name}:{line} in {func}")
        print("IEC_GENERAL_ACQUISITION_BROWSER_E2E: BLOCKED" if isinstance(exc, BrowserE2EFailure) or type(exc).__name__ == "E2EFailure" else "IEC_GENERAL_ACQUISITION_BROWSER_E2E: FAILED")
        print("EXCEPTION_TYPE:", type(exc).__name__)
        print("REASON:", _safe_exception(exc))
        print("WAVE_17F_LOCAL_BACKEND_REQUEST_TRACE:", json.dumps(server_api_request_trace[-100:], sort_keys=True)[:12000])
        if next_log_path and next_log_path.exists():
            try:
                lines = next_log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-18:]
                print("NEXT_LOCAL_LOG_TAIL_BEGIN")
                for line in lines:
                    print(re.sub(r"(?i)postgres(?:ql)?(?:\+[a-z0-9_]+)?://\S+", "[REDACTED_DATABASE_URL]", line)[:300])
                print("NEXT_LOCAL_LOG_TAIL_END")
            except Exception:
                pass

    finally:
        if general_route_module is not None and original_binding_lookup is not None:
            try:
                general_route_module.approved_general_mapping_binding_for = original_binding_lookup
            except Exception:
                pass
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if next_process is not None:
            _stop_process_tree(next_process)
        if next_log_handle is not None:
            try:
                next_log_handle.close()
            except Exception:
                pass
        if uvicorn_server is not None:
            try:
                uvicorn_server.should_exit = True
            except Exception:
                pass
        if uvicorn_thread is not None:
            uvicorn_thread.join(timeout=15)
        if auth_bundle is not None and engine is not None and (workspace_id is not None or owner_id is not None):
            print("WAVE_17F_SYNTHETIC_TENANT_CLEANUP: START")
            try:
                identities = {
                    "institutional_profile_id": profile_id,
                    "source_node_id": source_node_id,
                    "psc_id": psc_id,
                    "system_connection_id": connection_id,
                    "grant_id": grant_id,
                    "authorization_scope_ref": authorization_scope_ref,
                    "claim_id": claim_id,
                    "canonical_evidence_id": None,
                }
                base_helpers._cleanup_synthetic_tenant(engine, workspace_id=workspace_id, owner_user_id=owner_id, identities=identities)
                remaining = base_helpers._cleanup_synthetic_tenant(engine, workspace_id=workspace_id, owner_user_id=owner_id, identities=identities, dry_run=True)
                require(remaining == 0, f"Cleanup dry-run reports {remaining} remaining synthetic table groups.")
                registry_after = base_helpers._count_registry(engine)
                with engine.connect() as conn:
                    workspace_rows_after = int(conn.execute(sql_text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:wid"), {"wid": workspace_id}).scalar_one())
                    checkpoint_after = int(conn.execute(sql_text(f"SELECT COUNT(*) FROM public.{wave16.CHECKPOINT_TABLE}")).scalar_one())
                require(workspace_rows_after == 0, "Synthetic workspace still has canonical Registry rows after cleanup.")
                require(registry_before is None or registry_after == registry_before, "Global Registry baseline was not restored.")
                require(checkpoint_before is None or checkpoint_after == checkpoint_before, "Global checkpoint baseline was not restored.")
                print("WAVE_17F_SYNTHETIC_TENANT_CLEANUP: PASS")
                print("WAVE_17F_REGISTRY_BASELINE_RESTORED: True")
                print("WAVE_17F_CHECKPOINT_BASELINE_RESTORED: True")
            except BaseException as cleanup_exc:
                print("WAVE_17F_SYNTHETIC_TENANT_CLEANUP: FAILED")
                print("CLEANUP_EXCEPTION_TYPE:", type(cleanup_exc).__name__)
                print("CLEANUP_REASON:", _safe_exception(cleanup_exc))
                if failure is None:
                    failure = cleanup_exc
        elif engine is not None:
            try:
                require(registry_before is None or base_helpers._count_registry(engine) == registry_before, "Registry baseline changed before a tenant identity was available for cleanup.")
            except BaseException as cleanup_exc:
                print("WAVE_17F_PRE_SETUP_BASELINE_CHECK: FAILED")
                print("REASON:", _safe_exception(cleanup_exc))
                if failure is None:
                    failure = cleanup_exc
        if engine is not None:
            try:
                engine.dispose()
            except Exception:
                pass
        if source_server is not None:
            try:
                wave16.stop_sample_api(source_server, source_thread)
            except Exception:
                pass

    if success and failure is None:
        print("IEC_GENERAL_ACQUISITION_BROWSER_E2E: PASS")
        print("SCOPE: Edge browser drives local Next.js operator navigation, source/claim selection, general acquisition and replay; live local FastAPI route + JWT/RBAC + loopback sample API + process-only test mapping + staging SQL Registry/checkpoint + cleanup.")
        print("SETUP_BOUNDARY: synthetic profile, connection, grant and DRAFT claim are seeded through authenticated setup API calls; source provisioning forms are not browser-tested in this wave.")
        print("OUT_OF_SCOPE: production mappings, production activation, TVS verdict, claim sufficiency, materialization, lifecycle transitions, non-HTTPS-JSON vendor transports.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
