"""Source-contract tests for PTL B2 durable Registry discovery dispatch.

These checks deliberately avoid a database connection. Full API/RLS and
workspace-isolation acceptance remains part of the repository integration run.
"""
from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "app/services/public_trust_layer_v2/services/entity_discovery_service.py"
WORKER = ROOT / "app/services/public_trust_layer_v2/services/entity_discovery_worker.py"
ROUTE = ROOT / "app/api/routes/ptl_entity_discovery_v2.py"
MODEL = ROOT / "app/models/ptl_entity_discovery_v2.py"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tree(path: Path) -> ast.Module:
    return ast.parse(_source(path), filename=str(path))


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    matches = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    assert len(matches) == 1, f"expected one top-level function named {name}"
    return matches[0]


def _calls(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Name):
                found.add(child.func.id)
            elif isinstance(child.func, ast.Attribute):
                found.add(child.func.attr)
    return found


def test_run_model_supports_queued_worker_lifecycle_without_schema_addition():
    tree = _tree(MODEL)
    source = _source(MODEL)
    assert '"QUEUED"' in source
    assert "'RUNNING'" in source
    run_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "PTLEntityDiscoveryRunV2")
    columns = {node.targets[0].id for node in run_class.body if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    assert "run_context_json" in columns
    assert "run_status" in columns


def test_queue_persists_private_cursor_and_worker_state_before_dispatch():
    tree = _tree(SERVICE)
    queue = _function(tree, "queue_discovery_run")
    source = ast.get_source_segment(_source(SERVICE), queue) or ""
    assert 'run_status="QUEUED"' in source
    assert '"_execution"' in source
    assert '"_worker"' in source
    assert '"after_registered_at"' in source
    assert '"after_evidence_id"' in source
    assert "db.commit()" in source


def test_public_run_payload_never_exposes_private_execution_cursor_or_lease_owner():
    tree = _tree(SERVICE)
    payload = _function(tree, "_run_payload")
    source = ast.get_source_segment(_source(SERVICE), payload) or ""
    assert 'context.pop("_execution"' in source
    assert 'context.pop("_worker"' in source
    assert '"dispatch_available"' in source
    assert '"worker_attempt_count"' in source


def test_worker_uses_independent_rls_scoped_sessions_and_database_lease():
    tree = _tree(WORKER)
    source = _source(WORKER)
    run_worker = _function(tree, "_run_worker")
    heartbeat = _function(tree, "_start_lease_heartbeat")
    claim = _function(tree, "_claim_discovery_run")

    assert "ThreadPoolExecutor" in source
    assert "set_rls_workspace_context" in source
    assert "verified_workspace_rls_scope" in source
    assert "with_for_update" in source
    assert "lease_owner" in source
    assert "lease_expires_at" in source
    assert "_has_committed_outputs" in source
    assert "db.expire(row)" in (ast.get_source_segment(source, claim) or "")
    assert "get_db" in _calls(run_worker)
    assert "get_db" in _calls(heartbeat)
    assert "lease_lost_event" in source


def test_scanner_fences_final_commit_against_superseded_or_expired_worker():
    tree = _tree(SERVICE)
    scanner = _function(tree, "start_discovery_run")
    source = ast.get_source_segment(_source(SERVICE), scanner) or ""
    assert "lease_lost_event" in source
    assert "lease_owner" in source
    assert "lease_expiry <= datetime.now(timezone.utc)" in source
    assert "populate_existing()" in source


def test_existing_authorized_post_handles_create_and_resume_without_new_route():
    tree = _tree(ROUTE)
    source = _source(ROUTE)
    posts = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "post_ptl_entity_discovery_run"
    ]
    assert len(posts) == 1
    assert 'require_route_policy("ptl.entity_discovery.runs.create")' in source
    assert "payload.discovery_run_id" in source
    assert "prepare_discovery_run_dispatch" in source
    assert "queue_discovery_run" in source
    assert "submit_entity_discovery_run" in source
    assert 'entity-discovery-runs/{discovery_run_id}/dispatch' not in source
