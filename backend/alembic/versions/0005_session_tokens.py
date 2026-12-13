"""session_tokens table (dashboard sessions exchanged from API keys)"""
revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None
from alembic import op
import sqlalchemy as sa


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("session_tokens"):
        op.create_table(
            "session_tokens",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("role", sa.String(), nullable=False, server_default="member"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_unique_constraint("uq_session_hash", "session_tokens", ["token_hash"])
        op.create_index("ix_session_hash", "session_tokens", ["token_hash"])
        op.create_index("ix_session_project", "session_tokens", ["project_id"])


def downgrade():
    op.drop_table("session_tokens")
