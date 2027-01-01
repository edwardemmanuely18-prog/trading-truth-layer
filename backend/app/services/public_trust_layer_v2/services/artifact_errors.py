"""Lightweight PTL artifact service exceptions.

Kept separate from artifact_service so route registration and authorization
checks can use stable exception types without importing the PDF/reporting
renderers used by artifact generation.
"""


class PTLArtifactNotFound(LookupError):
    pass


class PTLArtifactConflict(RuntimeError):
    pass


class PTLArtifactValidationError(ValueError):
    pass


class PTLArtifactSourceUnavailable(RuntimeError):
    pass
