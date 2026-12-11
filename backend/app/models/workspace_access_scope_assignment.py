from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, func, text
from app.core.db import Base


class WorkspaceAccessScopeAssignment(Base):
    """Resource boundary attached to a member access assignment."""
    __tablename__ = "workspace_access_scope_assignments"
    __table_args__ = (
        CheckConstraint("scope_kind IN ('workspace','institution','fund','strategy','account','claim','investigation','record')", name="ck_access_scope_kind"),
        CheckConstraint("scope_kind = 'workspace' OR (resource_kind IS NOT NULL AND resource_id IS NOT NULL)", name="ck_access_scope_resource_required"),
        CheckConstraint("domain_key IS NULL OR domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')", name="ck_access_scope_domain_key"),
        CheckConstraint("expires_at IS NULL OR effective_at IS NULL OR expires_at > effective_at", name="ck_access_scope_dates"),
        Index("ix_access_scope_assignment_domain", "assignment_id", "domain_key"),
        Index("ix_access_scope_resource", "workspace_id", "scope_kind", "resource_kind", "resource_id"),
    )

    id = Column(BigInteger, primary_key=True)
    scope_key = Column(String(64), nullable=False, unique=True)
    assignment_id = Column(BigInteger, ForeignKey("workspace_member_access_assignments.id", ondelete="RESTRICT"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    scope_kind = Column(String(24), nullable=False, default="workspace", server_default=text("'workspace'"))
    resource_kind = Column(String(48), nullable=True)
    resource_id = Column(String(128), nullable=True)
    domain_key = Column(String(48), nullable=True)
    effective_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
