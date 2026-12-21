from __future__ import annotations

from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_legacy_paddle_callback_path_uses_shared_v2_inbox_with_legacy_secret() -> None:
    routes = (BACKEND_ROOT / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")

    assert 'paddle_webhook_compat_router = APIRouter(prefix="/billing"' in routes
    assert '@paddle_webhook_compat_router.post("/webhook/paddle"' in routes
    assert "async def receive_legacy_path_paddle_webhook(" in routes
    assert "async def _receive_paddle_webhook_to_v2_inbox(" in routes
    assert "return await _receive_paddle_webhook_to_v2_inbox(" in routes

    compat_start = routes.index("async def receive_legacy_path_paddle_webhook(")
    compat_end = routes.find("\n\n", compat_start)
    compat_handler = routes[compat_start:compat_end]
    assert 'signing_secret=getattr(settings, "PADDLE_WEBHOOK_SECRET", None)' in compat_handler


def test_canonical_v2_paddle_callback_keeps_its_dedicated_secret() -> None:
    routes = (BACKEND_ROOT / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")

    v2_start = routes.index('async def receive_paddle_webhook(')
    v2_end = routes.index("# Paddle's existing legacy-path destination", v2_start)
    v2_handler = routes[v2_start:v2_end]

    assert 'signing_secret=getattr(settings, "PADDLE_V2_WEBHOOK_SECRET", None)' in v2_handler
    assert 'signing_secret=getattr(settings, "PADDLE_WEBHOOK_SECRET", None)' not in v2_handler


def test_both_destinations_share_the_same_verified_v2_event_inbox() -> None:
    routes = (BACKEND_ROOT / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")

    helper_start = routes.index("async def _receive_paddle_webhook_to_v2_inbox(")
    helper_end = routes.index('@router.post("/webhooks/paddle"', helper_start)
    helper = routes[helper_start:helper_end]

    assert "verify_paddle_signature(" in helper
    assert "parse_verified_event(" in helper
    assert "ttl.paddle_webhook_verified" in helper
    assert "ttl_paddle_webhook_events_v2" in helper
    assert "ttl_billing_v2_webhook_duplicate_matches" in helper
    assert "signature_verified" in helper


def test_legacy_paddle_callback_alias_is_mounted_without_enabling_v1_billing() -> None:
    main = (BACKEND_ROOT / "app/main.py").read_text(encoding="utf-8")

    assert (
        "from app.api.routes.billing_v2 import paddle_webhook_compat_router"
        in main
    )
    alias_mount = 'app.include_router(paddle_webhook_compat_router, prefix="/api")'
    v1_gate = 'if bool(getattr(settings, "TTL_BILLING_V1_COMPATIBILITY_ENABLED", False)):'
    v1_router_mount = 'app.include_router(billing_router, prefix="/api")'

    assert alias_mount in main
    assert main.index(alias_mount) < main.index(v1_gate)
    assert main.index(alias_mount) < main.index(v1_router_mount)
    # V1 compatibility remains opt-in and is not enabled to restore Paddle webhooks.
    assert v1_gate in main
