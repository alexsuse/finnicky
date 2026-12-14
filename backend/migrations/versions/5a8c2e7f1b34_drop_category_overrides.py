"""Drop legacy per-transaction category overrides (CAT-02).

0d7e3b5a9c21 already converted them into merchant rules; app code no longer reads them.
Downgrade recreates an empty table: merchant rules stay the source of categories.
"""

import sqlalchemy as sa
from alembic import op

revision = "5a8c2e7f1b34"
down_revision = "0d7e3b5a9c21"


def upgrade() -> None:
    op.drop_table("category_overrides")


def downgrade() -> None:
    op.create_table(
        "category_overrides",
        sa.Column("transaction_id", sa.String(), nullable=False),
        sa.Column("category_id", sa.String(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"]),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"]),
        sa.PrimaryKeyConstraint("transaction_id"),
    )
