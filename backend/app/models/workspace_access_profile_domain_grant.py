from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from app.core.db import Base


class WorkspaceAccessProfileDomainGrant(Base):
    """Base access level for one TTL domain in a specific profile version."""
    __tablename__ = "workspace_access_profile_domain_grants"
    __table_args__ = (
        UniqueConstraint("profile_version_id", "domain_key", name="uq_profile_version_domain"),
        CheckConstraint("domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')", name="ck_profile_domain_key"),
        CheckConstraint("access_level IN ('no_access','read_only','operating')", name="ck_profile_domain_access_level"),
        Index("ix_profile_domain_grants_domain", "domain_key"),
    )

    id = Column(BigInteger, primary_key=True)
    profile_version_id = Column(BigInteger, ForeignKey("workspace_access_profile_versions.id", ondelete="RESTRICT"), nullable=False)
    domain_key = Column(String(48), nullable=False)
    access_level = Column(String(16), nullable=False, default="no_access", server_default=text("'no_access'"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
