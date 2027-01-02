"""One-shot provider worker host with platform-enforced process containment.

Windows workers are assigned to a kill-on-close Job Object before their
suspended primary thread is resumed. Other platforms fail closed until a
separately signed and provisioned sandbox helper is integrated. The explicit
unsafe test switch is for isolated CI fixtures only.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import signal
import stat
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from types import MappingProxyType
from typing import Mapping

from ttl_local_provider_connector.contracts.worker_protocol import (
    ALLOWED_OPERATIONS,
    MAX_FRAME_BYTES,
    WorkerProtocolError,
    WorkerRequest,
    WorkerResponse,
    decode_frame,
    encode_frame,
)


class WorkerExecutionError(RuntimeError):
    """A worker could not be safely started or did not complete its request."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Provider worker failed ({code}).")


_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ALLOWED_INTERPRETER_FLAGS = frozenset({"-I", "-u", "-B"})
_ALLOWED_ENVIRONMENT_KEYS = frozenset({
    "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
    "LANG", "LC_ALL",
})
_MAX_STDERR_BYTES = 64 * 1024
_STDERR_DRAIN_CHUNK = 4096


def _verify_package_for_launch(package_root: Path, provider_id: str, trust_store) -> None:
    """Revalidate the signed package and installed file tree immediately before launch."""
    try:
        from ttl_local_provider_connector.runtime.package_trust import (
            verify_installed_package_for_launch,
        )
        manifest, _digest = verify_installed_package_for_launch(
            package_root, provider_id, trust_store
        )
        if manifest.provider_id != provider_id:
            raise WorkerExecutionError("worker_package_provider_mismatch")
    except WorkerExecutionError:
        raise
    except Exception as exc:
        code = getattr(exc, "code", None)
        if isinstance(code, str) and code.startswith("package_"):
            raise WorkerExecutionError(code) from exc
        raise WorkerExecutionError("worker_package_untrusted") from exc


def _worker_containment_mode() -> str:
    """Describe only the current process containment implementation."""
    return "windows_job_object_partial" if os.name == "nt" else "unavailable"


def _create_worker_containment():
    """Return an OS-enforced containment handle or fail closed.

    Tests replace this private factory with a platform-specific fixture;
    application callers have no public process-only bypass.
    """
    if os.name != "nt":
        raise WorkerExecutionError("worker_os_sandbox_unavailable")
    try:
        from ttl_local_provider_connector.platform.windows_job import WindowsJobObject
        return WindowsJobObject()
    except Exception as exc:
        raise WorkerExecutionError("worker_job_object_unavailable") from exc


def _assert_worker_execution_allowed(host: "WorkerProcessHost") -> None:
    """Fail closed unless package trust and a complete OS sandbox are available."""
    readiness = host.readiness()
    if readiness.containment_mode == "unavailable":
        raise WorkerExecutionError("worker_os_sandbox_unavailable")
    if readiness.containment_mode == "windows_job_object_partial":
        raise WorkerExecutionError("worker_full_sandbox_policy_unavailable")
    if not readiness.execution_ready:
        code = readiness.issues[0] if readiness.issues else "worker_execution_not_ready"
        # Issue strings may be provider-prefixed; expose only a stable reason code.
        code = code.split(":", 1)[-1]
        if not re.fullmatch(r"[a-z0-9_]{1,96}", code):
            code = "worker_execution_not_ready"
        raise WorkerExecutionError(code)


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(metadata.st_mode):
        return True
    return bool(getattr(metadata, "st_file_attributes", 0) & 0x0400)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True, slots=True)
