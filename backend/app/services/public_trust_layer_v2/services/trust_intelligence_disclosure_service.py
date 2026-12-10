from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import ptl_features_required

"""Workspace-internal preview of canonical Trust Intelligence disclosure.

Trust Intelligence owns assessment meaning and canonical state. PTL only
projects a narrow, audience-reviewable subset. Because publication governance
has not yet established an approval record or external grant, every response
from this service is explicitly INTERNAL_PREVIEW_ONLY.
"""

import math
import re
from datetime import date, datetime
from typing import Any, Mapping, Sequence

from sqlalchemy.orm import Session

from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2 import ClaimOperationsService


class PTLTrustIntelligenceNotFound(RuntimeError):
    """Exact workspace LOCKED/PUBLIC claim version is not available."""


class PTLTrustIntelligenceSourceUnavailable(RuntimeError):
    """Canonical TI source could not provide an identity-safe projection."""


_MAX_HISTORY_ITEMS = 24
_MAX_LIMITATIONS = 20
_MAX_PILLARS = 12
_MAX_TEXT = 400

_SENSITIVE_REFERENCE_RE = re.compile(
    r"(?i)(?:workspace[_ -]?id|claim[_ -]?id|snapshot[_ -]?id|certificate[_ -]?id|"
    r"account[_ -]?id|provider[_ -]?id|record[_ -]?id|source[_ -]?reference|"
    r"canonical[_ -]?evidence[_ -]?id|registry[_ -]?id)\s*[:=]"
)
_UUID_RE = re.compile(
    r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)
_LONG_HEX_RE = re.compile(r"(?i)\b[0-9a-f]{32,}\b")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> Sequence[Any]:
    if isinstance(value, (list, tuple)):
        return value
    return ()


def _text(value: Any, *, limit: int = _MAX_TEXT) -> str | None:
    if value is None or isinstance(value, (Mapping, list, tuple, set)):
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    return normalized[:limit]


def _safe_limitation(value: Any) -> str | None:
    candidate = _text(value)
    if not candidate:
        return None
    # Limitations are narrative, but may carry internal object references.
    if _SENSITIVE_REFERENCE_RE.search(candidate):
        return None
    candidate = _UUID_RE.sub("[reference withheld]", candidate)
    candidate = _LONG_HEX_RE.sub("[reference withheld]", candidate)
    return candidate[:_MAX_TEXT]


def _safe_string_list(value: Any, *, limit: int = 12) -> list[str]:
    items = []
    seen: set[str] = set()
    for raw in _sequence(value):
        candidate = _text(raw, limit=160)
        if not candidate or _SENSITIVE_REFERENCE_RE.search(candidate):
            continue
        candidate = _UUID_RE.sub("[reference withheld]", candidate)
        candidate = _LONG_HEX_RE.sub("[reference withheld]", candidate)
        if candidate not in seen:
            seen.add(candidate)
            items.append(candidate)
        if len(items) >= limit:
            break
    return items


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return _text(value, limit=80)


def _safe_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, float) and math.isfinite(value) and value >= 0 and value.is_integer():
        return int(value)
    return None


def _status(value: Any, *, default: str = "NOT_ESTABLISHED") -> str:
    candidate = _text(value, limit=80)
    return candidate.upper().replace("-", "_").replace(" ", "_") if candidate else default


def _safe_pillar_states(value: Any) -> list[dict[str, Any]]:
    """Expose canonical categorical posture only; suppress IDs, bands and scores."""
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in _sequence(value):
        row = _mapping(raw)
        pillar = _status(row.get("pillar"), default="")
        if not pillar or pillar in seen:
            continue
        seen.add(pillar)
        result.append(
            {
                "pillar": pillar,
                "posture": _status(row.get("pillar_posture") or row.get("posture")),
                "snapshot_state": _status(row.get("snapshot_state")),
                "dependency_health": _status(row.get("dependency_health")),
                "analytics_state": _status(row.get("analytics_state")),
                "freshness_state": _status(row.get("freshness_state")),
                "dependency_state": _status(row.get("dependency_state")),
                "coverage_state": _status(row.get("coverage_state")),
                "authority_state": _status(row.get("authority_state")),
                "revalidation_state": _status(row.get("revalidation_state")),
                "limitations": [
                    item for item in (_safe_limitation(v) for v in _sequence(row.get("limitations"))) if item
                ][:6],
            }
        )
        if len(result) >= _MAX_PILLARS:
            break
    return result


