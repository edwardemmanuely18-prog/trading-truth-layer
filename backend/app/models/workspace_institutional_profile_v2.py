from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)

from app.core.db import Base


class WorkspaceInstitutionalProfileV2(Base):
    """Workspace-scoped legal, organizational and brand profile."""

    __tablename__ = "workspace_institutional_profiles_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            name="uq_workspace_institutional_profiles_v2_workspace",
        ),
        CheckConstraint("version >= 1", name="ck_workspace_institutional_profiles_v2_version"),
        CheckConstraint(
            "primary_brand_color IS NULL OR primary_brand_color ~ '^#[0-9A-Fa-f]{6}$'",
            name="ck_workspace_institutional_profiles_v2_brand_color",
        ),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Legal identity. Registration data is optional for unincorporated or
    # internal workspaces and is not a tax or personal-identity record.
    legal_entity_name = Column(String(200), nullable=True)
    legal_entity_type = Column(String(80), nullable=True)
    registration_jurisdiction = Column(String(120), nullable=True)
    registration_authority = Column(String(160), nullable=True)
    registration_number = Column(String(120), nullable=True)
    incorporation_date = Column(Date, nullable=True)

    # Institutional classification and activity.
    institution_type = Column(String(100), nullable=True)
    industry_sector = Column(String(100), nullable=True)
    activity_description = Column(Text, nullable=True)

    # Brand presentation. Logo/file upload is intentionally not part of this batch.
    brand_name = Column(String(200), nullable=True)
    website_url = Column(String(320), nullable=True)
    tagline = Column(String(300), nullable=True)
    primary_brand_color = Column(String(7), nullable=True)

    version = Column(Integer, nullable=False, server_default=text("1"))
    updated_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
