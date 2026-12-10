"""Shared, versioned vocabulary for Institutional Evidence Connectivity (IEC).

This module intentionally does not define a competing evidence-availability enum.
Availability values are carried as strings emitted by the existing PSC/evidence
contract layer; IEC must not mint alternative availability states.
"""
from __future__ import annotations

from dataclasses import fields as dataclass_fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any

CONTRACT_NAME = "TTL_UNIVERSAL_EVIDENCE_CONTRACT"
CONTRACT_VERSION = "1.0"
EXISTING_ACQUISITION_ENGINES = frozenset({
    "desktop_trading_engine",
    "gateway_engine",
    "financial_engine",
    "provider_reporting_engine",
})


class StrEnum(str, Enum):
    """String enum compatible with Python versions before enum.StrEnum."""

    def __str__(self) -> str:
        return self.value


class AcquisitionPurpose(StrEnum):
    CONNECTION_TEST = "CONNECTION_TEST"
    CAPABILITY_DISCOVERY = "CAPABILITY_DISCOVERY"
    CLAIM_EVIDENCE = "CLAIM_EVIDENCE"
    SOURCE_EVIDENCE_INGESTION = "SOURCE_EVIDENCE_INGESTION"
    REVALIDATION = "REVALIDATION"
    APPROVED_BACKFILL = "APPROVED_BACKFILL"
    SCHEDULED_REFRESH = "SCHEDULED_REFRESH"


class TransportOutcome(StrEnum):
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    REJECTED = "REJECTED"


class AcquisitionDispatchFamily(StrEnum):
    """Execution binding type; institutional adapters are not a fifth engine."""

    EXISTING_ENGINE = "EXISTING_ENGINE"
    INSTITUTIONAL_SOURCE_ADAPTER = "INSTITUTIONAL_SOURCE_ADAPTER"


class RegistrationOutcome(StrEnum):
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    REGISTERED = "REGISTERED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class MetricPolicy(StrEnum):
    RAW_EVIDENCE_REQUIRED = "RAW_EVIDENCE_REQUIRED"
    SOURCE_METRIC_ACCEPTABLE = "SOURCE_METRIC_ACCEPTABLE"
    RAW_AND_SOURCE_METRIC = "RAW_AND_SOURCE_METRIC"


class InformationClass(StrEnum):
    SOURCE_OBSERVED_RECORD = "SOURCE_OBSERVED_RECORD"
    SOURCE_PRODUCED_METRIC = "SOURCE_PRODUCED_METRIC"
    INSTITUTION_DECLARATION = "INSTITUTION_DECLARATION"
    THIRD_PARTY_ASSERTION = "THIRD_PARTY_ASSERTION"
    TTL_DERIVED_ANALYTIC = "TTL_DERIVED_ANALYTIC"


class MetricInputBasis(StrEnum):
    SOURCE_INTERNAL_CALCULATION = "SOURCE_INTERNAL_CALCULATION"
    SOURCE_RECORDS = "SOURCE_RECORDS"
    EXTERNAL_INPUTS = "EXTERNAL_INPUTS"
    MIXED_INPUTS = "MIXED_INPUTS"
    UNKNOWN = "UNKNOWN"


class CapabilityEvidenceBasis(StrEnum):
    DECLARED = "DECLARED"
    OBSERVED = "OBSERVED"
    TESTED = "TESTED"
    SOURCE_DOCUMENTED = "SOURCE_DOCUMENTED"
    UNKNOWN = "UNKNOWN"


class HistoryCoverageState(StrEnum):
    UNKNOWN = "UNKNOWN"
    BOUNDED = "BOUNDED"
    FULL_HISTORY = "FULL_HISTORY"
    CURRENT_ONLY = "CURRENT_ONLY"


class RouteSelectionMode(StrEnum):
    ALL_ELIGIBLE = "ALL_ELIGIBLE"
    PREFER_ORDER = "PREFER_ORDER"


class Pillar(StrEnum):
    IDENTITY = "IDENTITY"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    FINANCIAL = "FINANCIAL"
    TRADING = "TRADING"
    RISK = "RISK"
    GOVERNANCE = "GOVERNANCE"
    DUE_DILIGENCE = "DUE_DILIGENCE"
    TRANSPARENCY = "TRANSPARENCY"
    INTEGRITY = "INTEGRITY"
    COMPLIANCE = "COMPLIANCE"
    REPUTATION = "REPUTATION"
    TRUST_INTELLIGENCE = "TRUST_INTELLIGENCE"


