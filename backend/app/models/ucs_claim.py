from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.core.db import Base


class UCSClaim(Base):
    """
    Durable persistence boundary for canonical UCS V2 claims.

    This model is intentionally independent from the legacy ClaimSchema.
    The complete canonical V2 claim definition is retained in canonical_json,
    while selected identity/lifecycle fields are indexed as first-class
    relational columns.
    """

    __tablename__ = "ucs_claims"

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

    claim_type = Column(
        String(64),
        nullable=False,
        index=True,
    )

    name = Column(
        String(255),
        nullable=False,
    )

    layer = Column(
        String(64),
        nullable=False,
    )

    pillar_number = Column(
        Integer,
        nullable=False,
        index=True,
    )

    version_number = Column(
        Integer,
        nullable=False,
        default=1,
    )

    root_claim_id = Column(
        BigInteger,
        nullable=True,
        index=True,
    )

    parent_claim_id = Column(
        BigInteger,
        nullable=True,
        index=True,
    )

    version_relationship = Column(
        String(32),
        nullable=False,
        default="ROOT",
    )

    lifecycle = Column(
        String(32),
        nullable=False,
        default="DRAFT",
        index=True,
    )

    visibility = Column(
        String(32),
        nullable=False,
        default="PRIVATE",
    )

    mutable = Column(
        Boolean,
        nullable=False,
        default=True,
    )

    terminal = Column(
        Boolean,
        nullable=False,
        default=False,
    )

    purpose = Column(
        Text,
        nullable=True,
    )

    institutional_question = Column(
        Text,
        nullable=True,
    )

    claim_hash = Column(
        String(128),
        nullable=True,
        index=True,
    )

    canonical_json = Column(
        JSONB,
        nullable=False,
    )

    authoring_contract_json = Column(
        JSONB,
        nullable=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    verified_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    published_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    locked_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_by = Column(
        String(255),
        nullable=True,
    )

    verified_by = Column(
        String(255),
        nullable=True,
    )

    published_by = Column(
        String(255),
        nullable=True,
    )

    locked_by = Column(
        String(255),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_ucs_claims_workspace_id_id",
        ),
    )