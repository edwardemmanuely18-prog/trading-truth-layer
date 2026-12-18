from __future__ import annotations

"""Owner-backed canonical subject resolution for IIS intake.

IIS does not mint canonical identities. This module verifies identifiers against
TTL's existing owning domains and leaves unsupported/unavailable types PENDING.
"""

from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import text


class CanonicalSubjectResolutionError(ValueError):
    """A supplied canonical subject or linked claim could not be verified."""


_SUBJECT_TYPE_ALIASES = {
    "MANDATE": "INVESTMENT_MANDATE",
}

_SUPPORTED_SUBJECT_TYPES = {
    "ACCOUNT",
    "CLAIM",
    "INSTITUTION",
    "MANAGER",
    "FUND",
    "STRATEGY",
    "PORTFOLIO",
    "INVESTMENT_MANDATE",
    "PROVIDER",
    "MARKET",
    "OTHER",
}

_UNRESOLVED_OWNERS = {
    "PORTFOLIO": "The authoritative portfolio lookup is not exposed by a registered TTL owner domain.",
    "INVESTMENT_MANDATE": (
        "The investment-mandate owner contract is not registered. A strategy identity "
        "or an IIS case mandate must not be substituted for an investment mandate."
    ),
    "MANAGER": "The authoritative manager lookup is not exposed by the registered source adapters.",
    "PROVIDER": "A canonical provider-entity lookup is not exposed; provider connection identity is not a provider entity identity.",
    "MARKET": "The canonical market/instrument lookup is not exposed by the current Market Environment resolver contract.",
    "OTHER": "An explicit owner-domain resolver has not been registered for this subject type.",
}


def _value(value: Any) -> Any:
    return getattr(value, "value", value)


