from __future__ import annotations

"""Explicit referral event entry point; it does not open an investigation."""

from app.services.investigation_center_v2.services.intake_triage import IntakeTriageService


def receive_domain_referral(db, *, workspace_id: int, payload: dict, actor_id: str):
    return IntakeTriageService(db).create_referral(
        workspace_id=workspace_id,
        payload=payload,
        actor_id=actor_id,
    )
