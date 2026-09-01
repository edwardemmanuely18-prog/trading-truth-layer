from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from .analytics_context import AnalyticsContext
from .domain_registry import DASDomainRegistry
from .domains import (
    capital_analytics,
    compliance_analytics,
    financial_analytics,
    governance_analytics,
    identity_analytics,
    infrastructure_analytics,
    integrity_analytics,
    reputation_analytics,
    risk_analytics,
    transparency_analytics,
)
from .models import (
    AnalyticsLimitation,
    AnalyticsOutput,
    AnalyticsOutputState,
    AnalyticsWarning,
    DomainAnalyticsMetadata,
    DomainAnalyticsResult,
)


class DomainAnalyticsEngine:
    """Canonical DAS calculation engine."""

    VERSION = "1.0"

    DEFAULT_DOMAINS = (
        "IDENTITY",
        "INFRASTRUCTURE",
        "FINANCIAL",
        "CAPITAL",
        "RISK",
        "GOVERNANCE",
        "TRANSPARENCY",
        "INTEGRITY",
        "COMPLIANCE",
        "REPUTATION",
    )

    CLAIM_DOMAIN_MAP = {
        "IDENTITY": ("IDENTITY", "INFRASTRUCTURE"),
        "INFRASTRUCTURE": ("INFRASTRUCTURE", "IDENTITY"),
        "FINANCIAL": ("FINANCIAL", "CAPITAL", "RISK"),
        "TRADING": ("CAPITAL", "RISK"),
        "RISK": ("RISK", "CAPITAL"),
        "GOVERNANCE": ("GOVERNANCE", "INTEGRITY"),
        "DUE_DILIGENCE": (
            "IDENTITY",
            "INFRASTRUCTURE",
            "FINANCIAL",
            "CAPITAL",
            "RISK",
            "GOVERNANCE",
            "TRANSPARENCY",
            "INTEGRITY",
            "COMPLIANCE",
            "REPUTATION",
        ),
        "TRANSPARENCY": ("TRANSPARENCY", "INTEGRITY", "GOVERNANCE"),
        "INTEGRITY": ("INTEGRITY", "TRANSPARENCY"),
        "COMPLIANCE": ("COMPLIANCE", "IDENTITY"),
        "REPUTATION": ("REPUTATION", "COMPLIANCE"),
        "TRUST_INTELLIGENCE": (
            "IDENTITY",
            "INFRASTRUCTURE",
            "FINANCIAL",
            "CAPITAL",
            "RISK",
            "GOVERNANCE",
            "TRANSPARENCY",
            "INTEGRITY",
            "COMPLIANCE",
            "REPUTATION",
        ),
    }

    def __init__(self, registry: DASDomainRegistry | None = None) -> None:
        self.registry = registry or DASDomainRegistry()
        self._register_defaults()

    def _register_defaults(self) -> None:
        defaults = {
            "IDENTITY": identity_analytics,
            "INFRASTRUCTURE": infrastructure_analytics,
            "FINANCIAL": financial_analytics,
            "RISK": risk_analytics,
            "CAPITAL": capital_analytics,
            "GOVERNANCE": governance_analytics,
            "TRANSPARENCY": transparency_analytics,
            "INTEGRITY": integrity_analytics,
            "COMPLIANCE": compliance_analytics,
            "REPUTATION": reputation_analytics,
        }
        for name, processor in defaults.items():
            if name not in self.registry.names():
                self.registry.register(name, processor)

    def compute(
        self,
        context: AnalyticsContext,
        *,
        domains: Sequence[str] | None = None,
    ) -> DomainAnalyticsResult:
        if domains is not None:
            selected = tuple(
                dict.fromkeys(
                    name.upper()
                    for name in domains
                )
            )
        else:
            claim_type = context.scope.metadata.get("claim_type")
            claim_type_value = getattr(claim_type, "value", claim_type)
            mapped_domains = self.CLAIM_DOMAIN_MAP.get(
                str(claim_type_value).upper()
            )
            selected = mapped_domains or self.DEFAULT_DOMAINS

        outputs: dict[str, AnalyticsOutput] = {}
        warnings: list[AnalyticsWarning] = []
        limitations: list[AnalyticsLimitation] = []

        for name in selected:
            try:
                result = self.registry.execute(name, context)
            except KeyError as exc:
                warnings.append(
                    AnalyticsWarning(
                        code="UNKNOWN_DOMAIN",
                        message=str(exc),
                    )
                )
                continue
            outputs.update(result)

        for key, output in outputs.items():
            if output.state == AnalyticsOutputState.UNAVAILABLE:
                limitations.append(
                    AnalyticsLimitation(
                        code=f"UNAVAILABLE_{key.upper()}",
                        message=output.limitations[0]
                        if output.limitations
                        else "Required inputs are unavailable.",
                        details={
                            "domain": output.domain,
                            "required_inputs": output.required_inputs,
                        },
                    )
                )

        metadata = DomainAnalyticsMetadata(
            calculation_version=self.VERSION,
            evidence_object_count=len(context.all_objects()),
            domains_executed=selected,
            metadata={
                "registry_snapshot_id": context.registry_snapshot_id,
                **dict(context.metadata),
            },
        )

        return DomainAnalyticsResult(
            scope=context.scope,
            outputs=outputs,
            warnings=tuple(warnings),
            limitations=tuple(limitations),
            metadata=metadata,
        )
