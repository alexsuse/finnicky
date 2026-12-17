"""Itaú FITIDs are positional; deduplicate bank rows by content, not FITID (D19).

The FITID stays as provenance but is no longer unique per account. SQLite cannot drop a
table-level UNIQUE, so the table is rebuilt explicitly: every column, both CHECK
constraints and every index are restated here (a reflected batch copy would drop the
unnamed constraints silently).
"""

import sqlalchemy as sa
from alembic import op

revision = "9c4e2b7d1f53"
down_revision = "7b1d4f6a2c90"

COLUMNS = (
    "id, bank_account_id, bank_statement_id, fitid, trntype, raw_posted, posted_date, "
    "month, amount_centavos, memo, merchant_key, category_id, treatment, "
    "card_statement_id, review_reason"
)
INDEXES = [
    ("ix_bank_transactions_bank_account_id", ["bank_account_id"]),
    ("ix_bank_transactions_bank_statement_id", ["bank_statement_id"]),
    ("ix_bank_transactions_merchant_key", ["merchant_key"]),
    ("ix_bank_transactions_category_id", ["category_id"]),
    ("ix_bank_transactions_card_statement_id", ["card_statement_id"]),
    ("ix_bank_transactions_month_treatment", ["month", "treatment"]),
]
CONTENT_INDEX = ("ix_bank_transactions_account_posted", ["bank_account_id", "posted_date"])


def _create(name: str, *, unique_fitid: bool) -> None:
    extra = [sa.UniqueConstraint("bank_account_id", "fitid")] if unique_fitid else []
    op.create_table(
        name,
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "bank_account_id", sa.String(), sa.ForeignKey("bank_accounts.id"), nullable=False
        ),
        sa.Column(
            "bank_statement_id", sa.String(), sa.ForeignKey("bank_statements.id"), nullable=False
        ),
        sa.Column("fitid", sa.String(), nullable=False),
        sa.Column("trntype", sa.String(), nullable=False),
        sa.Column("raw_posted", sa.String(), nullable=False),
        sa.Column("posted_date", sa.Date(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("amount_centavos", sa.Integer(), nullable=False),
        sa.Column("memo", sa.String(), nullable=False),
        sa.Column("merchant_key", sa.String(), nullable=False),
        sa.Column("category_id", sa.String(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("treatment", sa.String(), nullable=False),
        sa.Column("card_statement_id", sa.String(), sa.ForeignKey("statements.id"), nullable=True),
        sa.Column("review_reason", sa.String(), nullable=True),
        *extra,
        sa.CheckConstraint(
            "treatment IN ('expense', 'income', 'transfer', 'card_payment')",
            name="ck_bank_transaction_treatment",
        ),
        sa.CheckConstraint(
            "treatment != 'card_payment' OR amount_centavos < 0",
            name="ck_bank_transaction_card_payment_debit",
        ),
    )


def _rebuild(*, unique_fitid: bool, indexes) -> None:
    _create("_bank_transactions_rebuild", unique_fitid=unique_fitid)
    op.execute(
        f"INSERT INTO _bank_transactions_rebuild ({COLUMNS}) "
        f"SELECT {COLUMNS} FROM bank_transactions"
    )
    op.drop_table("bank_transactions")
    op.rename_table("_bank_transactions_rebuild", "bank_transactions")
    for name, columns in indexes:
        op.create_index(name, "bank_transactions", columns)


def upgrade() -> None:
    _rebuild(unique_fitid=False, indexes=[*INDEXES, CONTENT_INDEX])


def downgrade() -> None:
    # Fails loudly if two rows of one account now share a FITID.
    _rebuild(unique_fitid=True, indexes=INDEXES)
