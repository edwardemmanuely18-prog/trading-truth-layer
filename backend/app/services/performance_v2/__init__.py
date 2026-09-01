"""
Trading Truth Layer — Performance V2.

Canonical performance analytics engine.

Ownership:
    Evidence Registry -> canonical evidence context
    TPS -> claim/workspace performance metrics
    UCS / Claim Operations -> canonical claims and downstream consumption
"""

from .models import (
    TPS_SCHEMA_VERSION,
    PerformanceCalculationMode,
    PerformanceDataState,
    PerformanceCoverageState,
    PerformancePeriodType,
    PerformanceScope,
    PerformanceEvidenceProfile,
    PerformanceMetadata,
    PerformanceWarning,
    PerformanceLimitation,
    PerformanceContext,
    ProfitabilityMetrics,
    WinLossMetrics,
    RiskMetrics,
    ExecutionMetrics,
    CapitalMetrics,
    ExposureMetrics,
    PerformanceAttribution,
    ClaimPerformanceMetrics,
    WorkspacePerformanceMetrics,
    PerformanceResult,
)
from .performance_context import (
    build_performance_context,
    validate_performance_context,
)
from .performance_engine import TradingPerformanceEngine
from .performance_service import TPSService

__all__ = [
    "TPS_SCHEMA_VERSION",
    "PerformanceCalculationMode",
    "PerformanceDataState",
    "PerformanceCoverageState",
    "PerformancePeriodType",
    "PerformanceScope",
    "PerformanceEvidenceProfile",
    "PerformanceMetadata",
    "PerformanceWarning",
    "PerformanceLimitation",
    "PerformanceContext",
    "ProfitabilityMetrics",
    "WinLossMetrics",
    "RiskMetrics",
    "ExecutionMetrics",
    "CapitalMetrics",
    "ExposureMetrics",
    "PerformanceAttribution",
    "ClaimPerformanceMetrics",
    "WorkspacePerformanceMetrics",
    "PerformanceResult",
    "build_performance_context",
    "validate_performance_context",
    "TradingPerformanceEngine",
    "TPSService",
]
