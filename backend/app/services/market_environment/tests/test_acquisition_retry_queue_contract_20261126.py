import ast
from pathlib import Path


ROUTES_PATH = Path(__file__).resolve().parents[1] / "api" / "routes.py"


def _route_function(name: str):
    module = ast.parse(ROUTES_PATH.read_text(encoding="utf-8"))
    return next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )


def _call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_call_name(node.value)}.{node.attr}"
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    return ""


def _calls(function):
    return [node for node in ast.walk(function) if isinstance(node, ast.Call)]


def test_retry_persists_a_workspace_scoped_request_for_the_dedicated_worker():
    function = _route_function("retry_acquisition_run")
    source = ast.unparse(function)
    calls = _calls(function)

    assert "requested_workspace_id == workspace_id" in source
    assert "run.status != 'FAILED'" in source
    assert "run.attempt_count >= run.max_attempts" in source
    assert "ACQUISITION_RETRY_REQUESTED" in source
    assert any(_call_name(node) == "db.commit" for node in calls)
    assert any(_call_name(node) == "db.refresh" for node in calls)
    assert not any(_call_name(node) == "AcquisitionExecutionService.execute_run" for node in calls)
    assert "result.update({'queued': True, 'execution_mode': 'DEDICATED_WORKER'})" in source
    assert "return result" in source


def test_retry_response_is_the_persisted_pending_run_not_a_provider_result():
    function = _route_function("retry_acquisition_run")
    source = ast.unparse(function)
    calls = _calls(function)
    returned_run_calls = [
        node for node in calls
        if _call_name(node) == "_run" and len(node.args) == 1
        and isinstance(node.args[0], ast.Name) and node.args[0].id == "run"
    ]
    assert returned_run_calls, "Retry acknowledgement must serialize the persisted queue row."
    assert "run.status = 'PENDING'" in source
    assert "run.worker_id = None" in source
    assert "run.lease_expires_at = None" in source


def test_execute_route_queues_work_without_performing_provider_writes():
    function = _route_function("execute_acquisition_run")
    source = ast.unparse(function)
    calls = _calls(function)
    assert "Queue execution; provider writes are owned by the dedicated worker process." in (ast.get_docstring(function) or "")
    assert "requested_workspace_id == workspace_id" in source
    assert any(_call_name(node) == "db.commit" for node in calls)
    assert not any(_call_name(node) == "AcquisitionExecutionService.execute_run" for node in calls)
    assert "result.update({'queued': True, 'execution_mode': 'DEDICATED_WORKER'})" in source


def test_retry_attempt_validation_and_audit_persist_before_queue_acknowledgement():
    function = _route_function("retry_acquisition_run")
    source = ast.unparse(function)
    body = function.body
    commit_index = next(
        index for index, node in enumerate(body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and _call_name(node.value) == "db.commit"
    )
    refresh_index = next(
        index for index, node in enumerate(body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and _call_name(node.value) == "db.refresh"
    )
    assert commit_index < refresh_index
    assert "ACQUISITION_RETRY_REQUESTED" in source
    assert "maximum acquisition attempts" in source.lower()
    assert "future date" in source.lower()
