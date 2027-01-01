"""Add product-wide workspace Public Trust & Verification preferences.

Revision ID: 7f4a1c9d2e61
Revises: 6088acb85a1c
"""
from alembic import op
import sqlalchemy as sa


revision = "7f4a1c9d2e61"
down_revision = "6088acb85a1c"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workspace_public_trust_preferences_v2",
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("public_profile_publication", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("public_reports_and_certificates", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("registered_recipient_file_distribution", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("public_artifact_verification", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("version >= 0", name="ck_workspace_ptl_preferences_version_nonnegative"),
    )
    op.execute("ALTER TABLE workspace_public_trust_preferences_v2 ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY workspace_ptl_preferences_select
        ON workspace_public_trust_preferences_v2
        FOR SELECT TO ttl_app_runtime
        USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    """)
    op.execute("""
        CREATE POLICY workspace_ptl_preferences_insert
        ON workspace_public_trust_preferences_v2
        FOR INSERT TO ttl_app_runtime
        WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    """)
    op.execute("""
        CREATE POLICY workspace_ptl_preferences_update
        ON workspace_public_trust_preferences_v2
        FOR UPDATE TO ttl_app_runtime
        USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
        WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    """)
    op.execute("GRANT SELECT, INSERT, UPDATE ON workspace_public_trust_preferences_v2 TO ttl_app_runtime")


def downgrade():
    op.drop_table("workspace_public_trust_preferences_v2")
