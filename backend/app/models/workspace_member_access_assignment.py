from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from app.core.db import Base


class WorkspaceMemberAccessAssignment(Base):
    """Versioned profile/individual access assignment for a member or invite."""
    __tablename__ = "workspace_member_access_assignments"
    __table_args__ = (
        CheckConstraint("(membership_id IS NOT NULL) <> (invitation_id IS NOT NULL)", name="ck_access_assignment_one_subject"),
        CheckConstraint("assignment_version >= 1", name="ck_access_assignment_version"),
        CheckConstraint("assignment_source IN ('profile','manual')", name="ck_access_assignment_source"),
        CheckConstraint("status IN ('proposed','pending','active','suspended','revoked','expired')", name="ck_access_assignment_status"),
        CheckConstraint("expires_at IS NULL OR starts_at IS NULL OR expires_at > starts_at", name="ck_access_assignment_dates"),
        CheckConstraint("baseline_code IS NULL OR baseline_code IN ('workspace_owner_v1', 'workspace_owner_v2', 'customer_pre_subscription_v2')", name="ck_access_assignment_baseline_code"),
        UniqueConstraint("assignment_key", name="uq_member_access_assignment_key"),
        Index("ix_access_assignments_workspace_status", "workspace_id", "status"),
        Index("ix_access_assignments_membership", "membership_id"),
        Index("ix_access_assignments_invitation", "invitation_id"),
        Index(
            "uq_access_assignment_active_membership",
            "membership_id",
            unique=True,
            postgresql_where=text("membership_id IS NOT NULL AND status = 'active'"),
            sqlite_where=text("membership_id IS NOT NULL AND status = 'active'"),
        ),
    )

    id = Column(BigInteger, primary_key=True)
    assignment_key = Column(String(64), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    membership_id = Column(Integer, ForeignKey("workspace_memberships.id", ondelete="RESTRICT"), nullable=True)
    invitation_id = Column(Integer, ForeignKey("workspace_invites.id", ondelete="RESTRICT"), nullable=True)
    profile_version_id = Column(BigInteger, ForeignKey("workspace_access_profile_versions.id", ondelete="RESTRICT"), nullable=True)
    assignment_version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    baseline_code = Column(String(48), nullable=True)
    assignment_source = Column(String(16), nullable=False, default="profile", server_default=text("'profile'"))
    status = Column(String(16), nullable=False, default="proposed", server_default=text("'proposed'"))
    starts_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_by_user_id = Column(ForeignKey("users.id"), nullable=False)
    approved_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
