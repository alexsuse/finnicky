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
    # Native DROP COLUMN (SQLite 3.35+): a batch rebuild would be blocked by referencing
    # import_run_files rows and would drop the unnamed status CHECK constraint.
    op.execute("ALTER TABLE source_documents DROP COLUMN retry_adapter_version")
