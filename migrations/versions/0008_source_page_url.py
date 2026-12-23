"""Keep the provider's canonical track page across searches and restarts."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("songs", sa.Column("source_page_url", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("songs", "source_page_url")
