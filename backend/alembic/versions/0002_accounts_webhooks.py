"""accounts (password_hash) + project webhooks"""
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None
from alembic import op
import sqlalchemy as sa


def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("password_hash", sa.String(), nullable=True))
    with op.batch_alter_table("projects") as b:
        b.add_column(sa.Column("webhook_url", sa.String(), nullable=True))
        b.add_column(sa.Column("webhook_secret", sa.String(), nullable=True))
        b.add_column(sa.Column("webhook_events", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    with op.batch_alter_table("projects") as b:
        b.drop_column("webhook_events")
        b.drop_column("webhook_secret")
        b.drop_column("webhook_url")
    with op.batch_alter_table("users") as b:
        b.drop_column("password_hash")
