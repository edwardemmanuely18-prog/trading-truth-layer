from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.orm import deferred
from app.core.db import Base


class WorkspaceElevatedPermissionGrant(Base):
    """Separately governed verification/approval/publication/lock/export/administer grant."""
    __tablename__ = "workspace_elevated_permission_grants"
    __table_args__ = (
        CheckConstraint("domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')", name="ck_elevated_permission_domain"),
        CheckConstraint("action_key IN ('approve','verify','publish','lock','export','administer')", name="ck_elevated_permission_action"),
        CheckConstraint("status IN ('pending_approval','active','rejected','revoked','expired','suspended')", name="ck_elevated_permission_status"),
        Index("ix_elevated_grants_effective", "workspace_id", "assignment_id", "domain_key", "action_key", "status"),
    )

    id = Column(BigInteger, primary_key=True)
    grant_key = Column(String(64), nullable=False, unique=True)
    assignment_id = Column(BigInteger, ForeignKey("workspace_member_access_assignments.id", ondelete="RESTRICT"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    domain_key = Column(String(48), nullable=False)
    action_key = Column(String(24), nullable=False)
    scope_assignment_id = Column(BigInteger, ForeignKey("workspace_access_scope_assignments.id", ondelete="RESTRICT"), nullable=False)
    # Non-null only for the explicitly audited one-time founder bootstrap.
    # Ordinary member requests cannot supply or set this provenance field.
    founder_bootstrap_id = deferred(
        Column(BigInteger, ForeignKey("workspace_founder_bootstraps_v2.id", ondelete="RESTRICT"), nullable=True)
    )
    status = Column(String(20), nullable=False, default="pending_approval", server_default=text("'pending_approval'"))
    requested_by_user_id = Column(ForeignKey("users.id"), nullable=False)
    granted_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    approved_by_user_id = Column(ForeignKey("users.id"), nullable=True)
    decided_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_reason = Column(Text, nullable=True)
    reason = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    effective_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revocation_reason = Column(Text, nullable=True)
