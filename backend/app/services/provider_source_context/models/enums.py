from __future__ import annotations

from enum import Enum


class PSCState(str, Enum):
    DRAFT = "DRAFT"
    DISCOVERING = "DISCOVERING"
    ESTABLISHING = "ESTABLISHING"
    ESTABLISHED = "ESTABLISHED"
    ACTIVE = "ACTIVE"
    REFRESHING = "REFRESHING"
    DEGRADED = "DEGRADED"
    SUSPENDED = "SUSPENDED"
    REVOKED = "REVOKED"
    ARCHIVED = "ARCHIVED"


class SourceRole(str, Enum):
    TRADING = "TRADING"
    RISK = "RISK"
    PORTFOLIO = "PORTFOLIO"
    FINANCIAL = "FINANCIAL"
    CUSTODY = "CUSTODY"
    REPORTING = "REPORTING"
    CONTROL = "CONTROL"
    TECHNOLOGY = "TECHNOLOGY"
    DILIGENCE = "DILIGENCE"


class AcquisitionEngine(str, Enum):
    DESKTOP = "desktop_trading_engine"
    GATEWAY = "gateway_engine"
    FINANCIAL = "financial_engine"
    REPORTING = "provider_reporting_engine"
    IMPORT_CENTER = "import_center"


class CapabilityState(str, Enum):
    AVAILABLE = "AVAILABLE"
    NOT_PROVIDED = "NOT_PROVIDED"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    NOT_REQUESTED = "NOT_REQUESTED"
    NOT_HISTORICALLY_AVAILABLE = "NOT_HISTORICALLY_AVAILABLE"
    NOT_OBSERVED = "NOT_OBSERVED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    REDACTED_RESTRICTED = "REDACTED_RESTRICTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ProvenanceStatus(str, Enum):
    ESTABLISHED = "ESTABLISHED"
    PARTIAL = "PARTIAL"
    DECLARED = "DECLARED"
    UNESTABLISHED = "UNESTABLISHED"


class SourceAuthorityBasis(str, Enum):
    DIRECT_PROVIDER = "DIRECT_PROVIDER"
    PROVIDER_CONTROLLED_REPORT = "PROVIDER_CONTROLLED_REPORT"
    PLATFORM_NATIVE = "PLATFORM_NATIVE"
    CONNECTED_INSTITUTIONAL_SYSTEM = "CONNECTED_INSTITUTIONAL_SYSTEM"
    SECURE_FILE_EXCHANGE = "SECURE_FILE_EXCHANGE"
    DATA_SHARE = "DATA_SHARE"
    DATABASE_READ_REPLICA = "DATABASE_READ_REPLICA"
    USER_DECLARED = "USER_DECLARED"
    UNKNOWN = "UNKNOWN"


class SourceLifecycleActorType(str, Enum):
    SYSTEM = "SYSTEM"
    USER = "USER"
    PROVIDER = "PROVIDER"
    CONNECTOR = "CONNECTOR"
    ADMIN = "ADMIN"


class BindingRole(str, Enum):
    PRIMARY = "PRIMARY"
    SECONDARY = "SECONDARY"
    HISTORICAL = "HISTORICAL"


class BindingState(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


__all__ = [
    "PSCState",
    "SourceRole",
    "AcquisitionEngine",
    "CapabilityState",
    "ProvenanceStatus",
    "SourceAuthorityBasis",
    "SourceLifecycleActorType",
    "BindingRole",
    "BindingState",
]
