"""Add merchant keys and merchant-wide category rules (FND-02).

Existing per-transaction category overrides become merchant rules: for each merchant the
newest override wins, and every transaction of that merchant takes its category. The
legacy category_overrides table is kept until CAT-02 stops reading it.
"""

import logging
import unicodedata
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0d7e3b5a9c21"
down_revision = "f2a6c1d9e4b7"

log = logging.getLogger("alembic.runtime.migration")


def _merchant_key(description: str) -> str:
    # Frozen copy of app.finance.merchants.merchant_key, version 1.
    decomposed = unicodedata.normalize("NFKD", description)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_accents.casefold().split())


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("transactions", sa.Column("merchant_key", sa.String(), nullable=True))

    rows = bind.execute(sa.text("SELECT id, description FROM transactions")).all()
    for tx_id, description in rows:
        bind.execute(
            sa.text("UPDATE transactions SET merchant_key = :key WHERE id = :id"),
            {"key": _merchant_key(description), "id": tx_id},
        )

    # Nullable at the SQLite level on purpose: making it NOT NULL needs a table rebuild,
    # which fails while category_overrides rows reference transactions and would drop the
    # unnamed CHECK constraints. Every row is backfilled above and the app always sets it.
    op.create_index("ix_transactions_merchant_key", "transactions", ["merchant_key"])

    op.create_table(
        "merchant_categories",
        sa.Column("merchant_key", sa.String(), primary_key=True),
        sa.Column("category_id", sa.String(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_merchant_categories_category_id", "merchant_categories", ["category_id"]
    )

    overrides = bind.execute(
        sa.text(
            "SELECT t.merchant_key, o.category_id, o.updated_at "
            "FROM category_overrides o JOIN transactions t ON t.id = o.transaction_id"
        )
    ).all()
    rules: dict[str, tuple[datetime, str]] = {}
    categories_seen: dict[str, set[str]] = {}
    for key, category_id, updated_at in overrides:
        when = _as_datetime(updated_at)
        categories_seen.setdefault(key, set()).add(category_id)
        if key not in rules or when > rules[key][0]:
            rules[key] = (when, category_id)
    merchant_categories = sa.table(
        "merchant_categories",
        sa.column("merchant_key", sa.String()),
        sa.column("category_id", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for key, (when, category_id) in rules.items():
        bind.execute(
            merchant_categories.insert().values(
                merchant_key=key, category_id=category_id, updated_at=when
            )
        )
        bind.execute(
            sa.text("UPDATE transactions SET category_id = :category WHERE merchant_key = :key"),
            {"key": key, "category": category_id},
        )
    conflicts = sum(len(seen) > 1 for seen in categories_seen.values())
    # Counts only: merchant names are financial data and never logged.
    log.info(
        "Merchant categories: %d rules from %d overrides; %d merchants had conflicting "
        "overrides (newest kept)",
        len(rules), len(overrides), conflicts,
    )


def downgrade() -> None:
    op.drop_index("ix_merchant_categories_category_id", table_name="merchant_categories")
    op.drop_table("merchant_categories")
    op.drop_index("ix_transactions_merchant_key", table_name="transactions")
    # Native DROP COLUMN (SQLite 3.35+) avoids a rebuild that referencing rows would block.
    op.execute("ALTER TABLE transactions DROP COLUMN merchant_key")
