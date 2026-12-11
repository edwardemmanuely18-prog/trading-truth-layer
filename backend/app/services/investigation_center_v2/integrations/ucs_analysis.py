from __future__ import annotations
from typing import Any, Mapping
from app.services.investigation_center_v2.contracts.analysis import AnalysisValidationError, safe_ucs_output_references


class UCSAnalysisUnavailable(RuntimeError):
    pass


class UCSAnalysisAdapter:
    """Safe metadata adapter. It never copies canonical metric or raw evidence payloads."""

    @staticmethod
    def load_exact(db, *, workspace_id: int, claim_id: int, version_number: int,
                   composite_snapshot_id: str) -> dict[str, Any]:
        from sqlalchemy import text
        # Exact-reference resolution is deliberately different from current-revision
        # resolution: an IIS case pins a supplied composite_snapshot_id, so the
        # adapter must resolve that exact identifier and must never redirect it to
        # a newer revision. New immutable revisions are preferred; exact legacy
        # identifiers remain resolvable while historical cases are migrated.
        row = db.execute(text("""
            WITH exact_candidates AS (
                SELECT workspace_id, claim_id, version_number, composite_snapshot_id,
                       evidence_snapshot_id, performance_snapshot_id, verification_snapshot_id,
                       generated_at, bundle_json, trust_projection_json,
                       snapshot_revision_id, revision_number, source_claim_hash,
                       'REVISION'::varchar(8) AS snapshot_storage_kind,
                       1 AS source_priority
                FROM public.ucs_claim_snapshot_revisions
                WHERE workspace_id=:workspace_id AND claim_id=:claim_id
                  AND version_number=:version_number
                  AND composite_snapshot_id=:snapshot_id
                UNION ALL
                SELECT workspace_id, claim_id, version_number, composite_snapshot_id,
                       evidence_snapshot_id, performance_snapshot_id, verification_snapshot_id,
                       generated_at, bundle_json, trust_projection_json,
                       NULL::varchar(36) AS snapshot_revision_id,
                       NULL::integer AS revision_number,
                       NULL::varchar(128) AS source_claim_hash,
                       'LEGACY'::varchar(8) AS snapshot_storage_kind,
                       2 AS source_priority
                FROM public.ucs_claim_snapshots
                WHERE workspace_id=:workspace_id AND claim_id=:claim_id
                  AND version_number=:version_number
                  AND composite_snapshot_id=:snapshot_id
            ), ranked_candidates AS (
                SELECT exact_candidates.*, COUNT(*) OVER () AS exact_match_count
                FROM exact_candidates
            )
            SELECT workspace_id, claim_id, version_number, composite_snapshot_id,
                   evidence_snapshot_id, performance_snapshot_id, verification_snapshot_id,
                   generated_at, bundle_json, trust_projection_json,
                   snapshot_revision_id, revision_number, source_claim_hash,
                   snapshot_storage_kind, exact_match_count
            FROM ranked_candidates
            ORDER BY source_priority
            LIMIT 1
        """), {"workspace_id": workspace_id, "claim_id": claim_id,
              "version_number": version_number, "snapshot_id": composite_snapshot_id}).mappings().first()
        if row is None:
            raise UCSAnalysisUnavailable("The exact case-linked UCS composite snapshot was not found")
        data = dict(row)
        if int(data.get("exact_match_count") or 1) != 1:
            raise UCSAnalysisUnavailable(
                "The exact case-linked UCS composite snapshot is ambiguous across revision and legacy storage"
            )
        bundle = data.get("bundle_json") or {}
        if isinstance(bundle, str):
            import json
            try: bundle = json.loads(bundle)
            except json.JSONDecodeError as exc: raise UCSAnalysisUnavailable("UCS snapshot bundle is not valid JSON") from exc
        if not isinstance(bundle, Mapping):
            raise UCSAnalysisUnavailable("UCS snapshot bundle has an unsupported structure")
        snapshot = dict(bundle)
        trust_projection = data.get("trust_projection_json") or {}
        if isinstance(trust_projection, str):
            import json
            try:
                trust_projection = json.loads(trust_projection)
            except json.JSONDecodeError as exc:
                raise UCSAnalysisUnavailable("UCS trust projection is not valid JSON") from exc
        if isinstance(trust_projection, Mapping):
            snapshot["trust_projection_json"] = dict(trust_projection)
        snapshot.update({
            "workspace_id": data["workspace_id"], "claim_id": data["claim_id"],
            "version_number": data["version_number"], "composite_snapshot_id": data["composite_snapshot_id"],
            "evidence_snapshot_id": data.get("evidence_snapshot_id"),
            "performance_snapshot_id": data.get("performance_snapshot_id"),
            "verification_snapshot_id": data.get("verification_snapshot_id"),
            "generated_at": data.get("generated_at") or snapshot.get("generated_at"),
            "snapshot_storage_kind": data.get("snapshot_storage_kind"),
            "snapshot_revision_id": data.get("snapshot_revision_id"),
            "revision_number": data.get("revision_number"),
            "source_claim_hash": data.get("source_claim_hash"),
        })
        return snapshot

    @staticmethod
    def extract(*, snapshot: Mapping[str, Any], workspace_id: int, claim_id: int,
                version_number: int, composite_snapshot_id: str) -> dict[str, Any]:
        try:
            return safe_ucs_output_references(
                snapshot, workspace_id=workspace_id, claim_id=claim_id,
                version_number=version_number, composite_snapshot_id=composite_snapshot_id,
            )
        except AnalysisValidationError:
            raise
        except Exception as exc:
            raise UCSAnalysisUnavailable("Canonical UCS output lineage could not be verified") from exc


