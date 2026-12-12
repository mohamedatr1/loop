"""evaluation schedules + project quota + user oidc_sub"""
revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None
from alembic import op
import sqlalchemy as sa


def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("oidc_sub", sa.String(), nullable=True))
    op.create_index("ix_users_oidc_sub", "users", ["oidc_sub"])
    with op.batch_alter_table("projects") as b:
        b.add_column(sa.Column("monthly_quota", sa.Integer(), nullable=True))
    op.create_table(
        "evaluation_schedules",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("dataset_version_id", sa.String(), sa.ForeignKey("dataset_versions.id"), nullable=True),
        sa.Column("execution_ids", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("evaluators", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_run_id", sa.String(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_index("ix_eval_sched_project", "evaluation_schedules", ["project_id"])


def downgrade():
    op.drop_table("evaluation_schedules")
    with op.batch_alter_table("projects") as b:
        b.drop_column("monthly_quota")
    op.drop_index("ix_users_oidc_sub", table_name="users")
    with op.batch_alter_table("users") as b:
        b.drop_column("oidc_sub")