def _clean_id(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(value).strip()
    return rendered or None


def _canonical_reference(
    *,
    workspace_id: int,
    domain: str,
    object_type: str,
    canonical_id: str,
    version: str | int | None = None,
    snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Build the common workspace-bound owner reference used across IIS subjects."""
    return {
        "workspace_id": int(workspace_id),
        "domain": str(domain),
        "object_type": str(object_type).upper(),
        "canonical_id": str(canonical_id),
        "version": str(version) if version is not None else None,
        "snapshot_id": str(snapshot_id) if snapshot_id is not None else None,
    }


def _resolve_ptl_subject_reference(
    db,
    *,
    workspace_id: int,
    subject_type: str,
    candidate_id: str | None,
    reported_label: str,
    now: str,
) -> tuple[dict[str, Any], str]:
    """Resolve a fund/strategy identity from the existing PTL Subject Registry.

    Only an exact, workspace-scoped ACTIVE subject can resolve for IIS intake.
    Draft/archived subjects and malformed or unavailable references remain
    candidate-only; no identity is created or inferred here.
    """
    base = {"type": subject_type, "reported_label": reported_label}
    if not candidate_id:
        return {
            **base,
            "resolution": {
                "status": "PENDING",
                "owner_domain": "PTL_SUBJECT_REGISTRY",
                "reason": f"Select an existing ACTIVE PTL {subject_type.lower()} subject.",
            },
        }, "PENDING"

    try:
        normalized_id = str(UUID(candidate_id))
    except (TypeError, ValueError, AttributeError):
        return {
            **base,
            "candidate_id": candidate_id,
            "resolution": {
                "status": "PENDING",
                "owner_domain": "PTL_SUBJECT_REGISTRY",
                "reason": "The supplied PTL subject candidate is not a valid canonical UUID.",
                "checked_at": now,
            },
        }, "PENDING"

    try:
        row = db.execute(
            text("""
                SELECT subject_id::text AS subject_id, subject_type, subject_code,
                       display_name, profile_status, version
                FROM ttl_ptl_subjects_v2
                WHERE workspace_id=:workspace_id
                  AND subject_id=CAST(:subject_id AS uuid)
                  AND subject_type=:subject_type
                LIMIT 1
            """),
            {
                "workspace_id": int(workspace_id),
                "subject_id": normalized_id,
                "subject_type": subject_type,
            },
        ).mappings().first()
    except Exception:
        return {
            **base,
            "candidate_id": normalized_id,
            "resolution": {
                "status": "PENDING",
                "outcome": "SOURCE_UNAVAILABLE",
                "owner_domain": "PTL_SUBJECT_REGISTRY",
                "reason": "The PTL Subject Registry could not verify this reference. The intake remains pending; retry after the owning registry is available.",
                "checked_at": now,
            },
        }, "PENDING"

    if row is None:
        return {
            **base,
            "candidate_id": normalized_id,
            "resolution": {
                "status": "PENDING",
                "owner_domain": "PTL_SUBJECT_REGISTRY",
                "reason": (
                    f"No {subject_type.lower()} subject with this identifier exists "
                    "in the requested workspace."
                ),
                "checked_at": now,
            },
        }, "PENDING"

    profile_status = str(row.get("profile_status") or "UNKNOWN").strip().upper()
    if profile_status != "ACTIVE":
        return {
            **base,
            "candidate_id": str(row["subject_id"]),
            "resolution": {
                "status": "PENDING",
                "owner_domain": "PTL_SUBJECT_REGISTRY",
                "reason": (
                    f"The PTL {subject_type.lower()} subject is {profile_status}; "
                    "only ACTIVE subjects can resolve for IIS intake."
                ),
                "profile_status": profile_status,
                "subject_version": int(row["version"]),
                "checked_at": now,
            },
        }, "PENDING"

    canonical_id = str(row["subject_id"])
    subject_version = int(row["version"])
    return {
        "type": subject_type,
        "id": canonical_id,
        "reported_label": reported_label,
        "resolution": {
            "status": "RESOLVED",
            "owner_domain": "PTL_SUBJECT_REGISTRY",
            "canonical_reference": _canonical_reference(
                workspace_id=workspace_id,
                domain="PTL_SUBJECT_REGISTRY",
                object_type=subject_type,
                canonical_id=canonical_id,
                version=subject_version,
            ),
            "resolved_at": now,
            "canonical_label": str(row["display_name"]),
            "subject_code": str(row["subject_code"]),
            "profile_status": profile_status,
            "subject_version": subject_version,
        },
    }, "RESOLVED"


def _verify_exact_claim(
    db,
    *,
    workspace_id: int,
    claim_id: int,
    claim_version: int,
    composite_snapshot_id: str,
) -> dict[str, Any]:
    row = db.execute(
        text("""
            WITH exact_claim_snapshots AS (
                SELECT c.id AS claim_id, c.workspace_id, c.version_number,
                       c.claim_type, c.name, c.lifecycle, c.claim_hash,
                       r.composite_snapshot_id, r.generated_at,
                       r.snapshot_revision_id, r.revision_number, r.source_claim_hash,
                       'REVISION'::varchar(8) AS snapshot_storage_kind,
                       1 AS source_priority
                FROM ucs_claims c
                JOIN public.ucs_claim_snapshot_revisions r
                  ON r.workspace_id=c.workspace_id
                 AND r.claim_id=c.id
                 AND r.version_number=c.version_number
                WHERE c.workspace_id=:workspace_id
                  AND c.id=:claim_id
                  AND c.version_number=:claim_version
                  AND r.composite_snapshot_id=:snapshot_id
                UNION ALL
                SELECT c.id AS claim_id, c.workspace_id, c.version_number,
                       c.claim_type, c.name, c.lifecycle, c.claim_hash,
                       s.composite_snapshot_id, s.generated_at,
                       NULL::varchar(36) AS snapshot_revision_id,
                       NULL::integer AS revision_number,
                       NULL::varchar(128) AS source_claim_hash,
                       'LEGACY'::varchar(8) AS snapshot_storage_kind,
                       2 AS source_priority
                FROM ucs_claims c
                JOIN public.ucs_claim_snapshots s
                  ON s.workspace_id=c.workspace_id
                 AND s.claim_id=c.id
                 AND s.version_number=c.version_number
                WHERE c.workspace_id=:workspace_id
                  AND c.id=:claim_id
                  AND c.version_number=:claim_version
                  AND s.composite_snapshot_id=:snapshot_id
            ), ranked_claim_snapshots AS (
                SELECT exact_claim_snapshots.*,
                       COUNT(*) OVER () AS exact_match_count
                FROM exact_claim_snapshots
            )
            SELECT claim_id, workspace_id, version_number, claim_type, name,
                   lifecycle, claim_hash, composite_snapshot_id, generated_at,
                   snapshot_revision_id, revision_number, source_claim_hash,
                   snapshot_storage_kind, exact_match_count
            FROM ranked_claim_snapshots
            ORDER BY source_priority
            LIMIT 1
        """),
        {
            "workspace_id": int(workspace_id),
            "claim_id": int(claim_id),
            "claim_version": int(claim_version),
            "snapshot_id": str(composite_snapshot_id),
        },
    ).mappings().first()
    if row is None:
        raise CanonicalSubjectResolutionError(
            "The exact Claim Library record, version and UCS composite snapshot could not be verified in this workspace."
        )
    if int(row.get("exact_match_count") or 1) != 1:
        raise CanonicalSubjectResolutionError(
            "The exact Claim Library composite snapshot is ambiguous across revision and legacy storage."
        )
    return {
        "claim_id": int(row["claim_id"]),
        "claim_version": int(row["version_number"]),
        "composite_snapshot_id": str(row["composite_snapshot_id"]),
        "snapshot_storage_kind": row.get("snapshot_storage_kind"),
        "snapshot_revision_id": row.get("snapshot_revision_id"),
        "snapshot_revision_number": row.get("revision_number"),
        "source_claim_hash": row.get("source_claim_hash"),
        "claim_type": str(row["claim_type"]),
        "claim_name": str(row["name"]),
        "claim_lifecycle": str(row["lifecycle"]),
        "claim_hash": row.get("claim_hash"),
        "snapshot_generated_at": row["generated_at"].isoformat() if row.get("generated_at") else None,
    }


def resolve_intake_subject_reference(
    db,
    *,
    workspace_id: int,
    subject_reference: Mapping[str, Any],
    claim_id: int | None = None,
    claim_version: int | None = None,
    composite_snapshot_id: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Verify an intake subject through its canonical owner.

    Returns a canonical subject reference and RESOLVED/PENDING. An identifier
    supplied by a caller is treated as a candidate until the owner confirms it.
    Unsupported source types remain PENDING; their candidate ID is never stored
    in the canonical ``id`` field.
    """
    if not isinstance(subject_reference, Mapping):
        raise CanonicalSubjectResolutionError("subject_reference must be an object")
    supplied_subject_type = str(subject_reference.get("type") or "").strip().upper()
    subject_type = _SUBJECT_TYPE_ALIASES.get(supplied_subject_type, supplied_subject_type)
    if subject_type not in _SUPPORTED_SUBJECT_TYPES:
        raise CanonicalSubjectResolutionError("Unsupported canonical subject type")

    candidate_id = _clean_id(subject_reference.get("id") or subject_reference.get("candidate_id"))
    reported_label = _clean_id(subject_reference.get("reported_label"))
    if not reported_label and candidate_id:
        # The database contract requires a reported label for PENDING records.
        reported_label = candidate_id
    if not reported_label:
        raise CanonicalSubjectResolutionError(
            "A reported subject name is required until its owning domain verifies the canonical identifier."
        )

    base = {"type": subject_type, "reported_label": reported_label}
    now = datetime.now(timezone.utc).isoformat()

    # A linked claim is an independent canonical reference even when another
    # subject (for example an account or institution) is the intake's primary
    # subject. Verify the exact claim/version/snapshot before any early return.
    verified_linked_claim = None
    if claim_id is not None:
        if claim_version is None or not composite_snapshot_id:
            raise CanonicalSubjectResolutionError(
                "A claim-linked intake requires an exact claim version and composite snapshot."
            )
        verified_linked_claim = _verify_exact_claim(
            db, workspace_id=workspace_id, claim_id=int(claim_id),
            claim_version=int(claim_version), composite_snapshot_id=str(composite_snapshot_id),
        )

    if subject_type in {"FUND", "STRATEGY"}:
        return _resolve_ptl_subject_reference(
            db,
            workspace_id=int(workspace_id),
            subject_type=subject_type,
            candidate_id=candidate_id,
            reported_label=reported_label,
            now=now,
        )

    if subject_type == "ACCOUNT":
        if not candidate_id:
            return {
                **base,
                "resolution": {
                    "status": "PENDING",
                    "owner_domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                    "reason": "Select an existing verified workspace account.",
                },
            }, "PENDING"
        try:
            from app.services.institutional_source_topology.models import (
                AccountBindingState,
                AccountIdentityState,
                AccountSourceType,
            )
            from app.services.institutional_source_topology.persistence import workspace_account_repository

            account = next(
                (
                    item for item in workspace_account_repository.list_workspace_accounts(int(workspace_id))
                    if str(item.workspace_account_id) == candidate_id
                ),
                None,
            )
            if account is None or _value(account.identity_state) != AccountIdentityState.VERIFIED.value:
                return {
                    **base,
                    "candidate_id": candidate_id,
                    "resolution": {
                        "status": "PENDING",
                        "owner_domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                        "reason": "The account is absent from the workspace registry or is not VERIFIED.",
                    },
                }, "PENDING"
            bindings = workspace_account_repository.list_bindings(int(workspace_id), candidate_id)
            accepted_source_types = {
                AccountSourceType.PROVIDER_CONNECTION.value,
                AccountSourceType.PROVIDER_SOURCE_CONTEXT.value,
            }
            active_bindings = [
                binding for binding in bindings
                if _value(binding.state) == AccountBindingState.ACTIVE.value
                and _value(binding.source_type) in accepted_source_types
            ]
            if not active_bindings:
                return {
                    **base,
                    "candidate_id": candidate_id,
                    "resolution": {
                        "status": "PENDING",
                        "owner_domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                        "reason": "The verified account has no active Provider Connections or PSC source binding.",
                    },
                }, "PENDING"
            return {
                "type": "ACCOUNT",
                "id": str(account.workspace_account_id),
                "reported_label": reported_label,
                "resolution": {
                    "status": "RESOLVED",
                    "owner_domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                    "canonical_reference": _canonical_reference(
                        workspace_id=workspace_id,
                        domain="INSTITUTIONAL_SOURCE_TOPOLOGY",
                        object_type="ACCOUNT",
                        canonical_id=str(account.workspace_account_id),
                    ),
                    "resolved_at": now,
                    "identity_state": _value(account.identity_state),
                    "source_bindings": [
                        {
                            "binding_id": str(binding.binding_id),
                            "source_type": _value(binding.source_type),
                            "source_id": str(binding.source_id),
                            "provider_connection_id": binding.provider_connection_id,
                            "psc_id": binding.psc_id,
                            "state": _value(binding.state),
                        }
                        for binding in active_bindings[:20]
                    ],
                },
            }, "RESOLVED"
        except CanonicalSubjectResolutionError:
            raise
        except Exception:
            return {
                **base,
                "candidate_id": candidate_id,
                "resolution": {
                    "status": "PENDING",
                    "outcome": "SOURCE_UNAVAILABLE",
                    "owner_domain": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                    "reason": "Institutional Source Topology could not currently verify this account. The intake is retained as pending; retry after the owning registry is available.",
                    "checked_at": now,
                },
            }, "PENDING"

    if subject_type == "CLAIM":
        if not candidate_id or claim_id is None or claim_version is None or not composite_snapshot_id:
            raise CanonicalSubjectResolutionError(
                "A Claim subject requires a canonical Claim Library ID, exact version and existing UCS composite snapshot."
            )
        try:
            parsed_claim_id = int(candidate_id)
        except (TypeError, ValueError) as exc:
            raise CanonicalSubjectResolutionError("The canonical claim ID must be a positive integer") from exc
        if parsed_claim_id < 1 or parsed_claim_id != int(claim_id):
            raise CanonicalSubjectResolutionError("The selected Claim subject ID must match the linked claim_id")
        # The independent linked-claim verification above has already checked
        # that exact record; require its identity to match the primary subject.
        verified_claim = verified_linked_claim
        if not verified_claim or int(verified_claim["claim_id"]) != parsed_claim_id:
            raise CanonicalSubjectResolutionError("The selected Claim subject does not match the verified canonical Claim Library record")
        return {
            "type": "CLAIM",
            "id": str(parsed_claim_id),
            "reported_label": reported_label,
            "resolution": {
                "status": "RESOLVED",
                "owner_domain": "CLAIM_OPERATIONS",
                "resolver": "CLAIM_LIBRARY_UCS",
                "canonical_reference": _canonical_reference(
                    workspace_id=workspace_id,
                    domain="CLAIM_OPERATIONS",
                    object_type="CLAIM",
                    canonical_id=str(parsed_claim_id),
                    version=int(verified_claim["claim_version"]),
                    snapshot_id=str(verified_claim["composite_snapshot_id"]),
                ),
                "resolved_at": now,
                **verified_claim,
            },
        }, "RESOLVED"

    if subject_type == "INSTITUTION":
        if not candidate_id:
            return {
                **base,
                "resolution": {
                    "status": "PENDING",
                    "owner_domain": "IEC_INSTITUTIONAL_PROFILE",
                    "reason": "Select an existing workspace institutional profile.",
                },
            }, "PENDING"
        profile = db.execute(
            text("""
                SELECT institutional_profile_id, legal_name, institution_type,
                       jurisdiction, operating_model
                FROM iec_institutional_profiles
                WHERE workspace_id=:workspace_id
                  AND institutional_profile_id=:profile_id
                LIMIT 1
            """),
            {"workspace_id": int(workspace_id), "profile_id": candidate_id},
        ).mappings().first()
        if profile is None:
            return {
                **base,
                "candidate_id": candidate_id,
                "resolution": {
                    "status": "PENDING",
                    "owner_domain": "IEC_INSTITUTIONAL_PROFILE",
                    "reason": "The selected institutional profile does not exist in this workspace.",
                },
            }, "PENDING"
        return {
            "type": "INSTITUTION",
            "id": str(profile["institutional_profile_id"]),
            "reported_label": reported_label,
            "resolution": {
                "status": "RESOLVED",
                "owner_domain": "IEC_INSTITUTIONAL_PROFILE",
                "canonical_reference": _canonical_reference(
                    workspace_id=workspace_id,
                    domain="IEC_INSTITUTIONAL_PROFILE",
                    object_type="INSTITUTION",
                    canonical_id=str(profile["institutional_profile_id"]),
                ),
                "resolved_at": now,
                "canonical_label": str(profile["legal_name"]),
                "institution_type": str(profile["institution_type"]),
                "jurisdiction": profile.get("jurisdiction"),
                "operating_model": profile.get("operating_model"),
            },
        }, "RESOLVED"

    # The optional claim reference was independently verified above. It does
    # not resolve an unsupported primary subject type.
    if candidate_id:
        base["candidate_id"] = candidate_id
    base["resolution"] = {
        "status": "PENDING",
        "owner_domain": "UNRESOLVED_OWNER",
        "reason": _UNRESOLVED_OWNERS.get(subject_type, "No verified resolver is registered for this subject type."),
        "checked_at": now,
    }
    return base, "PENDING"


__all__ = ["CanonicalSubjectResolutionError", "resolve_intake_subject_reference"]
