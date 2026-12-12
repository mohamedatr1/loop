"""oidc_states + password_reset_tokens tables"""
revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None
from alembic import op
import sqlalchemy as sa


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("oidc_states"):
        op.create_table(
            "oidc_states",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("state_hash", sa.String(), nullable=False),
            sa.Column("nonce", sa.String(), nullable=False),
            sa.Column("code_verifier", sa.String(), nullable=False),
            sa.Column("redirect_uri", sa.String(), nullable=False),
            sa.Column("issuer", sa.String(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_unique_constraint("uq_oidc_state_hash", "oidc_states", ["state_hash"])
        op.create_index("ix_oidc_states_state_hash", "oidc_states", ["state_hash"])
        op.create_index("ix_oidc_states_expires", "oidc_states", ["expires_at"])
    if not insp.has_table("password_reset_tokens"):
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_pwreset_user", "password_reset_tokens", ["user_id"])
        op.create_unique_constraint("uq_pwreset_hash", "password_reset_tokens", ["token_hash"])
        op.create_index("ix_pwreset_hash", "password_reset_tokens", ["token_hash"])


def downgrade():
    op.drop_table("password_reset_tokens")
    op.drop_table("oidc_states")
