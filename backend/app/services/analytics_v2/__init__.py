"""TTL V2 — Domain Analytics System (DAS).

DAS computes deterministic, claim-scoped domain analytics from canonical
Evidence Registry projections. It does not acquire evidence, verify claims,
or calculate TVS scores.
"""

from .analytics_context import AnalyticsContext, AnalyticsScope
from .analytics_engine import DomainAnalyticsEngine
from .analytics_service import DASService
from .models import (
    AnalyticsOutput,
    AnalyticsOutputState,
    DomainAnalyticsResult,
    DomainAnalyticsMetadata,
)

__all__ = [
    "AnalyticsContext",
    "AnalyticsScope",
    "DomainAnalyticsEngine",
    "DASService",
    "AnalyticsOutput",
    "AnalyticsOutputState",
    "DomainAnalyticsResult",
    "DomainAnalyticsMetadata",
]
