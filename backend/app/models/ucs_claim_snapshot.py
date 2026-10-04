from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.core.db import Base


class UCSClaimSnapshot(Base):
    """
    Durable materialized state for one exact UCS V2 claim version.

    ``bundle_json`` remains the canonical Plane-B snapshot.  The dedicated
    ``trust_projection_json`` column is a small read-optimized projection for
    Trust Intelligence cross-pillar synthesis so TI never has to decompress and
    parse the full canonical snapshot bundle for the 11 lower pillars.
    """

    __tablename__ = "ucs_claim_snapshots"

    id = Column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
        index=True,
    )

    workspace_id = Column(
        Integer,
        nullable=False,
        index=True,
    )

    claim_id = Column(
        BigInteger,
        nullable=False,
        index=True,
    )

    version_number = Column(
        Integer,
        nullable=False,
    )

    composite_snapshot_id = Column(
        String(255),
        nullable=False,
        index=True,
    )

    evidence_snapshot_id = Column(
        String(255),
        nullable=True,
    )

    performance_snapshot_id = Column(
        String(255),
        nullable=True,
    )

    verification_snapshot_id = Column(
        String(255),
        nullable=True,
    )

    generated_at = Column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    trust_projection_json = Column(
        JSONB,
        nullable=True,
    )

    bundle_json = Column(
        JSONB,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "claim_id",
            "version_number",
            name="uq_ucs_claim_snapshots_workspace_claim_version",
        ),
    )
