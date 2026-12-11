from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, func
from app.core.db import Base


class WorkspaceAccessReview(Base):
    """Auditable periodic or event-triggered member access review."""
    __tablename__ = "workspace_access_reviews"
    __table_args__ = (
        CheckConstraint(
            "review_status IN ('pending','in_review','completed','overdue','cancelled')",
            name="ck_access_review_status",
        ),
        Index("ix_access_reviews_workspace_status", "workspace_id", "review_status", "due_at"),
        Index("ix_access_reviews_membership", "membership_id"),
        Index("ix_access_reviews_assignment", "assignment_id"),
    )

    id = Column(BigInteger, primary_key=True)
    review_key = Column(String(64), nullable=False, unique=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    membership_id = Column(Integer, ForeignKey("workspace_memberships.id", ondelete="RESTRICT"), nullable=True)
    assignment_id = Column(BigInteger, ForeignKey("workspace_member_access_assignments.id", ondelete="RESTRICT"), nullable=True)
    review_status = Column(String(24), nullable=False)
    outcome = Column(String(24), nullable=True)
    reviewer_user_id = Column(ForeignKey("users.id"), nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_reason = Column(Text, nullable=True)
    remediation_notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
