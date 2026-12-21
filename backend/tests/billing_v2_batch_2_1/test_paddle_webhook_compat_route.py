from __future__ import annotations

from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_legacy_paddle_callback_path_delegates_to_v2_verified_receiver() -> None:
    routes = (BACKEND_ROOT / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")

    assert 'paddle_webhook_compat_router = APIRouter(prefix="/billing"' in routes
    assert '@paddle_webhook_compat_router.post("/webhook/paddle"' in routes
    assert "async def receive_legacy_path_paddle_webhook(" in routes
    assert "return await receive_paddle_webhook(request, db)" in routes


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
