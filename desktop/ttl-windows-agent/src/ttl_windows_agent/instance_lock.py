"""Cross-platform single-instance process lock."""

from __future__ import annotations

import os
from pathlib import Path
from typing import IO


class AgentInstanceLock:
    """Hold an OS-managed byte-range lock for the lifetime of the Agent."""

    def __init__(self, lock_file: Path) -> None:
        self.lock_file = Path(lock_file)
        self._stream: IO[bytes] | None = None
        self._locked = False

    def acquire(self) -> bool:
        if self._locked:
            return True

        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        stream = self.lock_file.open("a+b")
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)

        try:
            if os.name == "nt":
                import msvcrt

                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    stream.close()
                    return False
            else:
                import fcntl

                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    stream.close()
                    return False
        except Exception:
            stream.close()
            raise

        self._stream = stream
        self._locked = True
        return True

    def release(self) -> None:
        if not self._locked or self._stream is None:
            return

        try:
            self._stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self._stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)
        finally:
            self._stream.close()
            self._stream = None
            self._locked = False

    def __enter__(self) -> "AgentInstanceLock":
        if not self.acquire():
            raise RuntimeError("Another TTL Windows Agent instance is already running.")
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.release()
