from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from app.core.db import Base


class WorkspaceDomainAccessGrant(Base):
    """Explicit member base-access grant for one domain and one scope."""
    __tablename__ = "workspace_domain_access_grants"
    __table_args__ = (
        CheckConstraint("domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')", name="ck_domain_access_grant_domain"),
        CheckConstraint("access_level IN ('no_access','read_only','operating')", name="ck_domain_access_grant_level"),
        CheckConstraint("grant_source IN ('profile','override','manual')", name="ck_domain_access_grant_source"),
        CheckConstraint("status IN ('active','revoked','expired','suspended')", name="ck_domain_access_grant_status"),
        UniqueConstraint("assignment_id", "domain_key", "scope_assignment_id", name="uq_assignment_domain_scope"),
        Index("ix_domain_access_grants_effective", "workspace_id", "assignment_id", "domain_key", "status"),
    )

    id = Column(BigInteger, primary_key=True)
    grant_key = Column(String(64), nullable=False, unique=True)
    assignment_id = Column(BigInteger, ForeignKey("workspace_member_access_assignments.id", ondelete="RESTRICT"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    domain_key = Column(String(48), nullable=False)
    access_level = Column(String(16), nullable=False)
    grant_source = Column(String(16), nullable=False, default="profile", server_default=text("'profile'"))
    profile_domain_grant_id = Column(BigInteger, ForeignKey("workspace_access_profile_domain_grants.id", ondelete="RESTRICT"), nullable=True)
    scope_assignment_id = Column(BigInteger, ForeignKey("workspace_access_scope_assignments.id", ondelete="RESTRICT"), nullable=False)
    status = Column(String(16), nullable=False, default="active", server_default=text("'active'"))
    reason = Column(Text, nullable=True)
    issued_by_user_id = Column(ForeignKey("users.id"), nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
