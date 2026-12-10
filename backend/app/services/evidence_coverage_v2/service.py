from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app.core.db import SessionLocal
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.provider_source_context.service import provider_source_context_service

from .models import CoverageRow, CoverageSnapshot


_EVIDENCE_TYPES_BY_DOMAIN: dict[str, set[str]] = {
    "TRADING": {"ORDER", "DEAL", "EXECUTION", "TRADE", "POSITION", "HISTORY"},
    "FINANCIAL": {"ACCOUNT", "BALANCE", "DEPOSIT", "WITHDRAWAL", "CASH_FUNDING_TRANSACTION", "FEE_COMMISSION", "DIVIDEND_INCOME", "CORPORATE_ACTION", "ADJUSTMENT", "COLLATERAL", "MARGIN"},
    "RISK": {"MARGIN", "BUYING_POWER", "COLLATERAL", "POSITION", "ACCOUNT", "EQUITY"},
    "REPORTING": {"PROVIDER_SOURCE_RECORD", "TRADE", "ORDER", "EXECUTION", "POSITION", "ACCOUNT", "BALANCE", "CUSTOM"},
    "INFRASTRUCTURE": {"GATEWAY", "SESSION", "AUTHENTICATION", "ENDPOINT", "CONNECTION", "ACTIVITY"},
}


class EvidenceCoverageService:
    """Read-only operational view over PSC, capabilities and registered evidence."""

    def __init__(self, psc_service=None, session_factory=SessionLocal) -> None:
        self.psc_service = psc_service or provider_source_context_service
        self.session_factory = session_factory

    @staticmethod
    def _extract_psc_id(record: EvidenceRegistryModel) -> str | None:
        for payload in (record.metadata_payload, record.canonical_payload, record.provenance_payload):
            if not isinstance(payload, dict):
                continue
            value = payload.get("provider_source_context_id")
            if value:
                return str(value)
            custom = payload.get("custom_fields")
            if isinstance(custom, dict) and custom.get("provider_source_context_id"):
                return str(custom["provider_source_context_id"])
        return None

    def _registered_for_psc(self, workspace_id: int, psc_id: str) -> list[EvidenceRegistryModel]:
        db = self.session_factory()
        try:
            rows = db.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
            ).all()
            return [row for row in rows if self._extract_psc_id(row) == psc_id]
        finally:
            db.close()

    @staticmethod
    def _availability(capability_state: str, count: int) -> str:
        if capability_state == "NOT_SUPPORTED":
            return "NOT_SUPPORTED"
        if capability_state == "NOT_PROVIDED":
            return "NOT_PROVIDED"
        if capability_state == "NOT_HISTORICALLY_AVAILABLE":
            return "NOT_HISTORICALLY_AVAILABLE"
        if count > 0:
            return "AVAILABLE"
        if capability_state == "REDACTED_RESTRICTED":
            return "REDACTED_RESTRICTED"
        return "NOT_OBSERVED"

    def snapshot(self, *, workspace_id: int, psc_id: str | None = None) -> CoverageSnapshot:
        contexts = (
            [self.psc_service.get(workspace_id=workspace_id, psc_id=psc_id)]
            if psc_id
            else self.psc_service.list(workspace_id=workspace_id)
        )
        rows: list[CoverageRow] = []
        source_views: list[dict[str, Any]] = []
        capability_state_counter: Counter[str] = Counter()
        availability_counter: Counter[str] = Counter()

        for context in contexts:
            capabilities = self.psc_service.capabilities(
                workspace_id=workspace_id, psc_id=context.psc_id
            )
            registered = self._registered_for_psc(workspace_id, context.psc_id)
            by_type = Counter(str(row.evidence_type).upper() for row in registered)

            source_views.append({
                "psc_id": context.psc_id,
                "provider": context.source_identity.provider_name,
                "system_name": context.source_identity.system_name,
                "environment": context.source_identity.environment,
                "source_role": context.source_role.value,
                "state": context.state.value,
                "health": context.health.as_dict(),
                "registered_evidence_count": len(registered),
            })

            for capability in capabilities:
                expected = set(capability.record_types)
                domain_types = _EVIDENCE_TYPES_BY_DOMAIN.get(
                    capability.evidence_domain.upper(),
                    set(),
                )
                allowed = expected or domain_types
                registered_types = tuple(sorted(
                    evidence_type for evidence_type in by_type
                    if not allowed or evidence_type in allowed
                ))
                count = sum(
                    value for evidence_type, value in by_type.items()
                    if not allowed or evidence_type in allowed
                )
                state = capability.state.value
                availability = self._availability(state, count)
                capability_state_counter[state] += 1
                availability_counter[availability] += 1
                missing = None
                if state == "AVAILABLE" and count == 0:
                    missing = "Capability is declared available, but no qualifying registered evidence is observed for this PSC."
                elif not count:
                    missing = f"No registered evidence observed for capability state {state}."

                rows.append(
                    CoverageRow(
                        workspace_id=workspace_id,
                        psc_id=context.psc_id,
                        provider=context.source_identity.provider_name,
                        system_name=context.source_identity.system_name,
                        environment=context.source_identity.environment,
                        source_role=context.source_role.value,
                        capability_key=capability.capability_key,
                        evidence_domain=capability.evidence_domain,
                        capability_state=state,
                        acquisition_availability=availability,
                        registered_evidence_count=count,
                        registered_evidence_types=registered_types,
                        expected_record_types=tuple(capability.record_types),
                        expected_fields=tuple(capability.fields),
                        claim_sufficiency="NOT_REQUESTED",
                        missing_detail=missing,
                        acquisition_engine=tuple(x.value for x in capability.acquisition_engines),
                        historical_coverage=dict(capability.historical_coverage),
                    )
                )

        totals = {
            "source_count": len(contexts),
            "capability_count": len(rows),
            "capability_states": dict(capability_state_counter),
            "availability_states": dict(availability_counter),
            "registered_evidence_total": sum(row.registered_evidence_count for row in rows),
            "claim_sufficiency_note": "Claim sufficiency remains NOT_REQUESTED until a governed UCS Evidence Requirement Profile is supplied.",
        }
        return CoverageSnapshot(
            workspace_id=workspace_id,
            generated_at=datetime.now(timezone.utc).isoformat(),
            sources=source_views,
            rows=rows,
            totals=totals,
        )


evidence_coverage_service = EvidenceCoverageService()

__all__ = ["EvidenceCoverageService", "evidence_coverage_service"]
