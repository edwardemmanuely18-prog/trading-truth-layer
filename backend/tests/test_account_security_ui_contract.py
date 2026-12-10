from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = BACKEND_ROOT.parent / "frontend"


def _frontend(relative: str) -> str:
    return (FRONTEND_ROOT / relative).read_text(encoding="utf-8-sig")


def test_sessions_page_is_registered_under_account_security_navigation():
    page = _frontend("src/app/security/sessions/page.tsx")
    shell = _frontend("src/components/AccountSecurityShell.tsx")
    passkeys = _frontend("src/app/security/passkeys/page.tsx")

    assert 'activeTab="sessions"' in page
    assert 'activeTab="passkeys"' in passkeys
    assert 'href: "/security/sessions"' in shell
    assert 'href: "/security/passkeys"' in shell
    assert 'aria-label="Account security"' in shell


def test_sessions_ui_uses_the_account_security_api_contract():
    page = _frontend("src/app/security/sessions/page.tsx")
    api = _frontend("src/lib/account-security-api.ts")

    for endpoint in (
        '"/auth/sessions"',
        '"/auth/security-events"',
        '"/auth/mfa/step-up/challenge"',
        '"/auth/mfa/step-up/verify"',
        '"/auth/mfa/step-up/passkey/options"',
        '"/auth/mfa/step-up/passkey/verify"',
    ):
        assert endpoint in api

    assert "accountSecurityApi.revokeSession(action.sessionId)" in page
    assert "accountSecurityApi.revokeOtherSessions()" in page
    assert "getPasskeyAssertion(options.public_key)" in page
    assert "verifyStepUpTotp" in page


def test_sessions_ui_preserves_current_session_and_uses_masked_network_metadata():
    page = _frontend("src/app/security/sessions/page.tsx")

    assert "session.is_current" in page
    assert "session.ip_address_masked" in page
    assert "current browser" in page.lower()
    assert "window.confirm" in page
    assert "token_hash" not in page
    assert "document.cookie" not in page


def test_account_security_api_uses_csrf_aware_same_origin_browser_fetch():
    api = _frontend("src/lib/account-security-api.ts")
    assert 'import { browserFetch } from "./api"' in api
    assert "await browserFetch(path" in api
    assert 'method: "DELETE"' in api
    assert 'method: "POST"' in api
