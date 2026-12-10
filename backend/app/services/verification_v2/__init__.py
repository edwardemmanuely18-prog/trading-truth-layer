"""
Trading Truth Layer — Verification V2.

Canonical claim verification engine boundary.

Batch 1 establishes:
    - canonical V2 verification models
    - Registry/UCS -> VerificationContext boundary
    - evidence assessment domain
    - canonical verification entry point

Later batches add:
    - governance
    - transparency
    - stability
    - reviews
    - disputes
    - network
    - certificate persistence
    - complete V1-compatible scoring migration
"""

from .verification_models import (
    TVS_SCHEMA_VERSION,
    VerificationDataState,
    VerificationScope,
    EvidenceProfile,
    EvidenceAssessment,
    ComponentResult,
    VerificationComponentSet,
    VerificationResult,
    VerificationCertificate,
)
from .verification_context import (
    VerificationContextError,
    build_verification_context,
    validate_verification_context,
)
from .verification_engine import (
    TradingVerificationEngine,
    compute_verification_certificate,
)
from .verification_service import TVSService

__all__ = [
    "TVS_SCHEMA_VERSION",
    "VerificationDataState",
    "VerificationScope",
    "EvidenceProfile",
    "EvidenceAssessment",
    "ComponentResult",
    "VerificationComponentSet",
    "VerificationResult",
    "VerificationCertificate",
    "VerificationContextError",
    "build_verification_context",
    "validate_verification_context",
    "TradingVerificationEngine",
    "compute_verification_certificate",
    "TVSService",
]
