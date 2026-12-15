"""Checking-account statements, transactions and merchant treatments (FND-03)."""

import sqlalchemy as sa
from alembic import op

revision = "7b1d4f6a2c90"
down_revision = "5a8c2e7f1b34"


def upgrade() -> None:
    op.create_table(
        "merchant_treatments",
        sa.Column("merchant_key", sa.String(), primary_key=True),
        sa.Column("treatment", sa.String(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "treatment IN ('expense', 'income', 'transfer')", name="ck_merchant_treatment"
        ),
    )
    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("institution", sa.String(), nullable=False),
        sa.Column("bank_id", sa.String(), nullable=False),
        sa.Column("account_number", sa.String(), nullable=False),
        sa.Column("last4", sa.String(length=4), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.UniqueConstraint("institution", "bank_id", "account_number"),
    )
    op.create_table(
        "bank_statements",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "bank_account_id", sa.String(), sa.ForeignKey("bank_accounts.id"), nullable=False
        ),
        sa.Column(
            "source_document_id", sa.String(), sa.ForeignKey("source_documents.id"),
            nullable=False, unique=True,
        ),
        sa.Column("raw_period_start", sa.String(), nullable=False),
        sa.Column("raw_period_end", sa.String(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("ledger_balance_centavos", sa.Integer(), nullable=True),
        sa.Column("balance_as_of", sa.Date(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("new_row_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_row_count", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('accepted', 'needs_review')", name="ck_bank_statement_status"
        ),
    )
    op.create_index("ix_bank_statements_bank_account_id", "bank_statements", ["bank_account_id"])
    op.create_table(
        "bank_transactions",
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
        sa.UniqueConstraint("bank_account_id", "fitid"),
        sa.CheckConstraint(
            "treatment IN ('expense', 'income', 'transfer', 'card_payment')",
            name="ck_bank_transaction_treatment",
        ),
        sa.CheckConstraint(
            "treatment != 'card_payment' OR amount_centavos < 0",
            name="ck_bank_transaction_card_payment_debit",
        ),
    )
    for name, columns in [
        ("ix_bank_transactions_bank_account_id", ["bank_account_id"]),
        ("ix_bank_transactions_bank_statement_id", ["bank_statement_id"]),
        ("ix_bank_transactions_merchant_key", ["merchant_key"]),
        ("ix_bank_transactions_category_id", ["category_id"]),
        ("ix_bank_transactions_card_statement_id", ["card_statement_id"]),
        ("ix_bank_transactions_month_treatment", ["month", "treatment"]),
    ]:
        op.create_index(name, "bank_transactions", columns)


def downgrade() -> None:
    op.drop_table("bank_transactions")
    op.drop_table("bank_statements")
    op.drop_table("bank_accounts")
    op.drop_table("merchant_treatments")