def _safe_coverage(subdomains: Mapping[str, Any], canonical_state: Mapping[str, Any]) -> dict[str, Any]:
    ti04 = _mapping(subdomains.get("TI-04"))
    coverage = _mapping(ti04.get("coverage"))
    if not coverage:
        coverage = _mapping(_mapping(canonical_state.get("coverage")))
    executive = _mapping(ti04.get("executive"))
    executive_coverage = _mapping(executive.get("coverage"))
    state = (
        coverage.get("coverage_state")
        or executive_coverage.get("state")
        or coverage.get("state")
    )
    return {
        "assessment_state": _status(state),
        "evaluation_status": _status(coverage.get("evaluation_status")),
        "required_pillar_count": _safe_count(coverage.get("required")),
        "selected_pillar_count": _safe_count(coverage.get("selected")),
        "represented_pillar_count": _safe_count(coverage.get("represented")),
        "current_pillar_count": _safe_count(coverage.get("current")),
        "stale_pillar_count": _safe_count(
            _mapping(coverage.get("requirement_reconciliation")).get("stale")
        ),
        "missing_pillar_count": _safe_count(
            _mapping(coverage.get("requirement_reconciliation")).get("missing")
        ),
        "unavailable_pillar_count": _safe_count(
            _mapping(coverage.get("requirement_reconciliation")).get("unavailable")
        ),
        "unresolved_pillar_count": _safe_count(
            _mapping(coverage.get("requirement_reconciliation")).get("unresolved")
        ),
        "consistency": {
            "current": _status(coverage.get("current_count_consistency")),
            "selected": _status(coverage.get("selected_count_consistency")),
        },
        "interpretation": (
            "Canonical Trust Intelligence coverage describes required dependency projection representation and currency. "
            "It does not establish substantive evidence sufficiency, verification quality or the truth of the underlying claim."
        ),
    }


def _safe_history(engine_metadata: Mapping[str, Any]) -> dict[str, Any]:
    history: list[dict[str, Any]] = []
    raw_history = _sequence(engine_metadata.get("historical_states"))
    for raw in raw_history[:_MAX_HISTORY_ITEMS]:
        item = _mapping(raw)
        state = _text(item.get("current_trust_state") or item.get("current_state"), limit=80)
        if not state:
            continue
        history.append(
            {
                "state": _status(state),
                "generated_at": _iso(item.get("snapshot_generated_at") or item.get("generated_at")),
                "timestamp_basis": _status(item.get("timestamp_basis")),
                "methodology_version": _text(item.get("methodology_version"), limit=120),
            }
        )
    return {
        "status": "AVAILABLE" if history else "NO_RETAINED_HISTORY_SUPPLIED",
        "authority": "TEMPORAL_TRUST",
        "items": history,
        "truncated": len(raw_history) > _MAX_HISTORY_ITEMS,
        "limitation": (
            None if history else
            "No retained historical TI state records were supplied to this exact canonical claim projection. "
            "A trend or historical posture is not reconstructed by PTL."
        ),
    }


def _safe_delta(value: Any) -> dict[str, Any]:
    delta = _mapping(value)
    if not delta:
        return {
            "status": "NOT_ESTABLISHED",
            "prior_state": None,
            "current_state": None,
            "changed_dimensions": [],
            "affected_pillars": [],
            "revalidation_state": "NOT_ESTABLISHED",
            "limitations": [],
        }
    return {
        "status": _status(delta.get("status")),
        "prior_state": _status(delta.get("prior_state"), default="NOT_SUPPLIED") if delta.get("prior_state") is not None else None,
        "current_state": _status(delta.get("current_state"), default="NOT_SUPPLIED") if delta.get("current_state") is not None else None,
        "changed_dimensions": _safe_string_list(delta.get("changed_dimensions"), limit=12),
        "affected_pillars": _safe_string_list(delta.get("affected_pillars"), limit=12),
        "revalidation_state": _status(delta.get("revalidation_state")),
        "limitations": [
            item for item in (_safe_limitation(v) for v in _sequence(delta.get("limitations"))) if item
        ][:8],
    }


