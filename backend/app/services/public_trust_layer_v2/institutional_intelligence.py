from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.claim_operations_v2.models import PILLAR_DEFINITIONS, ClaimType


INSTITUTIONAL_CONNECTION_BOUNDARY = "INSTITUTIONAL_SOURCE_CONNECTION"
INCLUDE_MODE = "INCLUDE"


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def evidence_matches_institution(
    metadata: Mapping[str, Any] | None,
    *,
    institutional_profile_id: str,
    connection_ids: set[str],
    source_node_ids: set[str],
    psc_ids: set[str],
) -> tuple[bool, str | None]:
    """Accept evidence only when at least one exact IEC marker matches.

    Every non-empty identity marker on the record must also agree with the
    current profile topology. This rejects contradictory or cross-institution
    lineage rather than accepting a single matching marker opportunistically.
    """
    if not isinstance(metadata, Mapping):
        return False, None

    profile_marker = str(metadata.get("institutional_profile_id") or "").strip()
    connection_marker = str(metadata.get("institutional_source_connection_id") or "").strip()
    node_marker = str(metadata.get("source_node_id") or "").strip()
    psc_marker = str(metadata.get("psc_id") or metadata.get("provider_source_context_id") or "").strip()

    markers_present = any((profile_marker, connection_marker, node_marker, psc_marker))
    if not markers_present:
        return False, None

    if profile_marker and profile_marker != institutional_profile_id:
        return False, None
    if connection_marker and connection_marker not in connection_ids:
        return False, None
    if node_marker and node_marker not in source_node_ids:
        return False, None
    if psc_marker and psc_marker not in psc_ids:
        return False, None

    # Return a stable safe lineage key to let the endpoint render a source label.
    if connection_marker:
        return True, f"connection:{connection_marker}"
    if node_marker:
        return True, f"node:{node_marker}"
    if psc_marker:
        return True, f"psc:{psc_marker}"
    return True, f"profile:{institutional_profile_id}"


def claim_matches_institutional_connections(
    claim: Any,
    *,
    connection_ids: set[str],
) -> tuple[bool, int]:
    """Use only an explicit included institutional-source-connection scope."""
    specification = getattr(claim, "specification", None)
    scope = getattr(specification, "scope", None)
    boundaries = getattr(scope, "boundaries", ()) or ()
    matched: set[str] = set()

    for boundary in boundaries:
        if _enum_value(getattr(boundary, "boundary_type", None)) != INSTITUTIONAL_CONNECTION_BOUNDARY:
            continue
        if _enum_value(getattr(boundary, "mode", None)) != INCLUDE_MODE:
            continue
        values = getattr(boundary, "values", ()) or ()
        matched.update(str(value).strip() for value in values if str(value).strip() in connection_ids)

    return bool(matched), len(matched)


def canonical_institutional_pillars(
    claims_by_pillar: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Return the canonical 12-claim-pillar catalogue with mapped claim counts.

    Pillar 12 is explicitly represented as the cross-pillar synthesis and is
    never re-labelled as another raw-evidence acquisition pillar.
    """
    grouped = claims_by_pillar or {}
    definitions = sorted(
        PILLAR_DEFINITIONS.values(),
        key=lambda definition: int(definition.number),
    )
    if len(definitions) != 12 or [int(item.number) for item in definitions] != list(range(1, 13)):
        raise RuntimeError("Canonical Claim Operations pillar catalogue must contain exactly pillars 1-12.")

    result: list[dict[str, Any]] = []
    for definition in definitions:
        number = int(definition.number)
        rows = list(grouped.get(number, ()))
        result.append({
            "pillar_number": number,
            "claim_type": definition.claim_type.value,
            "title": definition.title,
            "role": "CROSS_PILLAR_SYNTHESIS" if number == 12 else "DOMAIN_PILLAR",
            "synthesis_of_pillars": list(range(1, 12)) if number == 12 else [],
            "mapped_claim_count": len(rows),
            "claims": rows,
        })
    return result


def safe_claim_projection(claim: Any, *, matched_connection_count: int) -> dict[str, Any]:
    """Project claim identity/lifecycle only; never expose canonical scope/payload."""
    specification = claim.specification
    identity = specification.identity
    lifecycle = claim.lifecycle
    lineage = getattr(claim, "lineage", None)
    claim_type = specification.claim_type
    return {
        "claim_id": int(identity.claim_id) if identity.claim_id is not None else None,
        "claim_number": identity.claim_number,
        "name": str(specification.name),
        "claim_type": claim_type.value,
        "pillar_number": int(specification.pillar_number),
        "version_number": int(identity.version_number),
        "lifecycle": _enum_value(getattr(lifecycle, "lifecycle", None)),
        "visibility": _enum_value(getattr(lifecycle, "visibility", None)),
        "claim_hash": getattr(lineage, "claim_hash", None),
        "verified_at": getattr(claim, "verified_at", None),
        "published_at": getattr(claim, "published_at", None),
        "mapped_connection_count": int(matched_connection_count),
    }


def canonical_pillar_catalogue_is_valid() -> bool:
    values = sorted(int(item.number) for item in PILLAR_DEFINITIONS.values())
    return values == list(range(1, 13)) and ClaimType.TRUST_INTELLIGENCE in PILLAR_DEFINITIONS
