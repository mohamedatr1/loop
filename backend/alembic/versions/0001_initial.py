"""initial schema — tables created from models metadata (additive baseline)"""
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None
from alembic import op
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.db import Base
from app import models  # noqa


def upgrade():
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind())
