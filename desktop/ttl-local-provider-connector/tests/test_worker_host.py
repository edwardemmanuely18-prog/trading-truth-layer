import asyncio
import hashlib
import shutil
import sys
from pathlib import Path

import pytest
import ttl_local_provider_connector.runtime.worker_host as worker_module

_PRODUCTION_WORKER_EXECUTION_GATE = worker_module._assert_worker_execution_allowed

@pytest.fixture(autouse=True)
def _test_process_only_sandbox(monkeypatch):
    # Process groups make the test fixtures clean up descendants; they are not
    # treated as a production sandbox. The production factory remains fail-closed.
    monkeypatch.setattr(worker_module, "_create_worker_containment", lambda: None)
    monkeypatch.setattr(worker_module, "_verify_package_for_launch", lambda *_args: None)
    monkeypatch.setattr(worker_module, "_assert_worker_execution_allowed", lambda *_args: None)

from ttl_local_provider_connector.contracts.worker_protocol import WorkerRequest
from ttl_local_provider_connector.runtime.worker_host import (
    WorkerExecutionError,
    WorkerLaunchSpec,
    WorkerProcessHost,
)


FIXTURE = Path(__file__).parent / "fixtures" / "worker_echo.py"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_request(**changes) -> WorkerRequest:
    values = {
        "request_id": "0f7c8ad4-b0c4-4c20-9ae1-9a71688cc4d2",
        "provider_id": "ibkr",
        "operation": "verify",
        "connection_ref": "connection-ref-1",
        "environment": "demo",
        "credential_refs": ("ibkr.connection.paper",),
        "account_ref": "account-ref-1",
        "evidence_categories": ("accounts", "balances"),
        "parameters": {},
    }
    values.update(changes)
    return WorkerRequest(**values)


def make_host(tmp_path: Path, *, timeout: float = 5.0) -> WorkerProcessHost:
    package_root = tmp_path / "ibkr-pack"
    package_root.mkdir()
    entrypoint = package_root / "worker_echo.py"
    shutil.copyfile(FIXTURE, entrypoint)

    spec = WorkerLaunchSpec(
        provider_id="ibkr",
        package_root=package_root,
        runtime_executable=Path(sys.executable).resolve(),
        runtime_sha256=sha256(Path(sys.executable).resolve()),
        entrypoint="worker_echo.py",
        entrypoint_sha256=sha256(entrypoint),
        allowed_operations=frozenset({"verify", "health_check"}),
        interpreter_flags=("-I", "-u"),
        timeout_seconds=timeout,
    )
    return WorkerProcessHost({"ibkr": spec}, max_concurrency=2)


@pytest.mark.asyncio
async def test_worker_host_executes_one_correlated_request_over_private_pipes(tmp_path):
    host = make_host(tmp_path)
    response = await host.execute(make_request())

    assert response.outcome == "succeeded"
    assert response.request_id == "0f7c8ad4-b0c4-4c20-9ae1-9a71688cc4d2"
    assert response.provider_id == "ibkr"
    assert response.operation == "verify"
    assert response.evidence_refs == ("test-evidence-1",)
    assert response.result == {"credential_refs_seen": ["ibkr.connection.paper"]}

    health = host.health()
    assert health.status == "ready"
    assert health.active_processes == 0
    assert health.requests_succeeded == 1
    assert health.requests_failed == 0


@pytest.mark.asyncio
async def test_worker_host_rejects_unregistered_provider_and_disallowed_operation(tmp_path):
    host = make_host(tmp_path)

    with pytest.raises(WorkerExecutionError, match="worker_not_registered"):
        await host.execute(make_request(provider_id="unregistered"))

    with pytest.raises(WorkerExecutionError, match="operation_not_enabled"):
        await host.execute(make_request(operation="connect"))

    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_fails_closed_when_pinned_entrypoint_changes(tmp_path):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    (definition.package_root / definition.entrypoint).write_text("# changed after registration")

    with pytest.raises(WorkerExecutionError, match="worker_entrypoint_integrity_mismatch"):
        await host.execute(make_request())

    assert host.health().requests_failed == 1
    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_times_out_and_reaps_the_worker_process(tmp_path):
    host = make_host(tmp_path, timeout=2.0)

    with pytest.raises(WorkerExecutionError, match="worker_timeout"):
        await host.execute(make_request(parameters={"mode": "sleep", "seconds": 5}))

    assert host.health().active_processes == 0
    assert host.health().last_error_code == "worker_timeout"


