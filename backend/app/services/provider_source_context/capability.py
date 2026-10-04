from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from .models.domain import ProviderCapability
from .models.enums import AcquisitionEngine, CapabilityState


class CapabilityValidationError(ValueError):
    pass


def validate_capability(capability: ProviderCapability) -> None:
    if not capability.capability_key.strip():
        raise CapabilityValidationError("capability_key is required")
    if not capability.evidence_domain.strip():
        raise CapabilityValidationError("evidence_domain is required")
    if capability.state == CapabilityState.AVAILABLE and not capability.acquisition_engines:
        raise CapabilityValidationError(
            "AVAILABLE capability must name at least one legitimate acquisition engine."
        )
    if capability.state == CapabilityState.NOT_SUPPORTED and capability.acquisition_engines:
        raise CapabilityValidationError(
            "NOT_SUPPORTED capability cannot simultaneously declare active acquisition engines."
        )


def normalize_engine_list(values: Iterable[AcquisitionEngine | str]) -> tuple[AcquisitionEngine, ...]:
    engines: list[AcquisitionEngine] = []
    seen: set[str] = set()
    for value in values:
        engine = value if isinstance(value, AcquisitionEngine) else AcquisitionEngine(str(value))
        if engine.value not in seen:
            engines.append(engine)
            seen.add(engine.value)
    return tuple(engines)


def mark_capability_observed(
    capability: ProviderCapability,
    *,
    state: CapabilityState,
    evidence_basis: str,
) -> ProviderCapability:
    validate_capability(
        ProviderCapability(
            capability_key=capability.capability_key,
            workspace_id=capability.workspace_id,
            psc_id=capability.psc_id,
            evidence_domain=capability.evidence_domain,
            record_types=capability.record_types,
            fields=capability.fields,
            acquisition_engines=capability.acquisition_engines,
            supported_operations=capability.supported_operations,
            historical_coverage=capability.historical_coverage,
            state=state,
            discovered_at=capability.discovered_at,
            effective_from=capability.effective_from,
            effective_to=capability.effective_to,
            evidence_basis=evidence_basis,
            notes=capability.notes,
        )
    )
    now = datetime.now(timezone.utc)
    return ProviderCapability(
        capability_key=capability.capability_key,
        workspace_id=capability.workspace_id,
        psc_id=capability.psc_id,
        evidence_domain=capability.evidence_domain,
        record_types=capability.record_types,
        fields=capability.fields,
        acquisition_engines=capability.acquisition_engines,
        supported_operations=capability.supported_operations,
        historical_coverage=capability.historical_coverage,
        state=state,
        discovered_at=now,
        effective_from=capability.effective_from or now,
        effective_to=capability.effective_to,
        evidence_basis=evidence_basis,
        notes=capability.notes,
    )


__all__ = ["CapabilityValidationError", "validate_capability", "normalize_engine_list", "mark_capability_observed"]
