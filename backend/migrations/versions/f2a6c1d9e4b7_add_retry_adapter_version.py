"""Record the newest adapter that re-parsed a document without replacing its draft."""

import sqlalchemy as sa
from alembic import op

revision = "f2a6c1d9e4b7"
down_revision = "e5b3a8cd1720"


def upgrade() -> None:
    op.add_column(
        "source_documents", sa.Column("retry_adapter_version", sa.String(), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table("source_documents") as batch:
        batch.drop_column("retry_adapter_version")
