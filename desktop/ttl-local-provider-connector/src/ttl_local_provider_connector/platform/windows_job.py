"""Windows worker process containment using kill-on-close Job Objects.

The worker is created suspended, assigned to its Job Object, and only then
resumed. The Job Object prevents process-tree escape, caps the active process
count and memory, and kills the entire job when the host closes its handle.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes


class WindowsJobError(RuntimeError):
    """A Windows Job Object could not be created or safely assigned."""


JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
THREAD_SUSPEND_RESUME = 0x0002
TH32CS_SNAPTHREAD = 0x00000004
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
CREATE_SUSPENDED = 0x00000004


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _ThreadEntry32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


def _kernel32():
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    library.CreateJobObjectW.restype = wintypes.HANDLE
    library.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    ]
    library.SetInformationJobObject.restype = wintypes.BOOL
    library.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    library.OpenProcess.restype = wintypes.HANDLE
    library.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    library.AssignProcessToJobObject.restype = wintypes.BOOL
    library.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    library.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    library.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    library.Thread32First.restype = wintypes.BOOL
    library.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    library.Thread32Next.restype = wintypes.BOOL
    library.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    library.OpenThread.restype = wintypes.HANDLE
    library.ResumeThread.argtypes = [wintypes.HANDLE]
    library.ResumeThread.restype = wintypes.DWORD
    library.CloseHandle.argtypes = [wintypes.HANDLE]
    library.CloseHandle.restype = wintypes.BOOL
    return library


class WindowsJobObject:
    """A per-worker Job Object; closing the last handle kills every member."""

    def __init__(
        self,
        *,
        memory_limit_mb: int = 2048,
        cpu_time_limit_seconds: int = 120,
    ) -> None:
        if not 128 <= memory_limit_mb <= 8192:
            raise ValueError("Worker memory limit must be between 128 and 8192 MiB.")
        if not 1 <= cpu_time_limit_seconds <= 3600:
            raise ValueError("Worker CPU limit must be between 1 and 3600 seconds.")

        self._kernel = _kernel32()
        self._handle = self._kernel.CreateJobObjectW(None, None)
        if not self._handle:
            raise WindowsJobError(f"CreateJobObject failed ({ctypes.get_last_error()}).")

        info = _ExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_PROCESS_TIME
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_JOB_MEMORY
            | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        info.BasicLimitInformation.PerProcessUserTimeLimit = (
            cpu_time_limit_seconds * 10_000_000
        )
        # No descendants: the active-process limit is one, and neither
        # BREAKAWAY_OK nor SILENT_BREAKAWAY_OK is enabled.
        info.BasicLimitInformation.ActiveProcessLimit = 1
        memory_bytes = memory_limit_mb * 1024 * 1024
        info.ProcessMemoryLimit = memory_bytes
        info.JobMemoryLimit = memory_bytes

        if not self._kernel.SetInformationJobObject(
            self._handle,
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            error = ctypes.get_last_error()
            self.close()
            raise WindowsJobError(f"SetInformationJobObject failed ({error}).")

    def assign_suspended_process(self, process_id: int) -> None:
        """Assign before resuming the primary thread to eliminate a spawn race."""
        process_handle = self._kernel.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE,
            False,
            process_id,
        )
        if not process_handle:
            raise WindowsJobError(
                f"OpenProcess for worker assignment failed ({ctypes.get_last_error()})."
            )

        try:
            if not self._kernel.AssignProcessToJobObject(self._handle, process_handle):
                raise WindowsJobError(
                    f"AssignProcessToJobObject failed ({ctypes.get_last_error()})."
                )
        finally:
            self._kernel.CloseHandle(process_handle)

        self._resume_primary_thread(process_id)

    def _resume_primary_thread(self, process_id: int) -> None:
        snapshot = self._kernel.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
        if not snapshot or snapshot == INVALID_HANDLE_VALUE:
            raise WindowsJobError(
                f"CreateToolhelp32Snapshot failed ({ctypes.get_last_error()})."
            )

        thread_handle = None
        try:
            entry = _ThreadEntry32()
            entry.dwSize = ctypes.sizeof(entry)
            found_thread_id = None
            has_entry = self._kernel.Thread32First(snapshot, ctypes.byref(entry))
            while has_entry:
                if entry.th32OwnerProcessID == process_id:
                    found_thread_id = int(entry.th32ThreadID)
                    break
                has_entry = self._kernel.Thread32Next(snapshot, ctypes.byref(entry))

            if found_thread_id is None:
                raise WindowsJobError("The suspended worker primary thread was not found.")

            thread_handle = self._kernel.OpenThread(
                THREAD_SUSPEND_RESUME,
                False,
                found_thread_id,
            )
            if not thread_handle:
                raise WindowsJobError(
                    f"OpenThread failed ({ctypes.get_last_error()})."
                )
            previous_suspend_count = self._kernel.ResumeThread(thread_handle)
            if previous_suspend_count == 0xFFFFFFFF:
                raise WindowsJobError(
                    f"ResumeThread failed ({ctypes.get_last_error()})."
                )
        finally:
            if thread_handle:
                self._kernel.CloseHandle(thread_handle)
            self._kernel.CloseHandle(snapshot)

    def close(self) -> None:
        handle = self._handle
        self._handle = None
        if handle:
            # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE terminates all job members.
            self._kernel.CloseHandle(handle)

    def __enter__(self) -> "WindowsJobObject":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
