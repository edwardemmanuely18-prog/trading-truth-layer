from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.verification.verification_context import (
    VerificationContext as V1VerificationContext,
)
from app.services.verification_v2.verification_context import (
    VerificationContext as V2VerificationContext,
    build_verification_context as build_v2_verification_context,
)
from app.services.verification_v2.verification_models import (
    EvidenceProfile,
    VerificationScope,
)


def build_v2_claim_context_from_v1(
    *,
    v1_context: V1VerificationContext,
) -> V2VerificationContext:
    """
    Convert the production V1 verification context into the V2 boundary
    without querying the database a second time.

    This is a migration/parity adapter only.

    Ownership remains:
        V1 context builder -> source data
        V2 VerificationContext -> canonical V2 analytical boundary
    """

    scope = VerificationScope(
        claim_schema_id=int(
            v1_context.claim_schema.id
        ),
        workspace_id=int(
            v1_context.claim_schema.workspace_id
        ),
        purpose=getattr(
            v1_context.claim_schema,
            "purpose",
            None,
        ),
        period_start=getattr(
            v1_context.claim_schema,
            "period_start",
            None,
        ),
        period_end=getattr(
            v1_context.claim_schema,
            "period_end",
            None,
        ),
        metadata={
            "parity_source": "production_v1_verification_context",
        },
    )

    evidence = {
        "trading": tuple(
            v1_context.trades or ()
        ),
        "infrastructure": tuple(
            v1_context.broker_connections or ()
        ),
        "governance": tuple(
            v1_context.audit_events or ()
        ),
        "reviews": tuple(
            v1_context.review_statements or ()
        ),
        "disputes": tuple(
            v1_context.disputes or ()
        ),
        "risk": (),
        "financial": (),
        "identity": (),
    }

    # Legacy V1 context has a single integrity scan plus alerts.
    integrity_context = {
        "scan": v1_context.integrity_scan,
        "alerts": tuple(
            v1_context.integrity_alerts or ()
        ),
        "scan_available": (
            v1_context.integrity_scan is not None
        ),
        "source": "production_v1_integrity_context",
    }

    governance_context = {
        "claim_status": getattr(
            v1_context.claim_schema,
            "status",
            None,
        ),
        "claim_versions": tuple(
            v1_context.claim_versions or ()
        ),
        "audit_events": tuple(
            v1_context.audit_events or ()
        ),
    }

    review_context = {
        "review_statements": tuple(
            v1_context.review_statements or ()
        ),
    }

    dispute_context = {
        "disputes": tuple(
            v1_context.disputes or ()
        ),
    }

    transparency_context = {
        "public": bool(
            getattr(
                v1_context.claim_schema,
                "is_public",
                False,
            )
        ),
        "verification_hash": bool(
            getattr(
                v1_context.claim_schema,
                "verification_hash",
                None,
            )
        ),
        "claim_hash": bool(
            getattr(
                v1_context.claim_schema,
                "claim_hash",
                None,
            )
        ),
        "verification": bool(
            getattr(
                v1_context.claim_schema,
                "verified_at",
                None,
            )
        ),
        "pdf": bool(
            getattr(
                v1_context.claim_schema,
                "locked_pdf_path",
                None,
            )
        ),
        "evidence_snapshot": bool(
            getattr(
                v1_context.claim_schema,
                "evidence_snapshot_hash",
                None,
            )
        ),
        "scope_hash": bool(
            getattr(
                v1_context.claim_schema,
                "scope_hash",
                None,
            )
        ),
        "lifecycle_hash": bool(
            getattr(
                v1_context.claim_schema,
                "lifecycle_hash",
                None,
            )
        ),
        "integrity_snapshot": bool(
            getattr(
                v1_context.claim_schema,
                "integrity_snapshot_json",
                None,
            )
        ),
    }

    metadata = dict(
        v1_context.metadata or {}
    )

    # Batch 14 parity bridge: retain the exact legacy trade objects so V2 can
    # reproduce historical V1 provenance scoring without re-querying the DB.
    metadata["legacy_trades"] = tuple(v1_context.trades or ())
    metadata["parity_trades"] = tuple(v1_context.trades or ())

    metadata["transparency_context"] = (
        transparency_context
    )

    metadata["registry_evidence_count"] = len(
        v1_context.evidence_records or ()
    )
    metadata["claim_trade_count"] = len(
        v1_context.trades or ()
    )

    metadata["network_provenance"] = {}

    # The Network V1 contract derives provenance from context.trades. The V2
    # Network engine therefore resolves primary tier from metadata["legacy_trades"]
    # rather than guessing it from Registry labels.

    registry_context = {
        "evidence": evidence,
        "evidence_profile": EvidenceProfile(
            total_objects=(
                sum(
                    len(value)
                    for value in evidence.values()
                )
            ),
            trading_objects=len(
                evidence["trading"]
            ),
            infrastructure_objects=len(
                evidence["infrastructure"]
            ),
            governance_objects=len(
                evidence["governance"]
            ),
            providers=(
                _providers(
                    v1_context.evidence_records
                )
            ),
            evidence_types=(
                _evidence_types(
                    v1_context.evidence_records
                )
            ),
            registry_snapshot_id=(
                metadata.get(
                    "registry_snapshot_id"
                )
            ),
            metadata={
                "provenance": bool(
                    v1_context.evidence_profile
                ),
            },
        ),
        "reconciliation_context": metadata.get(
            "reconciliation_context",
            {},
        ),
        "coverage_context": metadata.get(
            "coverage_context",
            {
                "state": (
                    "complete"
                    if v1_context.trades is not None
                    else "unknown"
                )
            },
        ),
        "freshness_context": metadata.get(
            "freshness_context",
            {},
        ),
        "authority_context": metadata.get(
            "authority_context",
            {},
        ),
        "independence_context": metadata.get(
            "independence_context",
            {},
        ),
        "dependency_context": metadata.get(
            "dependency_context",
            {},
        ),
        "sufficiency_context": metadata.get(
            "sufficiency_context",
            {},
        ),
        "integrity_context": integrity_context,
        "governance_context": governance_context,
        "review_context": review_context,
        "dispute_context": dispute_context,
        "metadata": metadata,
    }

    return build_v2_verification_context(
        scope=scope,
        registry_context=registry_context,
        claim=v1_context.claim_schema,
        workspace=v1_context.workspace,
    )


def _providers(
    records: Any,
) -> tuple[str, ...]:
    values: list[str] = []
    seen: set[str] = set()

    for record in records or ():
        for attr in (
            "provider_name",
            "provider",
            "source_system",
            "source",
        ):
            value = (
                record.get(attr)
                if isinstance(record, Mapping)
                else getattr(
                    record,
                    attr,
                    None,
                )
            )

            if value:
                text = str(value)
                if text not in seen:
                    seen.add(text)
                    values.append(text)
                break

    return tuple(values)


def _evidence_types(
    records: Any,
) -> tuple[str, ...]:
    values: list[str] = []
    seen: set[str] = set()

    for record in records or ():
        for attr in (
            "evidence_type",
            "record_type",
            "type",
        ):
            value = (
                record.get(attr)
                if isinstance(record, Mapping)
                else getattr(
                    record,
                    attr,
                    None,
                )
            )

            if value:
                text = str(value)
                if text not in seen:
                    seen.add(text)
                    values.append(text)
                break

    return tuple(values)
