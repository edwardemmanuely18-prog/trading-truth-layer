"""Canonical user-to-workspace membership relationship.

``role`` remains as a legacy compatibility column during migration. V2
permission decisions must use explicit access assignments and Authorization
V2 policy evaluation instead of this field.
"""
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.core.db import Base


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "user_id",
            name="uq_workspace_membership_workspace_user",
        ),
        CheckConstraint(
            "membership_status IN ('active','suspended','revoked')",
            name="ck_workspace_membership_v2_status",
        ),
        CheckConstraint("membership_version >= 1", name="ck_workspace_membership_v2_version"),
    )

    id = Column(Integer, primary_key=True, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # Compatibility only. Replaced as the authorization source by V2 grants.
    role = Column(String, nullable=False, default="member", index=True)

    membership_status = Column(
        String(24), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    organizational_designation = Column(String(160), nullable=True)
    department = Column(String(120), nullable=True)
    membership_description = Column(Text, nullable=True)

    activated_at = Column(DateTime(timezone=True), nullable=True)
    suspended_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    status_reason = Column(Text, nullable=True)

    membership_version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    # Legacy creation time may be unknowable if no accepted-invite/audit event
    # exists. Keep NULL rather than misrepresenting migration time as creation.
    created_at = Column(DateTime(timezone=True), nullable=True, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=True,
        server_default=func.now(),
        onupdate=func.now(),
    )

    workspace = relationship("Workspace")
    user = relationship("User", foreign_keys=[user_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    updated_by = relationship("User", foreign_keys=[updated_by_user_id])
