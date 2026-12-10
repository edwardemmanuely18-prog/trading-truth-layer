from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.core.db import Base


class UCSClaimGovernanceRecord(Base):
    """Persistent V2 governance record for one canonical claim version."""

    __tablename__ = "ucs_claim_governance_records"

    id = Column(Integer, primary_key=True, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    claim_id = Column(Integer, nullable=False, index=True)
    version_number = Column(Integer, nullable=False, index=True)
    record_type = Column(String(32), nullable=False, index=True)
    status = Column(String(64), nullable=False, index=True)
    actor_id = Column(String(128), nullable=True, index=True)
    title = Column(String(255), nullable=True)
    summary = Column(Text, nullable=False, default="")
    reason = Column(Text, nullable=True)
    outcome = Column(Text, nullable=True)
    parent_record_id = Column(Integer, nullable=True, index=True)
    payload_json = Column(Text, nullable=False, default="{}")
    record_hash = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_ucs_claim_governance_claim_version_type",
            "workspace_id", "claim_id", "version_number", "record_type",
        ),
    )

    @staticmethod
    def compute_hash(*, record_type: str, status: str, workspace_id: int,
                     claim_id: int, version_number: int, actor_id: str | None,
                     title: str | None, summary: str, reason: str | None,
                     outcome: str | None, parent_record_id: int | None,
                     payload: dict) -> str:
        canonical = {
            "record_type": record_type, "status": status,
            "workspace_id": workspace_id, "claim_id": claim_id,
            "version_number": version_number, "actor_id": actor_id,
            "title": title, "summary": summary, "reason": reason,
            "outcome": outcome, "parent_record_id": parent_record_id,
            "payload": payload,
        }
        encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
