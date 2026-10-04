from __future__ import annotations

from typing import Any

from sqlalchemy import text


class ProfileLoadError(RuntimeError):
    pass


def load_psc(db, *, workspace_id: int, psc_id: str) -> dict[str, Any]:
    row = db.execute(
        text("""
            SELECT psc_id, workspace_id, provider_id, provider_name, vendor,
                   system_name, environment, source_role, state,
                   scope_json, representation_json, authority_json, provenance_json
            FROM provider_source_contexts
            WHERE workspace_id=:workspace_id AND psc_id=:psc_id
        """),
        {"workspace_id": workspace_id, "psc_id": psc_id},
    ).mappings().first()
    if row is None:
        raise ProfileLoadError("Provider Source Context not found")
    return dict(row)


def load_profile(
    db,
    *,
    workspace_id: int,
    psc_id: str,
    report_family: str,
    profile_id: str | None = None,
) -> dict[str, Any]:
    if profile_id:
        row = db.execute(
            text("""
                SELECT * FROM provider_evidence_profiles
                WHERE workspace_id=:workspace_id
                  AND psc_id=:psc_id
                  AND profile_id=:profile_id
                  AND active=TRUE
            """),
            {
                "workspace_id": workspace_id,
                "psc_id": psc_id,
                "profile_id": profile_id,
            },
        ).mappings().first()
    else:
        row = db.execute(
            text("""
                SELECT * FROM provider_evidence_profiles
                WHERE workspace_id=:workspace_id
                  AND psc_id=:psc_id
                  AND report_family=:report_family
                  AND active=TRUE
                ORDER BY version DESC
                LIMIT 1
            """),
            {
                "workspace_id": workspace_id,
                "psc_id": psc_id,
                "report_family": report_family,
            },
        ).mappings().first()
    if row is None:
        raise ProfileLoadError(
            "No active Provider Evidence Profile found for the requested PSC/report family"
        )
    return dict(row)