@pytest.mark.asyncio
async def test_worker_host_rejects_nonzero_exit_and_correlation_mismatch(tmp_path):
    host = make_host(tmp_path)

    with pytest.raises(WorkerExecutionError, match="worker_exit_nonzero"):
        await host.execute(make_request(parameters={"mode": "exit"}))

    with pytest.raises(WorkerExecutionError, match="worker_response_correlation_mismatch"):
        await host.execute(make_request(parameters={"mode": "wrong-correlation"}))


@pytest.mark.asyncio
async def test_worker_host_rejects_multiple_response_frames(tmp_path):
    host = make_host(tmp_path)

    with pytest.raises(WorkerExecutionError, match="worker_multiple_responses"):
        await host.execute(make_request(parameters={"mode": "extra"}))

    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_does_not_surface_worker_stderr_or_accept_secret_environment(tmp_path):
    host = make_host(tmp_path)

    response = await host.execute(make_request(parameters={"mode": "stderr"}))
    assert response.outcome == "succeeded"
    assert "never-forward-this-value" not in repr(host.health())
    assert not hasattr(host.health(), "stderr")

    definition = host._definitions["ibkr"]
    with pytest.raises(ValueError, match="non-allowlisted"):
        WorkerLaunchSpec(
            provider_id="ibkr",
            package_root=definition.package_root,
            runtime_executable=definition.runtime_executable,
            runtime_sha256=definition.runtime_sha256,
            entrypoint=definition.entrypoint,
            entrypoint_sha256=definition.entrypoint_sha256,
            environment={"IBKR_PASSWORD": "not-allowed"},
        )


@pytest.mark.asyncio
async def test_worker_host_close_stops_new_work(tmp_path):
    host = make_host(tmp_path)
    await host.close()

    with pytest.raises(WorkerExecutionError, match="worker_host_closed"):
        await host.execute(make_request())

    assert host.health().status == "closed"
    assert host.health().ready is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "error_code"),
    [
        ("no-response", "worker_no_response"),
        ("malformed", "worker_protocol_violation"),
        ("oversized-response", "worker_protocol_violation"),
        ("self-verify", "worker_verification_assertion_rejected"),
    ],
)
async def test_worker_host_rejects_invalid_worker_outputs(tmp_path, mode, error_code):
    host = make_host(tmp_path)
    with pytest.raises(WorkerExecutionError, match=error_code):
        await host.execute(make_request(parameters={"mode": mode}))
    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_rejects_runtime_hash_mismatch(tmp_path):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    wrong_runtime_hash = "0" * 64
    bad_spec = WorkerLaunchSpec(
        provider_id="ibkr",
        package_root=definition.package_root,
        runtime_executable=definition.runtime_executable,
        runtime_sha256=wrong_runtime_hash,
        entrypoint=definition.entrypoint,
        entrypoint_sha256=definition.entrypoint_sha256,
        allowed_operations=definition.allowed_operations,
        interpreter_flags=definition.interpreter_flags,
        timeout_seconds=definition.timeout_seconds,
    )
    bad_host = WorkerProcessHost({"ibkr": bad_spec})
    with pytest.raises(WorkerExecutionError, match="worker_runtime_integrity_mismatch"):
        await bad_host.execute(make_request())
    assert bad_host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_rejects_symlinked_entrypoint(tmp_path):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    outside = tmp_path / "outside_worker.py"
    shutil.copyfile(definition.package_root / definition.entrypoint, outside)
    linked = definition.package_root / "linked_worker.py"
    try:
        linked.symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlink creation is not available on this runner: {exc}")
    spec = WorkerLaunchSpec(
        provider_id="ibkr",
        package_root=definition.package_root,
        runtime_executable=definition.runtime_executable,
        runtime_sha256=definition.runtime_sha256,
        entrypoint="linked_worker.py",
        entrypoint_sha256=sha256(outside),
        allowed_operations=definition.allowed_operations,
    )
    linked_host = WorkerProcessHost({"ibkr": spec})
    with pytest.raises(WorkerExecutionError, match="worker_entrypoint_symlink_rejected"):
        await linked_host.execute(make_request())


def test_worker_launch_spec_rejects_unsafe_entrypoint_and_flags(tmp_path):
    package_root = tmp_path / "package"
    package_root.mkdir()
    runtime = Path(sys.executable).resolve()
    common = {
        "provider_id": "ibkr",
        "package_root": package_root,
        "runtime_executable": runtime,
        "runtime_sha256": sha256(runtime),
        "entrypoint_sha256": "a" * 64,
    }
    with pytest.raises(ValueError, match="safe relative"):
        WorkerLaunchSpec(entrypoint="../escape.py", **common)
    with pytest.raises(ValueError, match="safe relative"):
        WorkerLaunchSpec(entrypoint=r"\\\\host\\share\\escape.py", **common)
    with pytest.raises(ValueError, match="unsupported option"):
        WorkerLaunchSpec(entrypoint="worker.py", interpreter_flags=("-c",), **common)