class MarketEnvironmentAnalysisAdapter:
    """Resolve one pre-existing, exact Market Environment claim-context snapshot by identity."""

    @staticmethod
    def load_exact_claim_context(db, *, workspace_id: int, claim_id: int, version_number: int,
                                 context_snapshot_id: str) -> dict[str, Any]:
        from sqlalchemy import text
        row = db.execute(text("""
            SELECT id, workspace_id, claim_id, version_number, snapshot_version,
                   scope_period_start, scope_period_end, market_scope_code,
                   context_status, snapshot_hash, created_at
            FROM market_environment_claim_context_snapshots
            WHERE id=:snapshot_id AND workspace_id=:workspace_id
              AND claim_id=:claim_id AND version_number=:version_number
        """), {"snapshot_id": context_snapshot_id, "workspace_id": workspace_id,
              "claim_id": claim_id, "version_number": version_number}).mappings().first()
        if row is None:
            raise UCSAnalysisUnavailable("The exact Market Environment claim-context snapshot was not found for this case")
        data = dict(row)
        return {
            "snapshot_id": str(data["id"]),
            "output_id": str(data["id"]),
            "version": str(data["snapshot_version"]),
            "snapshot_version": int(data["snapshot_version"]),
            "snapshot_hash": str(data["snapshot_hash"]),
            "context_status": str(data["context_status"]),
            "market_scope_code": str(data["market_scope_code"]),
            "scope_period_start": str(data["scope_period_start"]) if data.get("scope_period_start") else None,
            "scope_period_end": str(data["scope_period_end"]) if data.get("scope_period_end") else None,
            "generated_at": data["created_at"].isoformat() if data.get("created_at") else None,
            "workspace_id": int(data["workspace_id"]),
            "claim_id": int(data["claim_id"]),
            "version_number": int(data["version_number"]),
        }

    @staticmethod
    def verify_reference(*, reference: Mapping[str, Any], canonical: Mapping[str, Any],
                         workspace_id: int, claim_id: int, version_number: int) -> None:
        if (int(canonical["workspace_id"]) != int(workspace_id)
            or int(canonical["claim_id"]) != int(claim_id)
            or int(canonical["version_number"]) != int(version_number)):
            raise AnalysisValidationError("Market Environment snapshot identity does not match the case")
        if str(reference.get("output_id")) != str(canonical["snapshot_id"]):
            raise AnalysisValidationError("Market Environment output ID does not match the exact canonical snapshot")
        if str(reference.get("output_version")) != str(canonical["version"]):
            raise AnalysisValidationError("Market Environment snapshot version does not match the exact canonical snapshot")
        for key, value in reference.get("reference_metadata", {}).items():
            if key not in canonical or canonical[key] != value:
                raise AnalysisValidationError("Market Environment lineage metadata must match the exact canonical snapshot")


__all__ = ["UCSAnalysisAdapter", "UCSAnalysisUnavailable", "MarketEnvironmentAnalysisAdapter"]
