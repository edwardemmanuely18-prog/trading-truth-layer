"""Shared V2 artifact integrity foundation.

This package owns platform-wide artifact identity, manifest contracts and the
append-only persistence boundary. Producer integrations are intentionally
implemented in a later delivery batch.
"""

from .contracts import (
    ArtifactIdentity,
    ArtifactManifest,
    ComponentFingerprint,
    SignedArtifactManifest,
    SourceLineageReference,
    StorageReference,
)

__all__ = [
    "ArtifactIdentity",
    "ArtifactManifest",
    "ComponentFingerprint",
    "SignedArtifactManifest",
    "SourceLineageReference",
    "StorageReference",
]

__version__ = "1.0.0"