@pytest.mark.asyncio
async def test_worker_host_bounds_queue_when_concurrency_is_saturated(tmp_path):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    host = WorkerProcessHost({"ibkr": definition}, max_concurrency=1, max_queued_requests=0)

    first = asyncio.create_task(
        host.execute(make_request(parameters={"mode": "sleep", "seconds": 0.4}))
    )
    for _ in range(100):
        if host.health().active_processes:
            break
        await asyncio.sleep(0.02)
    assert host.health().active_processes == 1
    with pytest.raises(WorkerExecutionError, match="worker_queue_full"):
        await host.execute(make_request(parameters={"mode": "sleep", "seconds": 0.1}))
    await first
    assert host.health().queued_requests == 0
    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_cancellation_terminates_active_worker(tmp_path):
    host = make_host(tmp_path)
    task = asyncio.create_task(
        host.execute(make_request(parameters={"mode": "sleep", "seconds": 5}))
    )
    for _ in range(50):
        if host.health().active_processes:
            break
        await asyncio.sleep(0.02)
    assert host.health().active_processes == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert host.health().active_processes == 0
    assert host.health().last_error_code == "worker_request_cancelled"


@pytest.mark.asyncio
async def test_worker_host_close_terminates_active_worker(tmp_path):
    host = make_host(tmp_path)
    task = asyncio.create_task(
        host.execute(make_request(parameters={"mode": "sleep", "seconds": 5}))
    )
    for _ in range(50):
        if host.health().active_processes:
            break
        await asyncio.sleep(0.02)
    assert host.health().active_processes == 1

    await host.close()
    with pytest.raises(WorkerExecutionError, match="worker_exit_nonzero|worker_no_response|worker_pipe_failure"):
        await task

    assert host.health().closed is True
    assert host.health().active_processes == 0


def test_runtime_exports_worker_host_contract():
    from ttl_local_provider_connector.runtime import (
        WorkerExecutionError as ExportedWorkerExecutionError,
        WorkerHostHealth,
        WorkerLaunchSpec as ExportedWorkerLaunchSpec,
        WorkerProcessHost as ExportedWorkerProcessHost,
    )

    assert ExportedWorkerExecutionError is WorkerExecutionError
    assert ExportedWorkerLaunchSpec is WorkerLaunchSpec
    assert ExportedWorkerProcessHost is WorkerProcessHost
    assert WorkerHostHealth.__name__ == "WorkerHostHealth"


@pytest.mark.asyncio
async def test_worker_host_terminates_worker_when_stderr_exceeds_limit(tmp_path):
    host = make_host(tmp_path)
    with pytest.raises(WorkerExecutionError, match="worker_stderr_limit_exceeded"):
        await host.execute(make_request(parameters={"mode": "stderr-large"}))
    assert host.health().active_processes == 0
    assert host.health().last_error_code == "worker_stderr_limit_exceeded"


@pytest.mark.asyncio
async def test_worker_host_close_wakes_and_rejects_queued_requests(tmp_path):
    base_host = make_host(tmp_path)
    definition = base_host._definitions["ibkr"]
    host = WorkerProcessHost(
        {"ibkr": definition},
        max_concurrency=1,
        max_queued_requests=1,
    )
    active = asyncio.create_task(
        host.execute(make_request(parameters={"mode": "sleep", "seconds": 5}))
    )
    for _ in range(100):
        if host.health().active_processes:
            break
        await asyncio.sleep(0.02)
    assert host.health().active_processes == 1

    queued = asyncio.create_task(host.execute(make_request()))
    for _ in range(100):
        if host.health().queued_requests:
            break
        await asyncio.sleep(0.01)
    assert host.health().queued_requests == 1

    await host.close()
    with pytest.raises(WorkerExecutionError, match="worker_host_closed"):
        await queued
    with pytest.raises(WorkerExecutionError):
        await active
    assert host.health().queued_requests == 0
    assert host.health().active_processes == 0


@pytest.mark.asyncio
async def test_production_worker_host_fails_closed_without_platform_sandbox(tmp_path, monkeypatch):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    monkeypatch.setattr(
        worker_module,
        "_create_worker_containment",
        lambda: (_ for _ in ()).throw(WorkerExecutionError("worker_os_sandbox_unavailable")),
    )
    production_host = WorkerProcessHost({"ibkr": definition})

    with pytest.raises(WorkerExecutionError, match="worker_os_sandbox_unavailable"):
        await production_host.execute(make_request())

    assert production_host.health().active_processes == 0