class WorkerLaunchSpec:
    """Trusted, host-registered worker launch configuration.

    The executable and entrypoint are hash-pinned. Entrypoint paths are
    relative to package_root and cannot traverse or resolve through symlinks.
    Manifests do not supply executable paths, arguments or environment values.
    """

    provider_id: str
    package_root: Path
    runtime_executable: Path
    runtime_sha256: str
    entrypoint: str
    entrypoint_sha256: str
    allowed_operations: frozenset[str] = field(default_factory=lambda: ALLOWED_OPERATIONS)
    interpreter_flags: tuple[str, ...] = ("-I", "-u")
    timeout_seconds: float = 15.0
    environment: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not _PROVIDER_ID.fullmatch(self.provider_id):
            raise ValueError("Worker launch provider_id is invalid.")

        root = Path(self.package_root)
        executable = Path(self.runtime_executable)
        if not root.is_absolute() or not executable.is_absolute():
            raise ValueError("Worker package root and runtime executable must be absolute paths.")
        object.__setattr__(self, "package_root", root)
        object.__setattr__(self, "runtime_executable", executable)

        if not isinstance(self.entrypoint, str):
            raise ValueError("Worker entrypoint must be a safe relative package path.")
        relative_entrypoint = Path(self.entrypoint)
        windows_entrypoint = PureWindowsPath(self.entrypoint)
        if (
            not self.entrypoint
            or "\\" in self.entrypoint
            or ":" in self.entrypoint
            or relative_entrypoint.is_absolute()
            or windows_entrypoint.is_absolute()
            or windows_entrypoint.drive
            or ".." in relative_entrypoint.parts
            or ".." in windows_entrypoint.parts
            or relative_entrypoint == Path(".")
        ):
            raise ValueError("Worker entrypoint must be a safe relative package path.")

        for digest in (self.runtime_sha256, self.entrypoint_sha256):
            if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                raise ValueError("Worker artifact SHA-256 digest is invalid.")

        operations = frozenset(self.allowed_operations)
        if not operations or not operations.issubset(ALLOWED_OPERATIONS):
            raise ValueError("Worker launch operations exceed the read-only protocol allowlist.")
        object.__setattr__(self, "allowed_operations", operations)

        flags = tuple(self.interpreter_flags)
        if any(flag not in _ALLOWED_INTERPRETER_FLAGS for flag in flags):
            raise ValueError("Worker interpreter flags include an unsupported option.")
        object.__setattr__(self, "interpreter_flags", flags)

        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not 0.1 <= float(self.timeout_seconds) <= 120.0
        ):
            raise ValueError("Worker timeout must be between 0.1 and 120 seconds.")
        object.__setattr__(self, "timeout_seconds", float(self.timeout_seconds))

        safe_environment: dict[str, str] = {}
        for key, value in dict(self.environment).items():
            if key not in _ALLOWED_ENVIRONMENT_KEYS:
                raise ValueError("Worker environment contains a non-allowlisted variable.")
            if not isinstance(value, str) or len(value) > 2048 or "\n" in value or "\r" in value:
                raise ValueError("Worker environment contains an invalid value.")
            safe_environment[key] = value
        object.__setattr__(self, "environment", MappingProxyType(safe_environment))


@dataclass(frozen=True, slots=True)
class WorkerHostReadiness:
    status: str
    registered_workers: int
    verified_workers: int
    trust_store_configured: bool
    containment_mode: str
    full_security_boundary: bool
    execution_ready: bool
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkerHostHealth:
    status: str
    ready: bool
    closed: bool
    registered_workers: int
    active_processes: int
    queued_requests: int
    concurrency_limit: int
    requests_succeeded: int
    requests_failed: int
    last_started_at: str | None
    last_completed_at: str | None
    last_error_code: str | None
    queue_limit: int


