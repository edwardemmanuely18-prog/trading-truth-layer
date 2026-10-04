from __future__ import annotations

from pathlib import Path
from threading import RLock

from .exceptions import ArtifactError
from .models import ReportArtifact


class ArtifactStore:
    """Immutable report-artifact storage contract."""

    def put(self, artifact: ReportArtifact) -> ReportArtifact:
        raise NotImplementedError

    def get(self, artifact_id: str) -> ReportArtifact:
        raise NotImplementedError


class InMemoryArtifactStore(ArtifactStore):
    def __init__(self) -> None:
        self._items: dict[str, ReportArtifact] = {}
        self._lock = RLock()

    def put(self, artifact: ReportArtifact) -> ReportArtifact:
        with self._lock:
            existing = self._items.get(artifact.artifact_id)
            if existing is not None:
                if existing.sha256 != artifact.sha256:
                    raise ArtifactError(
                        "Immutable artifact identity collision detected."
                    )
                return existing
            self._items[artifact.artifact_id] = artifact
            return artifact

    def get(self, artifact_id: str) -> ReportArtifact:
        try:
            return self._items[artifact_id]
        except KeyError as exc:
            raise ArtifactError(
                f"Artifact not found: {artifact_id}"
            ) from exc


class FileArtifactStore(ArtifactStore):
    """
    Filesystem artifact store for local/dev deployment.

    Production deployments should back this interface with the project's
    governed immutable/object storage layer.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, artifact: ReportArtifact) -> ReportArtifact:
        target = self.root / artifact.sha256
        if target.exists():
            return artifact
        target.write_bytes(artifact.content)
        return artifact

    def get_bytes(self, sha256: str) -> bytes:
        path = self.root / sha256
        if not path.is_file():
            raise ArtifactError(f"Artifact bytes not found: {sha256}")
        return path.read_bytes()
