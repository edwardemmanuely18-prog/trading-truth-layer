from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from .models.domain import AuthorityPosture, ProviderSourceContext, SourceProvenance
from .models.enums import AcquisitionEngine, ProvenanceStatus, SourceAuthorityBasis


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def context_snapshot(context: ProviderSourceContext) -> dict[str, Any]:
    return {
        "psc_id": context.psc_id,
        "workspace_id": context.workspace_id,
        "source_key": context.source_key,
        "source_identity": asdict(context.source_identity),
        "source_role": context.source_role.value,
        "scope": context.scope.as_dict(),
        "representation": context.representation.as_dict(),
        "authority": context.authority.as_dict(),
        "provenance": context.provenance.as_dict(),
        "state": context.state.value,
        "current_version": context.current_version,
        "health": context.health.as_dict(),
    }


def context_snapshot_hash(context: ProviderSourceContext) -> str:
    return sha256_json(context_snapshot(context))


def build_initial_provenance(
    *,
    engine: AcquisitionEngine | None,
    provider_connection_id: str | None,
    provider_controlled: bool = False,
) -> SourceProvenance:
    return SourceProvenance(
        status=ProvenanceStatus.PARTIAL,
        acquisition_engines=(engine,) if engine else (),
        acquisition_methods=(),
        source_reference=None,
        connection_reference=provider_connection_id,
        raw_source_reference=None,
        provider_controlled=provider_controlled,
        observed_at=datetime.now(timezone.utc),
        notes="Source context established; this does not certify source evidence authenticity.",
    )


def build_authority_posture(
    *,
    basis: SourceAuthorityBasis,
    provider_controlled: bool,
    declared_by: str | None = None,
) -> AuthorityPosture:
    return AuthorityPosture(
        basis=basis,
        authority_status=ProvenanceStatus.DECLARED if declared_by else ProvenanceStatus.UNESTABLISHED,
        source_control="Provider/system access boundary is represented here; artifact authenticity remains separate.",
        independence="UNASSESSED",
        dependency="UNASSESSED",
        declared_by=declared_by,
        notes=(
            "Provider-controlled authority posture is contextual only; it does not establish evidence truth."
            if provider_controlled
            else "Authority basis is contextual and must not be treated as verification."
        ),
    )


__all__ = [
    "canonical_json",
    "sha256_json",
    "context_snapshot",
    "context_snapshot_hash",
    "build_initial_provenance",
    "build_authority_posture",
]
