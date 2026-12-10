"""Append-only evidence of a user's explicit public-document acceptance."""
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)

from app.core.db import Base


class UserDocumentAcceptance(Base):
    __tablename__ = "user_document_acceptances"
    __table_args__ = (
        CheckConstraint(
            "document_key IN ('terms_of_service', 'privacy_notice', 'risk_disclosure', 'refund_policy')",
            name="ck_user_document_acceptances_document_key",
        ),
        CheckConstraint(
            "acceptance_type IN ('AGREEMENT', 'ACKNOWLEDGEMENT')",
            name="ck_user_document_acceptances_acceptance_type",
        ),
        CheckConstraint(
            "acceptance_context IN ('registration', 'in_app_reacceptance')",
            name="ck_user_document_acceptances_acceptance_context",
        ),
        CheckConstraint(
            "length(content_sha256) = 64 AND content_sha256 = lower(content_sha256)",
            name="ck_user_document_acceptances_content_sha256",
        ),
        CheckConstraint(
            "length(trim(document_version)) > 0",
            name="ck_user_document_acceptances_document_version",
        ),
        CheckConstraint(
            "length(trim(acceptance_statement_key)) > 0",
            name="ck_user_document_acceptances_statement_key",
        ),
        UniqueConstraint(
            "user_id",
            "document_key",
            "document_version",
            "locale",
            "acceptance_context",
            name="uq_user_document_acceptances_user_document_context",
        ),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    document_key = Column(String(80), nullable=False)
    document_version = Column(String(32), nullable=False)
    content_sha256 = Column(String(64), nullable=False)
    acceptance_type = Column(String(24), nullable=False)
    acceptance_context = Column(String(40), nullable=False)
    acceptance_statement_key = Column(String(120), nullable=False)
    locale = Column(String(12), nullable=False, server_default="en")
    accepted_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