def _safe_temporal_context(value: Any) -> dict[str, Any]:
    temporal = _mapping(value)
    required = temporal.get("revalidation_required")
    return {
        "state": _status(
            temporal.get("current_state")
            or temporal.get("revalidation_status")
            or temporal.get("revalidation_state")
            or temporal.get("trigger_state")
        ),
        "revalidation_required": required if isinstance(required, bool) else None,
        "stale_since": _iso(temporal.get("stale_since")),
        "prior_state": _status(temporal.get("prior_state"), default="NOT_SUPPLIED") if temporal.get("prior_state") is not None else None,
        "prior_generated_at": _iso(temporal.get("prior_generated_at")),
        "authority": "TEMPORAL_TRUST",
    }


def _canonical_ti_source(
    *,
    ucs: ClaimOperationsService,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> Mapping[str, Any] | None:
    loader = getattr(ucs, "load_materialized_trust_intelligence_disclosure", None)
    if not callable(loader):
        raise PTLTrustIntelligenceSourceUnavailable(
            "The canonical PTL-specific Trust Intelligence disclosure reader is not available."
        )
    projection = loader(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    return _mapping(projection) if isinstance(projection, Mapping) else None


@ptl_features_required('feature.public_trust.page.trust_intelligence_disclosure.access', 'feature.public_trust.trust_disclosure.read')
def get_public_claim_trust_intelligence_disclosure(
    db: Session,
    *,
    ucs: ClaimOperationsService,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any]:
    """Return an internal-only TI disclosure preview for an exact public claim version.

    The projection reads the already-materialized canonical TI Overview. It does
    not invoke TI synthesis, modify assessments, or authorize publication.
    """
    for name, value in (
        ("workspace_id", workspace_id),
        ("claim_id", claim_id),
        ("version_number", version_number),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer.")

    claim = (
        db.query(UCSClaim)
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.id == claim_id,
            UCSClaim.version_number == version_number,
        )
        .first()
    )
    if (
        claim is None
        or int(getattr(claim, "workspace_id", 0) or 0) != workspace_id
        or int(getattr(claim, "id", 0) or 0) != claim_id
        or int(getattr(claim, "version_number", 0) or 0) != version_number
        or _status(getattr(claim, "lifecycle", None)) != "LOCKED"
        or _status(getattr(claim, "visibility", None)) != "PUBLIC"
    ):
        raise PTLTrustIntelligenceNotFound(
            "The exact workspace claim version is not available in the LOCKED/PUBLIC directory."
        )

    source = _canonical_ti_source(
        ucs=ucs,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if source is None:
        return _unavailable_projection(
            workspace_id=workspace_id,
            claim=claim,
            claim_id=claim_id,
            version_number=version_number,
            source_state="CANONICAL_TI_SNAPSHOT_NOT_FOUND",
        )

    trust_intelligence = _mapping(source.get("trust_intelligence"))
    canonical_state = _mapping(trust_intelligence.get("canonical_state"))
    engine_metadata = _mapping(trust_intelligence.get("engine_metadata"))

    expected_identity = {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
    }
    for field, expected in expected_identity.items():
        supplied = engine_metadata.get(field)
        try:
            observed = int(supplied) if supplied is not None else None
        except (TypeError, ValueError):
            # Preserve the claim directory row, but disclose no TI state when
            # the materialized identity cannot be validated. Never infer a
            # missing workspace/claim/version value from the relational row.
            return _unavailable_projection(
                workspace_id=workspace_id,
                claim=claim,
                claim_id=claim_id,
                version_number=version_number,
                source_state="CANONICAL_TI_IDENTITY_INVALID",
            )
        if observed != expected:
            return _unavailable_projection(
                workspace_id=workspace_id,
                claim=claim,
                claim_id=claim_id,
                version_number=version_number,
                source_state="CANONICAL_TI_IDENTITY_NOT_ESTABLISHED",
            )

    owner = _status(canonical_state.get("owner"), default="")
    state_id = _text(canonical_state.get("state_id"), limit=160)
    methodology_version = _text(
        canonical_state.get("methodology_version")
        or _mapping(trust_intelligence.get("elite_analytics")).get("methodology_version"),
        limit=120,
    )
    snapshot_contract = _text(canonical_state.get("snapshot_contract_version"), limit=120)
    canonical_state_value = _status(canonical_state.get("current_state"), default="")
    trust_state_value = _status(trust_intelligence.get("current_trust_state"), default="")
    generated_at = _iso(source.get("generated_at"))

    if owner != "TRUST_INTELLIGENCE" or not state_id or not methodology_version or not snapshot_contract:
        raise PTLTrustIntelligenceSourceUnavailable(
            "The canonical TI snapshot is missing its owner, state identity, contract or methodology metadata."
        )
    if not canonical_state_value or canonical_state_value != trust_state_value:
        raise PTLTrustIntelligenceSourceUnavailable(
            "The canonical TI state fields are missing or inconsistent."
        )
    if not generated_at:
        raise PTLTrustIntelligenceSourceUnavailable(
            "The canonical TI snapshot generation timestamp is not available."
        )

    subdomains = _mapping(trust_intelligence.get("subdomains"))
    readiness = _mapping(canonical_state.get("readiness"))
    temporal = (
        _mapping(canonical_state.get("temporal_context"))
        or _mapping(trust_intelligence.get("temporal_context"))
    )
    coverage = _safe_coverage(subdomains, canonical_state)

    confidence = _status(canonical_state.get("confidence"))
    readiness_state = _status(readiness.get("state"))
    current_state = canonical_state_value
    stability = _status(canonical_state.get("stability"))
    trend = _status(canonical_state.get("trend"))
    historical_state = _status(canonical_state.get("historical_state"))

    history = _safe_history(engine_metadata)
    delta = _safe_delta(
        trust_intelligence.get("diligence_delta")
        or canonical_state.get("diligence_delta")
    )
    temporal_projection = _safe_temporal_context(temporal)

    limitation_candidates = list(_sequence(canonical_state.get("limitations")))
    limitation_candidates.extend(_sequence(readiness.get("limitations")))
    limitation_candidates.extend(_sequence(delta.get("limitations")))
    limitations: list[str] = []
    for raw in limitation_candidates:
        safe = _safe_limitation(raw)
        if safe and safe not in limitations:
            limitations.append(safe)
        if len(limitations) >= _MAX_LIMITATIONS:
            break

    return {
        "workspace_id": workspace_id,
        "claim": {
            "claim_id": claim_id,
            "claim_number": _safe_count(getattr(claim, "claim_number", None)),
            "name": _text(getattr(claim, "name", None), limit=255),
            "claim_type": _status(getattr(claim, "claim_type", None)),
            "version_number": version_number,
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "subject_link_status": "NOT_ESTABLISHED_IN_CANONICAL_TI_CLAIM_PROJECTION",
        },
        "assessment": {
            "availability": "AVAILABLE",
            "owner": "TRUST_INTELLIGENCE",
            "state": current_state,
            "confidence": confidence,
            "readiness": readiness_state,
            "stability": stability,
            "trend": trend,
            "historical_state": historical_state,
            "generated_at": generated_at,
            "snapshot_contract_version": snapshot_contract,
            "methodology_version": methodology_version,
            "basis": _text(canonical_state.get("basis"), limit=160),
            "state_reference_status": "CANONICAL_STATE_REFERENCE_RETAINED_NOT_PUBLICLY_EXPOSED",
        },
        "scope": {
            "basis": "EXACT_LOCKED_PUBLIC_CLAIM_VERSION",
            "claim_version": version_number,
            "subject_period_scope": "CLAIM_SCOPE_REMAINS_CANONICAL_CLAIM_OPERATIONS_CONTEXT",
            "profile_subject_link": "NOT_ESTABLISHED",
        },
        "coverage": coverage,
        "pillar_states": _safe_pillar_states(canonical_state.get("pillar_states")),
        "history": history,
        "material_change": delta,
        "temporal_context": temporal_projection,
        "signals": {
            "status": "NOT_INCLUDED_PENDING_DISCLOSURE_POLICY_APPROVAL",
            "items": [],
        },
        "score_and_band_disclosure": {
            "status": "WITHHELD_PENDING_EXPLICIT_DISCLOSURE_APPROVAL",
            "scores_included": False,
            "bands_included": False,
            "confidence_dimensions_included": False,
        },
        "limitations": limitations,
        "disclosure": {
            "status": "INTERNAL_PREVIEW_ONLY",
            "approval_status": "NOT_ESTABLISHED",
            "audience_class": None,
            "purpose_code": None,
            "external_access_enabled": False,
            "publication_snapshot_created": False,
            "authority": "PTL_PUBLICATION_GOVERNANCE_PENDING",
        },
        "source_authority": {
            "assessment": "TRUST_INTELLIGENCE",
            "claim_identity_and_lifecycle": "CLAIM_OPERATIONS_UCS",
            "temporal_history_and_revalidation": "TEMPORAL_TRUST",
            "verification": "TVS",
            "performance": "TPS",
            "analytics": "DAS",
        },
        "limitations_notice": (
            "This is an internal disclosure preview of an exact canonical TI claim snapshot. "
            "It is not an approval, endorsement, suitability opinion or public PTL publication."
        ),
    }


def _unavailable_projection(
    *,
    workspace_id: int,
    claim: UCSClaim,
    claim_id: int,
    version_number: int,
    source_state: str,
) -> dict[str, Any]:
    return {
        "workspace_id": workspace_id,
        "claim": {
            "claim_id": claim_id,
            "claim_number": _safe_count(getattr(claim, "claim_number", None)),
            "name": _text(getattr(claim, "name", None), limit=255),
            "claim_type": _status(getattr(claim, "claim_type", None)),
            "version_number": version_number,
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "subject_link_status": "NOT_ESTABLISHED_IN_CANONICAL_TI_CLAIM_PROJECTION",
        },
        "assessment": {
            "availability": "NOT_AVAILABLE",
            "availability_basis": source_state,
            "owner": "TRUST_INTELLIGENCE",
            "state": "NOT_ESTABLISHED",
            "confidence": "NOT_ESTABLISHED",
            "readiness": "NOT_ESTABLISHED",
            "stability": "NOT_ESTABLISHED",
            "trend": "NOT_ESTABLISHED",
            "historical_state": "NOT_ESTABLISHED",
            "generated_at": None,
            "snapshot_contract_version": None,
            "methodology_version": None,
            "basis": None,
            "state_reference_status": "NOT_AVAILABLE",
        },
        "scope": {
            "basis": "EXACT_LOCKED_PUBLIC_CLAIM_VERSION",
            "claim_version": version_number,
            "subject_period_scope": "CLAIM_SCOPE_REMAINS_CANONICAL_CLAIM_OPERATIONS_CONTEXT",
            "profile_subject_link": "NOT_ESTABLISHED",
        },
        "coverage": {
            "assessment_state": "NOT_ASSESSED",
            "evaluation_status": "NOT_ESTABLISHED",
            "required_pillar_count": None,
            "selected_pillar_count": None,
            "represented_pillar_count": None,
            "current_pillar_count": None,
            "stale_pillar_count": None,
            "missing_pillar_count": None,
            "unavailable_pillar_count": None,
            "unresolved_pillar_count": None,
            "consistency": {"current": "NOT_ESTABLISHED", "selected": "NOT_ESTABLISHED"},
            "interpretation": "No canonical TI coverage assessment is available for this exact claim version.",
        },
        "pillar_states": [],
        "history": {
            "status": "NO_RETAINED_HISTORY_SUPPLIED",
            "authority": "TEMPORAL_TRUST",
            "items": [],
            "truncated": False,
            "limitation": "No canonical TI history is available for this exact claim version.",
        },
        "material_change": _safe_delta(None),
        "temporal_context": _safe_temporal_context(None),
        "signals": {"status": "NOT_INCLUDED_PENDING_DISCLOSURE_POLICY_APPROVAL", "items": []},
        "score_and_band_disclosure": {
            "status": "WITHHELD_PENDING_EXPLICIT_DISCLOSURE_APPROVAL",
            "scores_included": False,
            "bands_included": False,
            "confidence_dimensions_included": False,
        },
        "limitations": ["Canonical Trust Intelligence assessment is unavailable for this exact claim version."],
        "disclosure": {
            "status": "INTERNAL_PREVIEW_ONLY",
            "approval_status": "NOT_ESTABLISHED",
            "audience_class": None,
            "purpose_code": None,
            "external_access_enabled": False,
            "publication_snapshot_created": False,
            "authority": "PTL_PUBLICATION_GOVERNANCE_PENDING",
        },
        "source_authority": {
            "assessment": "TRUST_INTELLIGENCE",
            "claim_identity_and_lifecycle": "CLAIM_OPERATIONS_UCS",
            "temporal_history_and_revalidation": "TEMPORAL_TRUST",
            "verification": "TVS",
            "performance": "TPS",
            "analytics": "DAS",
        },
        "limitations_notice": (
            "This claim version remains in the LOCKED/PUBLIC Claim Operations directory, but a canonical TI assessment "
            "is not available for this exact version. PTL does not derive or substitute an assessment."
        ),
    }
