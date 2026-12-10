"""Immutable, workspace-scoped provenance for the one-time founder bootstrap."""
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.db import Base


class WorkspaceFounderBootstrap(Base):
    __tablename__ = "workspace_founder_bootstraps_v2"
    __table_args__ = (
        # Exactly one bootstrap record per workspace. This constraint is the
        # concurrency-safe one-time guard; application checks are not enough.
        UniqueConstraint("workspace_id", name="uq_founder_bootstrap_workspace_v2"),
        CheckConstraint("assignment_version >= 1", name="ck_founder_bootstrap_assignment_version_v2"),
        CheckConstraint("permission_manifest_sha256 ~ '^[0-9a-f]{64}$'", name="ck_founder_bootstrap_manifest_sha256_v2"),
        CheckConstraint("length(btrim(reason)) >= 10", name="ck_founder_bootstrap_reason_v2"),
        CheckConstraint("length(bootstrap_key) = 64", name="ck_founder_bootstrap_key_v2"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    bootstrap_key = Column(String(64), nullable=False, unique=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    membership_id = Column(Integer, ForeignKey("workspace_memberships.id", ondelete="RESTRICT"), nullable=False)
    founder_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    assignment_id = Column(BigInteger, ForeignKey("workspace_member_access_assignments.id", ondelete="RESTRICT"), nullable=False)
    assignment_version = Column(Integer, nullable=False)
    permission_manifest_json = Column(Text, nullable=False)
    permission_manifest_sha256 = Column(String(64), nullable=False)
    reason = Column(Text, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
