"""Add an explicit virtual label to cards."""

import sqlalchemy as sa
from alembic import op

revision = "e5b3a8cd1720"
down_revision = "c9d4e7a1b2f3"


def upgrade() -> None:
    op.add_column(
        "cards", sa.Column("is_virtual", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("cards", "is_virtual")
