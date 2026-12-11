from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, String, Text, func, text
from app.core.db import Base


class WorkspaceAccessProfile(Base):
    """Reusable system or workspace-specific access-profile identity."""
    __tablename__ = "workspace_access_profiles"
    __table_args__ = (
        CheckConstraint("profile_type IN ('system','custom')", name="ck_access_profile_type"),
        CheckConstraint("(profile_type = 'system' AND workspace_id IS NULL) OR (profile_type = 'custom' AND workspace_id IS NOT NULL)", name="ck_access_profile_scope"),
        CheckConstraint("status IN ('active','archived')", name="ck_access_profile_status"),
        Index(
            "uq_access_profile_system_code",
            "profile_code",
            unique=True,
            postgresql_where=text("profile_type = 'system'"),
            sqlite_where=text("profile_type = 'system'"),
        ),
        Index(
            "uq_access_profile_workspace_code",
            "workspace_id",
            "profile_code",
            unique=True,
            postgresql_where=text("profile_type = 'custom'"),
            sqlite_where=text("profile_type = 'custom'"),
        ),
        Index("ix_access_profiles_workspace_status", "workspace_id", "status"),
        Index("ix_access_profiles_type_status", "profile_type", "status"),
    )

    id = Column(BigInteger, primary_key=True)
    profile_key = Column(String(64), nullable=False, unique=True)
    workspace_id = Column(ForeignKey("workspaces.id"), nullable=True)
    profile_type = Column(String(16), nullable=False)  # system | custom
    profile_code = Column(String(64), nullable=False)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="active", server_default=text("'active'"))
    created_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Batch 3 lifecycle metadata added by 002_roles_v2_schema.sql.
    # These columns must be mapped in the ORM because the Roles V2 service
    # serializes and updates profile archival state.
    archived_at = Column(DateTime(timezone=True), nullable=True)
    archived_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    archive_reason = Column(Text, nullable=True)
