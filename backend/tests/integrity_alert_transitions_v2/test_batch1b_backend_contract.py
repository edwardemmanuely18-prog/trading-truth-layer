import os
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND = REPO_ROOT / "backend" / "app"


def _read(relative: str) -> str:
    return (BACKEND / relative).read_text(encoding="utf-8")


def test_manual_alert_routes_require_v2_workspace_and_operating_access():
    source = _read("api/routes/integrity_alerts.py")
    assert "get_v2_workspace_authorization" in source
    assert 'require_v2_domain_access("evidence_registry", "operating")' in source
    assert "workspace_id: int" in source
    assert "actor_id=str(current_user.id)" in source
    assert 'actor_kind="internal_user"' in source


def test_alert_feed_patcher_preserves_existing_response_serialization():
    import importlib.util

    patcher_path = Path(os.environ["TTL_BATCH1B_PACKAGE_ROOT"]) / "tools" / "Apply-TTLBatch1B-BackendPatch.py"
    spec = importlib.util.spec_from_file_location("ttl_batch1b_patcher", patcher_path)
    patcher = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(patcher)

    original = """from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.models.integrity_alert import IntegrityAlert

router = APIRouter(prefix="/integrity-alert-feed")

@router.get("/{workspace_id}")
def get_alert_feed(workspace_id: int, db: Session = Depends(get_db)):
    alerts = db.query(IntegrityAlert).filter(IntegrityAlert.workspace_id == workspace_id).all()
    return [{"id": alert.id, "legacy_message": alert.message, "status": alert.status} for alert in alerts]
"""
    patched = patcher.patch_integrity_alert_feed(original)
    assert "dependencies=[Depends(_READ_INTEGRITY_ALERTS)]" in patched
    assert 'require_v2_domain_access("trust_intelligence", "read_only")' in patched
    assert "IntegrityAlertEffectiveState as IntegrityAlert" in patched
    assert '"legacy_message": alert.message' in patched
    assert '"status": alert.status' in patched


def test_application_transition_service_records_audit_without_committing_early():
    source = _read("services/integrity/alert_transition_service.py")
    assert "ttl_integrity_alert_apply_transition_v2" in source
    assert "log_audit_event" in source
    assert "commit=False" in source
    assert "expected_status" in source


def test_legacy_integrity_common_no_longer_assigns_original_status():
    source = _read("services/integrity/common.py")
    assert "transition_alert_status" in source
    assert "IntegrityAlertEffectiveState.status == \"open\"" in source
    assert "alert.status =" not in source


def test_effective_view_mapping_uses_private_metadata_registry():
    source = _read("models/integrity_alert_effective_state.py")
    assert "registry(metadata=MetaData())" in source
    assert "ttl_integrity_alert_effective_v2" in source
    assert "Base.metadata" not in source


def test_internal_actor_context_is_bound_to_authenticated_workspace_transaction():
    source = _read("services/integrity/alert_transition_service.py")
    assert "current_setting('ttl.workspace_id', true)" in source
    assert "set_config('ttl.user_id', :user_id, true)" in source
    assert source.index("scoped_workspace is None") < source.index("set_config('ttl.user_id'")


def test_status_filter_queries_return_effective_state_objects():
    import importlib.util

    patcher_path = Path(os.environ["TTL_BATCH1B_PACKAGE_ROOT"]) / "tools" / "Apply-TTLBatch1B-BackendPatch.py"
    spec = importlib.util.spec_from_file_location("ttl_batch1b_patcher_status", patcher_path)
    patcher = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(patcher)

    original = """alerts = (
    db.query(IntegrityAlert)
    .filter(
        IntegrityAlert.workspace_id == workspace_id,
        IntegrityAlert.status == "open",
    )
    .all()
)
"""
    patched = patcher.replace_status_query_with_view(original, expected=1)
    assert "db.query(IntegrityAlertEffectiveState)" in patched
    assert "IntegrityAlertEffectiveState.status" in patched
    assert ".join(" not in patched