class WorkerProcessHost:
    """Run registered workers one request per process over private stdio pipes."""

    def __init__(
        self,
        definitions: Mapping[str, WorkerLaunchSpec],
        *,
        max_concurrency: int = 4,
        max_queued_requests: int | None = None,
        package_trust_store=None,
    ) -> None:
        if isinstance(max_concurrency, bool) or not 1 <= max_concurrency <= 16:
            raise ValueError("Worker host concurrency must be between 1 and 16.")
        queue_limit = max_concurrency * 4 if max_queued_requests is None else max_queued_requests
        if isinstance(queue_limit, bool) or not 0 <= queue_limit <= 128:
            raise ValueError("Worker host queued-request limit must be between 0 and 128.")
        normalized: dict[str, WorkerLaunchSpec] = {}
        for provider_id, definition in definitions.items():
            if not isinstance(definition, WorkerLaunchSpec) or provider_id != definition.provider_id:
                raise ValueError("Worker definitions must be keyed by their validated provider_id.")
            if provider_id in normalized:
                raise ValueError("Duplicate provider worker registration.")
            normalized[provider_id] = definition

        self._definitions = MappingProxyType(normalized)
        self._package_trust_store = package_trust_store
        self._limit = max_concurrency
        self._queue_limit = queue_limit
        self._admission = asyncio.Condition()
        self._active = 0
        self._lifecycle_lock = asyncio.Lock()
        self._processes: set[asyncio.subprocess.Process] = set()
        self._jobs: dict[asyncio.subprocess.Process, object] = {}
        self._closed = False
        self._queued = 0
        self._succeeded = 0
        self._failed = 0
        self._last_started: str | None = None
        self._last_completed: str | None = None
        self._last_error: str | None = None

    def readiness(self) -> WorkerHostReadiness:
        """Preflight immutable worker definitions without launching provider code.

        Windows Job Objects provide descendant/resource containment only. Until
        a restricted token plus filesystem/network policy is enforced, this
        method never reports a worker as fully execution-ready.
        """
        if not self._definitions:
            return WorkerHostReadiness(
                status="not_configured",
                registered_workers=0,
                verified_workers=0,
                trust_store_configured=self._package_trust_store is not None,
                containment_mode="not_required",
                full_security_boundary=False,
                execution_ready=False,
                issues=(),
            )

        issues: list[str] = []
        verified = 0
        if self._package_trust_store is None:
            issues.append("package_trust_store_unavailable")
        else:
            for provider_id, definition in self._definitions.items():
                try:
                    self._verify_artifacts(definition)
                    verified += 1
                except WorkerExecutionError as exc:
                    issues.append(f"{provider_id}:{exc.code}")

        containment_mode = _worker_containment_mode()
        if containment_mode == "unavailable":
            issues.append("worker_os_sandbox_unavailable")
        # Current Windows implementation lacks restricted-token/AppContainer,
        # filesystem allowlisting and network denial; do not overstate safety.
        full_security_boundary = False
        issues.append("worker_full_sandbox_policy_unavailable")
        execution_ready = (
            verified == len(self._definitions)
            and full_security_boundary
            and not issues
        )
        return WorkerHostReadiness(
            status="ready" if execution_ready else "blocked",
            registered_workers=len(self._definitions),
            verified_workers=verified,
            trust_store_configured=self._package_trust_store is not None,
            containment_mode=containment_mode,
            full_security_boundary=full_security_boundary,
            execution_ready=execution_ready,
            issues=tuple(dict.fromkeys(issues)),
        )

    def health(self) -> WorkerHostHealth:
        status = "closed" if self._closed else ("degraded" if self._last_error else "ready")
        return WorkerHostHealth(
            status=status,
            ready=not self._closed,
            closed=self._closed,
            registered_workers=len(self._definitions),
            active_processes=len(self._processes),
            queued_requests=self._queued,
            concurrency_limit=self._limit,
            requests_succeeded=self._succeeded,
            requests_failed=self._failed,
            last_started_at=self._last_started,
            last_completed_at=self._last_completed,
            last_error_code=self._last_error,
            queue_limit=self._queue_limit,
        )

    async def execute(self, request: WorkerRequest) -> WorkerResponse:
        if not isinstance(request, WorkerRequest):
            self._record_failure("invalid_worker_request")
            raise WorkerExecutionError("invalid_worker_request")

        definition = self._definitions.get(request.provider_id)
        if definition is None:
            self._record_failure("worker_not_registered")
            raise WorkerExecutionError("worker_not_registered")
        if request.operation not in definition.allowed_operations:
            self._record_failure("operation_not_enabled")
            raise WorkerExecutionError("operation_not_enabled")

        try:
            _assert_worker_execution_allowed(self)
        except WorkerExecutionError as exc:
            self._record_failure(exc.code)
            raise

        async with self._admission:
            if self._closed:
                self._record_failure("worker_host_closed")
                raise WorkerExecutionError("worker_host_closed")
            if self._active >= self._limit and self._queued >= self._queue_limit:
                self._record_failure("worker_queue_full")
                raise WorkerExecutionError("worker_queue_full")

            self._queued += 1
            try:
                await self._admission.wait_for(
                    lambda: self._closed or self._active < self._limit
                )
            finally:
                self._queued -= 1

            if self._closed:
                self._record_failure("worker_host_closed")
                raise WorkerExecutionError("worker_host_closed")
            self._active += 1

        try:
            self._last_started = _timestamp()
            try:
                # One deadline bounds process creation, pipe backpressure,
                # response framing, stderr draining and process exit.
                async with asyncio.timeout(definition.timeout_seconds):
                    response = await self._execute_one(definition, request)
            except asyncio.TimeoutError as exc:
                raise WorkerExecutionError("worker_timeout") from exc

            if response.outcome == "succeeded":
                self._succeeded += 1
                self._last_error = None
            else:
                self._failed += 1
                self._last_error = f"worker_outcome_{response.outcome}"
            self._last_completed = _timestamp()
            return response
        except WorkerExecutionError as exc:
            self._failed += 1
            self._last_error = exc.code
            self._last_completed = _timestamp()
            raise
        except asyncio.CancelledError:
            self._failed += 1
            self._last_error = "worker_request_cancelled"
            self._last_completed = _timestamp()
            raise
        except Exception as exc:
            self._failed += 1
            self._last_error = "worker_runtime_error"
            self._last_completed = _timestamp()
            raise WorkerExecutionError("worker_runtime_error") from exc
        finally:
            async with self._admission:
                self._active -= 1
                self._admission.notify_all()

    def _record_failure(self, code: str) -> None:
        self._failed += 1
        self._last_error = code
        self._last_completed = _timestamp()

    async def _execute_one(
        self,
        definition: WorkerLaunchSpec,
        request: WorkerRequest,
    ) -> WorkerResponse:
        package_root, executable, entrypoint = self._verify_artifacts(definition)
        command = [
            str(executable),
            *definition.interpreter_flags,
            str(entrypoint),
        ]
        environment = self._build_environment(definition)

        # This private factory fails closed on platforms without an approved
        # OS containment backend. Tests replace it with process-only fixtures.
        job = _create_worker_containment()
        process = None
        creation_options: dict[str, object] = {}
        if os.name == "nt":
            creation_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            if job is not None:
                creation_options["creationflags"] |= 0x00000004
        else:
            # Not a sandbox; tests only can replace the fail-closed factory.
            creation_options["start_new_session"] = True

        try:
            async with self._lifecycle_lock:
                if self._closed:
                    raise WorkerExecutionError("worker_host_closed")
                spawn_task = asyncio.create_task(asyncio.create_subprocess_exec(
                    *command,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(package_root),
                    env=environment,
                    limit=MAX_FRAME_BYTES,
                    **creation_options,
                ))
                try:
                    process = await asyncio.shield(spawn_task)
                except asyncio.CancelledError:
                    process = await spawn_task
                    self._processes.add(process)
                    if job is not None:
                        job.close()
                    await self._terminate(process)
                    raise
                self._processes.add(process)
                if job is not None:
                    try:
                        # Assign while the primary thread is still suspended:
                        # worker code cannot execute outside the Job Object.
                        job.assign_suspended_process(process.pid)
                        self._jobs[process] = job
                    except Exception as exc:
                        job.close()
                        if process.returncode is None:
                            process.kill()
                        await process.wait()
                        self._processes.discard(process)
                        raise WorkerExecutionError("worker_job_assignment_failed") from exc
        except WorkerExecutionError:
            if job is not None and process is None:
                job.close()
            raise
        except asyncio.CancelledError:
            if job is not None:
                job.close()
            if process is not None:
                await self._terminate(process)
                self._processes.discard(process)
            raise
        except Exception as exc:
            if job is not None and process is None:
                job.close()
            if isinstance(exc, WorkerExecutionError):
                raise
            raise WorkerExecutionError("worker_spawn_failed") from exc
        stdout_task = asyncio.create_task(self._read_response(process))
        stderr_task = asyncio.create_task(self._drain_stderr(process))
        wait_task = asyncio.create_task(process.wait())

        try:
            assert process.stdin is not None
            process.stdin.write(encode_frame(request))
            await process.stdin.drain()
            process.stdin.close()
            await process.stdin.wait_closed()

            payload, _stderr_bytes, exit_code = await asyncio.gather(
                stdout_task, stderr_task, wait_task
            )

            if exit_code != 0:
                raise WorkerExecutionError("worker_exit_nonzero")
            if payload["verified"] is True:
                raise WorkerExecutionError("worker_verification_assertion_rejected")
            response = WorkerResponse(
                request_id=payload["request_id"],
                provider_id=payload["provider_id"],
                operation=payload["operation"],
                outcome=payload["outcome"],
                completed_at=payload["completed_at"],
                verified=payload["verified"],
                evidence_refs=tuple(payload["evidence_refs"]),
                error_code=payload["error_code"],
                result=payload["result"],
            )
            if (
                response.request_id != request.request_id
                or response.provider_id != request.provider_id
                or response.operation != request.operation
            ):
                raise WorkerExecutionError("worker_response_correlation_mismatch")
            return response
        except WorkerExecutionError:
            await self._terminate(process)
            raise
        except (WorkerProtocolError, asyncio.LimitOverrunError, ValueError) as exc:
            await self._terminate(process)
            raise WorkerExecutionError("worker_protocol_violation") from exc
        except (BrokenPipeError, ConnectionError, OSError) as exc:
            await self._terminate(process)
            raise WorkerExecutionError("worker_pipe_failure") from exc
        except asyncio.CancelledError:
            await self._terminate(process)
            raise
        finally:
            for task in (stdout_task, stderr_task, wait_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(stdout_task, stderr_task, wait_task, return_exceptions=True)
            self._processes.discard(process)
            job = self._jobs.pop(process, None)
            if job is not None:
                job.close()

    def _verify_artifacts(self, definition: WorkerLaunchSpec) -> tuple[Path, Path, Path]:
        try:
            package_root = definition.package_root.resolve(strict=True)
            if not package_root.is_dir() or _is_reparse_or_symlink(definition.package_root):
                raise WorkerExecutionError("worker_package_root_invalid")
            _verify_package_for_launch(
                package_root, definition.provider_id, self._package_trust_store
            )

            if _is_reparse_or_symlink(definition.runtime_executable):
                raise WorkerExecutionError("worker_runtime_symlink_rejected")
            executable = definition.runtime_executable.resolve(strict=True)
            if (
                not executable.is_file()
                or (os.name != "nt" and not os.access(executable, os.X_OK))
                or _sha256_file(executable) != definition.runtime_sha256
            ):
                raise WorkerExecutionError("worker_runtime_integrity_mismatch")

            candidate = package_root / definition.entrypoint
            cursor = package_root
            for part in Path(definition.entrypoint).parts:
                cursor = cursor / part
                if _is_reparse_or_symlink(cursor):
                    raise WorkerExecutionError("worker_entrypoint_symlink_rejected")
            entrypoint = candidate.resolve(strict=True)
            if (
                not entrypoint.is_file()
                or not entrypoint.is_relative_to(package_root)
                or _sha256_file(entrypoint) != definition.entrypoint_sha256
            ):
                raise WorkerExecutionError("worker_entrypoint_integrity_mismatch")
            return package_root, executable, entrypoint
        except WorkerExecutionError:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise WorkerExecutionError("worker_artifact_unavailable") from exc

    @staticmethod
    def _build_environment(definition: WorkerLaunchSpec) -> dict[str, str]:
        environment: dict[str, str] = {}
        for key in _ALLOWED_ENVIRONMENT_KEYS:
            value = os.environ.get(key)
            if value is not None:
                environment[key] = value
        environment.update(definition.environment)
        environment["PYTHONNOUSERSITE"] = "1"
        environment["PYTHONUTF8"] = "1"
        return environment

    async def _read_response(self, process: asyncio.subprocess.Process) -> dict[str, object]:
        assert process.stdout is not None
        frame = await process.stdout.readline()
        if not frame:
            raise WorkerExecutionError("worker_no_response")
        if len(frame) > MAX_FRAME_BYTES or not frame.endswith(b"\n"):
            raise WorkerExecutionError("worker_response_frame_invalid")
        extra = await process.stdout.read(1)
        if extra:
            raise WorkerExecutionError("worker_multiple_responses")
        try:
            return decode_frame(frame)
        except WorkerProtocolError as exc:
            raise WorkerExecutionError("worker_protocol_violation") from exc

    @staticmethod
    async def _drain_stderr(process: asyncio.subprocess.Process) -> int:
        """Drain stderr to avoid pipe deadlock; never retain or log its contents."""
        assert process.stderr is not None
        total = 0
        while True:
            chunk = await process.stderr.read(_STDERR_DRAIN_CHUNK)
            if not chunk:
                return total
            total += len(chunk)
            if total > _MAX_STDERR_BYTES:
                raise WorkerExecutionError("worker_stderr_limit_exceeded")

    async def _terminate(self, process: asyncio.subprocess.Process) -> None:
        # On Windows closing the assigned Job Object handle kills every member,
        # including descendants. Other platforms are test-only process groups
        # until the signed sandbox helper is shipped and verified.
        job = self._jobs.pop(process, None)
        if job is not None:
            try:
                job.close()
            except Exception:
                pass
        else:
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGKILL)
                elif process.returncode is None:
                    process.kill()
            except (ProcessLookupError, PermissionError, OSError):
                if process.returncode is None:
                    try:
                        process.kill()
                    except (ProcessLookupError, PermissionError, OSError):
                        pass
        try:
            await asyncio.wait_for(process.wait(), timeout=2.0)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    async def close(self) -> None:
        """Stop accepting work, wake queued requests and terminate active workers."""
        async with self._admission:
            self._closed = True
            self._admission.notify_all()
        async with self._lifecycle_lock:
            processes = tuple(self._processes)
        await asyncio.gather(*(self._terminate(process) for process in processes))