@pytest.mark.asyncio
async def test_worker_host_rejects_untrusted_package_before_process_creation(tmp_path, monkeypatch):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    monkeypatch.setattr(
        worker_module,
        "_verify_package_for_launch",
        lambda *_args: (_ for _ in ()).throw(WorkerExecutionError("package_signing_key_revoked_or_unknown")),
    )
    trusted = WorkerProcessHost({"ibkr": definition}, package_trust_store=object())
    with pytest.raises(WorkerExecutionError, match="package_signing_key_revoked_or_unknown"):
        await trusted.execute(make_request())
    assert trusted.health().active_processes == 0


@pytest.mark.asyncio
async def test_windows_worker_is_assigned_to_job_before_resume(tmp_path, monkeypatch):
    import os
    if os.name != "nt":
        pytest.skip("Windows Job Object integration test.")
    from ttl_local_provider_connector.platform.windows_job import WindowsJobObject

    host = make_host(tmp_path)
    monkeypatch.setattr(worker_module, "_create_worker_containment", WindowsJobObject)
    response = await host.execute(make_request())
    assert response.outcome == "succeeded"
    assert host.health().active_processes == 0



def test_worker_readiness_fails_closed_without_trust_store(tmp_path):
    host = make_host(tmp_path)
    readiness = host.readiness()
    assert readiness.status == "blocked"
    assert readiness.registered_workers == 1
    assert readiness.verified_workers == 0
    assert readiness.trust_store_configured is False
    assert readiness.execution_ready is False
    assert "package_trust_store_unavailable" in readiness.issues
    assert "worker_full_sandbox_policy_unavailable" in readiness.issues


def test_worker_readiness_reports_partial_windows_job_boundary_or_missing_helper(tmp_path, monkeypatch):
    import ttl_local_provider_connector.runtime.worker_host as worker_module

    host = make_host(tmp_path)
    trust = object()
    host._package_trust_store = trust
    monkeypatch.setattr(worker_module.os, "name", "nt")
    monkeypatch.setattr(worker_module, "_verify_package_for_launch", lambda *_args: None)
    readiness = host.readiness()

    assert readiness.containment_mode == "windows_job_object_partial"
    assert readiness.full_security_boundary is False
    assert readiness.execution_ready is False
    assert "worker_full_sandbox_policy_unavailable" in readiness.issues


@pytest.mark.asyncio
async @pytest.mark.asyncio
async def test_production_worker_execution_fails_closed_before_process_creation(tmp_path, monkeypatch):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    production_host = WorkerProcessHost({"ibkr": definition})
    monkeypatch.setattr(worker_module, "_worker_containment_mode", lambda: "unavailable")
    monkeypatch.setattr(
        worker_module,
        "_assert_worker_execution_allowed",
        _PRODUCTION_WORKER_EXECUTION_GATE,
    )
    calls = []
    async def forbidden_spawn(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("worker process must not be spawned")

    monkeypatch.setattr(worker_module.asyncio, "create_subprocess_exec", forbidden_spawn)

    with pytest.raises(WorkerExecutionError, match="worker_os_sandbox_unavailable"):
        await production_host.execute(make_request())

    assert calls == []
    assert production_host.health().active_processes == 0


def test_worker_readiness_is_blocked_without_complete_sandbox_even_with_trust_store(tmp_path):
    host = make_host(tmp_path)
    readiness = host.readiness()
    assert readiness.execution_ready is False
    assert readiness.full_security_boundary is False
    assert readiness.containment_mode in {"unavailable", "windows_job_object_partial"}
    assert "worker_full_sandbox_policy_unavailable" in readiness.issues


@pytest.mark.asyncio
async def test_worker_host_execution_gate_rejects_partial_windows_job_isolation(tmp_path, monkeypatch):
    host = make_host(tmp_path)
    definition = host._definitions["ibkr"]
    partial_windows_host = WorkerProcessHost({"ibkr": definition})
    monkeypatch.setattr(
        worker_module,
        "_worker_containment_mode",
        lambda: "windows_job_object_partial",
    )
    monkeypatch.setattr(
        worker_module,
        "_assert_worker_execution_allowed",
        _PRODUCTION_WORKER_EXECUTION_GATE,
    )
    spawned = []

    async def forbidden_spawn(*_args, **_kwargs):
        spawned.append(True)
        raise AssertionError("partial Job Object policy must not run provider code")

    monkeypatch.setattr(worker_module.asyncio, "create_subprocess_exec", forbidden_spawn)
    with pytest.raises(WorkerExecutionError, match="worker_full_sandbox_policy_unavailable"):
        await partial_windows_host.execute(make_request())
    assert spawned == []
    assert partial_windows_host.health().active_processes == 0
