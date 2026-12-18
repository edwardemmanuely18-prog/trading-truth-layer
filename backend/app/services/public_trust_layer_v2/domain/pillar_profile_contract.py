from __future__ import annotations

"""Canonical catalogue adapter for Subject-Pillar Profile V2.

The catalogue is derived from Claim Operations' authoritative pillar definitions.
Trust Intelligence's lower-pillar list is used as a parity guard; it is not
copied into a second taxonomy.
"""

from app.schemas.subject_pillar_profile_v2 import PillarDescriptor
from app.services.claim_operations_v2.models import PILLAR_DEFINITIONS
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS


def build_canonical_subject_pillar_catalogue() -> tuple[PillarDescriptor, ...]:
    """Build the exact 12-pillar catalogue from Claim Operations.

    Pillars 1–11 are evidence/domain pillars. Pillar 12 is the existing
    Trust Intelligence synthesis across the lower eleven pillars.
    """
    definitions = sorted(
        PILLAR_DEFINITIONS.values(),
        key=lambda definition: int(definition.number),
    )
    numbers = [int(definition.number) for definition in definitions]
    if numbers != list(range(1, 13)):
        raise RuntimeError("Claim Operations must expose exactly canonical pillars 1 through 12.")

    lower_pillar_codes = tuple(
        definition.claim_type.value
        for definition in definitions
        if int(definition.number) <= 11
    )
    if lower_pillar_codes != tuple(TRUST_INTELLIGENCE_PILLARS):
        raise RuntimeError(
            "Trust Intelligence lower-pillar taxonomy is not aligned with Claim Operations pillars 1 through 11."
        )

    result: list[PillarDescriptor] = []
    for definition in definitions:
        number = int(definition.number)
        is_synthesis = number == 12
        result.append(PillarDescriptor(
            pillar_number=number,
            pillar_code=definition.claim_type.value,
            title=str(definition.title),
            trust_layer=definition.layer.value,
            purpose=str(definition.purpose),
            institutional_question=str(definition.institutional_question),
            canonical_examples=tuple(str(value) for value in definition.canonical_examples),
            default_evidence_types=tuple(str(value) for value in definition.default_evidence_types),
            default_source_engines=tuple(str(value) for value in definition.default_source_engines),
            role="CROSS_PILLAR_SYNTHESIS" if is_synthesis else "DOMAIN_PILLAR",
            synthesis_of_pillars=tuple(range(1, 12)) if is_synthesis else (),
        ))

    return tuple(result)


def get_subject_pillar_descriptor(pillar_number: int) -> PillarDescriptor:
    if isinstance(pillar_number, bool) or not isinstance(pillar_number, int):
        raise ValueError("pillar_number must be an integer from 1 through 12.")
    if pillar_number < 1 or pillar_number > 12:
        raise ValueError("pillar_number must be an integer from 1 through 12.")
    return build_canonical_subject_pillar_catalogue()[pillar_number - 1]


__all__ = [
    "build_canonical_subject_pillar_catalogue",
    "get_subject_pillar_descriptor",
]
