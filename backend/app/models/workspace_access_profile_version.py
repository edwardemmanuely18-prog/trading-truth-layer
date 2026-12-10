from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, func, text, UniqueConstraint
from app.core.db import Base


class WorkspaceAccessProfileVersion(Base):
    """Immutable, addressable version of an access profile."""
    __tablename__ = "workspace_access_profile_versions"
    __table_args__ = (
        UniqueConstraint("profile_id", "version_number", name="uq_access_profile_version_number"),
        CheckConstraint("version_number >= 1", name="ck_access_profile_version_number"),
        CheckConstraint("status IN ('draft','published','retired')", name="ck_access_profile_version_status"),
        Index("ix_access_profile_versions_profile_status", "profile_id", "status"),
    )

    id = Column(BigInteger, primary_key=True)
    version_key = Column(String(64), nullable=False, unique=True)
    profile_id = Column(BigInteger, ForeignKey("workspace_access_profiles.id", ondelete="RESTRICT"), nullable=False)
    version_number = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="draft", server_default=text("'draft'"))
    change_reason = Column(Text, nullable=True)
    content_hash = Column(String(64), nullable=True)
    created_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    approved_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    published_at = Column(DateTime(timezone=True), nullable=True)

    # Batch 3 lifecycle metadata added by 002_roles_v2_schema.sql.
    # Keep publication and approval actors distinct: approval provenance is
    # not a substitute for the user who actually published a version.
    published_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    retired_at = Column(DateTime(timezone=True), nullable=True)
    retired_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    retired_reason = Column(Text, nullable=True)
