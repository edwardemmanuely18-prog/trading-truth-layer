from __future__ import annotations
import argparse
from pathlib import Path
import re
import sys


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    frontend = root / "frontend" / "src"

    api = (frontend / "lib" / "api.ts").read_text(encoding="utf-8")
    auth = (frontend / "components" / "AuthProvider.tsx").read_text(encoding="utf-8")
    button = (frontend / "components" / "LogoutButton.tsx").read_text(encoding="utf-8")
    login = (frontend / "app" / "login" / "page.tsx").read_text(encoding="utf-8")

    require("export function primeBrowserCsrfToken()" in api, "CSRF warm-up export is missing")
    logout_api = re.search(r"logout:\s*async\s*\(\)\s*=>\s*\{(?P<body>.*?)\n\s*\},", api, re.S)
    require(logout_api is not None, "api.logout implementation is missing")
    logout_body = logout_api.group("body")
    require('result?.status !== "logged_out"' in logout_body, "Logout must require server revocation confirmation")
    require("finally" not in logout_body, "api.logout must not clear retry state in a finally block")
    require("clearStoredActiveWorkspaceId();" in logout_body and "clearBrowserCsrfTokenCache();" in logout_body,
            "Successful logout must clear client workspace and CSRF state")

    require("useRef<Promise<void> | null>(null)" in auth, "Logout must be single-flight")
    require("void primeBrowserCsrfToken()" in auth, "Authenticated bootstrap must warm CSRF in background")
    require('setLogoutStatus("error")' in auth and "setLogoutError(LOGOUT_FAILURE_MESSAGE)" in auth,
            "Logout failures must be visible")
    catch_part = auth.split("await api.logout();", 1)[1].split("setUser(null);", 1)[0]
    require("return;" in catch_part and "setUser(null)" not in catch_part,
            "Failed logout must preserve authenticated state")
    require('window.location.href = redirectTo || "/login?logout=success"' in auth,
            "Successful logout must redirect with confirmation marker")

    require("disabled={pending || logoutStatus === \"success\"}" in button,
            "Logout control must prevent duplicate submits")
    require("Signing out…" in button and 'role="alert"' in button,
            "Logout control must show progress and retryable error feedback")
    require('searchParams.get("logout") === "success"' in login,
            "Login page must recognize confirmed logout")
    require("You have been signed out successfully." in login,
            "Login page must show a confirmed logout message")

    call_sites = [
        frontend / "components" / "Navbar.tsx",
        frontend / "app" / "page.tsx",
        frontend / "app" / "activity" / "page.tsx",
        frontend / "app" / "import" / "page.tsx",
        frontend / "app" / "schema" / "page.tsx",
    ]
    for path in call_sites:
        source = path.read_text(encoding="utf-8")
        require("LogoutButton" in source, f"Shared logout control missing from {path.relative_to(root)}")
        require("logout()" not in source, f"Legacy direct logout handler remains in {path.relative_to(root)}")

    print("TTL LOGOUT V2 SOURCE CONTRACT: PASS")
    print("Checks: CSRF warm-up; response confirmation; failure-state preservation; single-flight; progress/error UI; login confirmation; all 5 active entry points")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"TTL LOGOUT V2 SOURCE CONTRACT: FAIL: {exc}", file=sys.stderr)
        raise