class IECError(Exception):
    """Base class for expected IEC contract and policy failures."""


class ContractValidationError(IECError, ValueError):
    pass


class AuthorizationDenied(IECError, PermissionError):
    pass


class NoEligibleRoute(IECError):
    pass

# The canonical vocabulary is defined by the existing PSC/evidence-contract layer.
# This immutable set is validation-only; it is not a new enum or a separate owner.
CANONICAL_AVAILABILITY_STATES = frozenset({
    "AVAILABLE",
    "NOT_PROVIDED",
    "NOT_SUPPORTED",
    "NOT_REQUESTED",
    "NOT_HISTORICALLY_AVAILABLE",
    "NOT_OBSERVED",
    "EXTRACTION_FAILED",
    "REDACTED_RESTRICTED",
    "NOT_APPLICABLE",
})

_SECRET_KEY_NAMES = frozenset({
    "password", "token", "access_token", "refresh_token", "client_secret",
    "api_key", "private_key", "secret", "credential", "credentials",
    "secret_value", "credential_value",
    "authorization_header", "bearer_token",
})

_SAFE_REFERENCE_PREFIXES = (
    "provider-connection:",
    "secret://",
    "secretmanager://",
    "credential://",
    "credential-store://",
    "vault://",
    "aws-secretsmanager://",
    "aws-ssm://",
    "azure-keyvault://",
    "gcp-secret-manager://",
    "env://",
    "op://",
)
_RAW_CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?i)(?:password|passwd|pwd|token|api[_-]?key|client[_-]?secret)\s*[:=]"
)
_JWT_LIKE = re.compile(r"^[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{8,}$")


def validate_secret_reference(value: str | None, *, field_name: str) -> None:
    """Accept only namespaced server-side references, never raw credential strings."""
    if value is None:
        return
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field_name} must be a non-empty server-side reference")
    reference = value.strip()
    prefix = next((item for item in _SAFE_REFERENCE_PREFIXES if reference.lower().startswith(item)), None)
    if prefix is None:
        raise ContractValidationError(
            f"{field_name} must be a namespaced server-side reference, not credential material"
        )
    target = reference[len(prefix):]
    if (
        not target
        or any(char.isspace() for char in reference)
        or _RAW_CREDENTIAL_ASSIGNMENT.search(target)
        or _JWT_LIKE.fullmatch(target)
        or "-----BEGIN" in target.upper()
    ):
        raise ContractValidationError(
            f"{field_name} does not look like a safe opaque server-side reference"
        )


def assert_no_secret_material(value: Any, *, field_name: str = "metadata") -> None:
    """Reject obvious credential-bearing metadata; pass references, never secret values."""
    def visit(item: Any, path: str) -> None:
        if isinstance(item, dict):
            for key, nested in item.items():
                normalized = str(key).strip().lower().replace("-", "_")
                if (normalized in _SECRET_KEY_NAMES
                    or normalized.endswith("_password")
                    or normalized.endswith("_token")
                    or normalized.endswith("_secret")
                    or normalized.endswith("_api_key")):
                    raise ContractValidationError(
                        f"{field_name} must not contain credential material at {path}.{key}; use a secret reference"
                    )
                visit(nested, f"{path}.{key}")
        elif isinstance(item, (list, tuple)):
            for index, nested in enumerate(item):
                visit(nested, f"{path}[{index}]")
    visit(value, field_name)

def validate_availability_state(value: str, field_name: str = "availability_state") -> None:
    if not isinstance(value, str) or value not in CANONICAL_AVAILABILITY_STATES:
        raise ContractValidationError(
            f"{field_name} must use the existing PSC/evidence-contract availability vocabulary"
        )


def require_non_empty(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field_name} must be a non-empty string")


def require_utc_aware(value: datetime | None, field_name: str) -> None:
    if value is None:
        return
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractValidationError(f"{field_name} must be timezone-aware")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_primitive(value: Any) -> Any:
    """Serialize contract values without losing enum or temporal semantics."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        # Dataclass fields may carry internal-only payloads. Respect their
        # explicit serialization boundary instead of blindly applying asdict().
        return {
            item.name: to_primitive(getattr(value, item.name))
            for item in dataclass_fields(value)
            if item.metadata.get("serialize", True)
        }
    if isinstance(value, dict):
        return {str(key): to_primitive(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [to_primitive(item) for item in value]
    return value
