from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from .assurance import assess
from .canonicalizer import canonicalize_row
from .parser import parse_bytes
from .profile_loader import load_profile, load_psc
from .registry_bridge import RegistryBridgeError, register_canonical_rows


class ImportCenterError(RuntimeError):
    pass


MAX_BYTES = int(os.getenv("TTL_IMPORT_MAX_BYTES", "26214400"))
ALLOWED_EXTENSIONS = {".csv", ".tsv", ".json", ".txt"}


def _utc() -> datetime:
    return datetime.now(timezone.utc)


class ImportCenterService:
    """Bounded connected Import Center; not a generic document repository."""

    VERSION = "2.0"

    def __init__(self, db) -> None:
        self.db = db

    def acquire(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        report_family: str,
        filename: str,
        content_type: str | None,
        data: bytes,
        profile_id: str | None = None,
        claim_id: int | None = None,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        if len(data) > MAX_BYTES:
            raise ImportCenterError(
                f"Artifact exceeds TTL_IMPORT_MAX_BYTES ({MAX_BYTES} bytes)."
            )

        safe_name = Path(filename).name
        extension = Path(safe_name).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise ImportCenterError(
                "Controlled Import Center currently accepts CSV/TSV/JSON/TXT only in V2 P1."
            )

        psc = load_psc(self.db, workspace_id=workspace_id, psc_id=psc_id)
        profile = load_profile(
            self.db,
            workspace_id=workspace_id,
            psc_id=psc_id,
            report_family=report_family,
            profile_id=profile_id,
        )

        sha256 = hashlib.sha256(data).hexdigest()
        artifact_id = f"artifact:{uuid4()}"
        root = Path(os.getenv("TTL_IMPORT_ARTIFACT_DIR", "data/import-artifacts"))
        storage_dir = root / str(workspace_id) / sha256[:2]
        storage_dir.mkdir(parents=True, exist_ok=True)
        storage_path = storage_dir / f"{artifact_id.replace(':', '_')}{extension}"
        storage_path.write_bytes(data)
        now = _utc()

        try:
            self.db.execute(
                text("""
                    INSERT INTO ttl_import_artifacts_v2
                    (artifact_id, workspace_id, psc_id, profile_id, claim_id,
                     report_family, filename, content_type, byte_size, sha256,
                     storage_path, state, created_by, created_at, updated_at,
                     source_metadata_json)
                    VALUES
                    (:id, :workspace_id, :psc_id, :profile_id, :claim_id,
                     :report_family, :filename, :content_type, :size, :sha256,
                     :storage_path, 'FROZEN', :actor, :created_at, :created_at,
                     :source_metadata)
                """),
                {
                    "id": artifact_id,
                    "workspace_id": workspace_id,
                    "psc_id": psc_id,
                    "profile_id": profile["profile_id"],
                    "claim_id": claim_id,
                    "report_family": report_family,
                    "filename": safe_name,
                    "content_type": content_type or "application/octet-stream",
                    "size": len(data),
                    "sha256": sha256,
                    "storage_path": str(storage_path),
                    "actor": actor_id,
                    "created_at": now,
                    "source_metadata": json.dumps(
                        {
                            "provider": psc["provider_name"],
                            "system": psc["system_name"],
                            "report_family": report_family,
                        }
                    ),
                },
            )
            headers, rows, parse_meta = parse_bytes(
                filename=safe_name,
                content_type=content_type or "",
                data=data,
            )
            self.db.execute(
                text("""
                    UPDATE ttl_import_artifacts_v2
                    SET state='EXTRACTED', parsing_json=:parsing, updated_at=:now
                    WHERE artifact_id=:id
                """),
                {
                    "id": artifact_id,
                    "parsing": json.dumps(
                        {**parse_meta, "headers": headers, "row_count": len(rows)}
                    ),
                    "now": now,
                },
            )
        except Exception as exc:
            self.db.rollback()
            try:
                storage_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise ImportCenterError(f"Artifact acquisition/parsing failed: {exc}") from exc

        coverage_rules = profile.get("coverage_rules_json") or {}
        context_match = "MATCH"
        context_reasons: list[str] = []
        declared_provider = (
            coverage_rules.get("provider_id")
            if isinstance(coverage_rules, Mapping)
            else None
        )
        if declared_provider and str(declared_provider) != str(psc["provider_id"]):
            context_match = "MISMATCH"
            context_reasons.append("Profile provider_id does not match PSC provider_id.")

        assurance = assess(
            sha256=sha256,
            filename=safe_name,
            content_type=content_type or "",
            headers=headers,
            profile=profile,
            context_match=context_match,
        )
        self.db.execute(
            text("""
                UPDATE ttl_import_artifacts_v2
                SET state='ASSURED', integrity_json=:integrity,
                    context_match_json=:context_match,
                    authenticity_posture=:authenticity,
                    updated_at=:now
                WHERE artifact_id=:id
            """),
            {
                "id": artifact_id,
                "integrity": json.dumps(
                    {
                        "cryptographic_integrity": assurance.cryptographic_integrity,
                        "trusted_reference_comparison": assurance.trusted_reference_comparison,
                        "provider_fingerprint": assurance.provider_fingerprint,
                        "semantic_consistency": assurance.semantic_consistency,
                        "limitations": list(assurance.limitations),
                    }
                ),
                "context_match": json.dumps(
                    {"state": context_match, "reasons": context_reasons}
                ),
                "authenticity": assurance.authenticity_posture,
                "now": _utc(),
            },
        )

        canonical_rows = [
            canonicalize_row(
                row=row,
                row_index=index,
                artifact_id=artifact_id,
                workspace_id=workspace_id,
                psc=psc,
                profile=profile,
            )
            for index, row in enumerate(rows, start=1)
        ]
        self.db.execute(
            text("""
                UPDATE ttl_import_artifacts_v2
                SET state='CANONICALIZED', canonicalization_json=:canonicalization,
                    updated_at=:now
                WHERE artifact_id=:id
            """),
            {
                "id": artifact_id,
                "canonicalization": json.dumps(
                    {
                        "row_count": len(canonical_rows),
                        "canonicalizer_version": self.VERSION,
                        "profile_driven": True,
                        "limitations": list(assurance.limitations),
                    }
                ),
                "now": _utc(),
            },
        )

        try:
            registry_result = register_canonical_rows(
                self.db,
                workspace_id=workspace_id,
                artifact_id=artifact_id,
                psc=psc,
                profile=profile,
                rows=canonical_rows,
            )
        except RegistryBridgeError as exc:
            self.db.execute(
                text("""
                    UPDATE ttl_import_artifacts_v2
                    SET state='REGISTRATION_FAILED',
                        registry_json=:registry, updated_at=:now
                    WHERE artifact_id=:id
                """),
                {
                    "id": artifact_id,
                    "registry": json.dumps({"error": str(exc)}),
                    "now": _utc(),
                },
            )
            self.db.commit()
            raise ImportCenterError(str(exc)) from exc
        except Exception as exc:
            self.db.rollback()
            raise ImportCenterError(f"Evidence Registry registration failed: {exc}") from exc

        self.db.execute(
            text("""
                UPDATE ttl_import_artifacts_v2
                SET state='REGISTERED', registry_json=:registry, updated_at=:now
                WHERE artifact_id=:id
            """),
            {
                "id": artifact_id,
                "registry": json.dumps(registry_result),
                "now": _utc(),
            },
        )
        self.db.execute(
            text("""
                INSERT INTO ttl_import_events_v2
                (event_id, workspace_id, artifact_id, event_type,
                 payload_json, actor_id, occurred_at)
                VALUES
                (:event_id, :workspace_id, :artifact_id, 'REGISTERED',
                 :payload, :actor_id, :occurred_at)
            """),
            {
                "event_id": f"import-event:{uuid4()}",
                "workspace_id": workspace_id,
                "artifact_id": artifact_id,
                "payload": json.dumps(
                    {
                        "state": "REGISTERED",
                        "registry": registry_result,
                        "authenticity_posture": assurance.authenticity_posture,
                    }
                ),
                "actor_id": actor_id,
                "occurred_at": _utc(),
            },
        )
        self.db.commit()
        return self.get(workspace_id=workspace_id, artifact_id=artifact_id)

    def get(self, *, workspace_id: int, artifact_id: str) -> dict[str, Any]:
        row = self.db.execute(
            text(
                "SELECT * FROM ttl_import_artifacts_v2 "
                "WHERE workspace_id=:workspace_id AND artifact_id=:artifact_id"
            ),
            {"workspace_id": workspace_id, "artifact_id": artifact_id},
        ).mappings().first()
        if row is None:
            raise KeyError("Imported artifact not found")
        return dict(row)

    def list(self, *, workspace_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.execute(
            text(
                "SELECT * FROM ttl_import_artifacts_v2 "
                "WHERE workspace_id=:workspace_id "
                "ORDER BY created_at DESC LIMIT :limit"
            ),
            {"workspace_id": workspace_id, "limit": max(1, min(limit, 200))},
        ).mappings().all()
        return [dict(row) for row in rows]
