from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(primary_key=True)
    institution: Mapped[str]
    label: Mapped[str]


class Cardholder(Base):
    __tablename__ = "cardholders"
    id: Mapped[str] = mapped_column(primary_key=True)
    display_name: Mapped[str]


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("account_id", "source_key"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    source_key: Mapped[str]
    last4: Mapped[str] = mapped_column(String(4))
    holder_id: Mapped[str | None] = mapped_column(ForeignKey("cardholders.id"))
    printed_holder: Mapped[str | None] = mapped_column(default=None)
    is_virtual: Mapped[bool] = mapped_column(default=False, server_default=false())


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]


class Statement(Base):
    __tablename__ = "statements"
    __table_args__ = (
        UniqueConstraint("account_id", "source_key"),
        CheckConstraint("status IN ('accepted', 'needs_review')"),
        Index("ix_statements_month_status", "month", "status"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    source_key: Mapped[str]
    due_date: Mapped[date] = mapped_column(Date)
    month: Mapped[str] = mapped_column(String(7))
    amount_due_centavos: Mapped[int] = mapped_column(Integer)
    previous_balance_centavos: Mapped[int] = mapped_column(Integer)
    payments_centavos: Mapped[int] = mapped_column(Integer)
    adjustments_centavos: Mapped[int] = mapped_column(Integer)
    status: Mapped[str]
    source: Mapped[str | None] = mapped_column(default=None)
    adjustment_explanation: Mapped[str | None] = mapped_column(default=None)
    card_subtotals_json: Mapped[str | None] = mapped_column(default=None)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("statement_id", "source_row_key"),
        CheckConstraint("kind IN ('purchase', 'fee', 'iof', 'refund')"),
        CheckConstraint(
            "(kind = 'refund' AND amount_centavos <= 0) OR "
            "(kind != 'refund' AND amount_centavos >= 0)"
        ),
        CheckConstraint(
            "(installment_current IS NULL AND installment_total IS NULL) OR "
            "(installment_current IS NOT NULL AND installment_total IS NOT NULL "
            "AND installment_current >= 1 AND installment_total >= installment_current)"
        ),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("statements.id"), index=True)
    card_id: Mapped[str | None] = mapped_column(ForeignKey("cards.id"), index=True)
    source_row_key: Mapped[str]
    raw_date: Mapped[str]
    purchase_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str]
    # app.finance.merchants.merchant_key(description); indexed for merchant-wide categories.
    merchant_key: Mapped[str] = mapped_column(index=True)
    amount_centavos: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str]
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    installment_current: Mapped[int | None]
    installment_total: Mapped[int | None]
    source_page: Mapped[int]
    bank_category: Mapped[str | None] = mapped_column(default=None)
    original_currency: Mapped[str | None] = mapped_column(String(3), default=None)
    original_amount_text: Mapped[str | None] = mapped_column(default=None)
    original_amount_centavos: Mapped[int | None] = mapped_column(Integer, default=None)
    conversion_rate_text: Mapped[str | None] = mapped_column(default=None)


class MerchantCategory(Base):
    """The category for every transaction whose merchant_key matches."""

    __tablename__ = "merchant_categories"
    merchant_key: Mapped[str] = mapped_column(primary_key=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


TREATMENTS = ("expense", "income", "transfer", "card_payment")


class MerchantTreatment(Base):
    """How every bank transaction of a merchant counts: expense, income or transfer."""

    __tablename__ = "merchant_treatments"
    __table_args__ = (
        CheckConstraint(
            "treatment IN ('expense', 'income', 'transfer')", name="ck_merchant_treatment"
        ),
    )
    merchant_key: Mapped[str] = mapped_column(primary_key=True)
    treatment: Mapped[str]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BankAccount(Base):
    """A checking account, identified by institution, bank ID and the full account ID."""

    __tablename__ = "bank_accounts"
    __table_args__ = (UniqueConstraint("institution", "bank_id", "account_number"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    institution: Mapped[str]
    bank_id: Mapped[str]
    account_number: Mapped[str]  # Full printed account ID; display only last4.
    last4: Mapped[str] = mapped_column(String(4))
    label: Mapped[str]


class BankStatement(Base):
    """One imported statement file. Only accepted statements contribute rows."""

    __tablename__ = "bank_statements"
    __table_args__ = (
        CheckConstraint("status IN ('accepted', 'needs_review')", name="ck_bank_statement_status"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    bank_account_id: Mapped[str] = mapped_column(ForeignKey("bank_accounts.id"), index=True)
    source_document_id: Mapped[str] = mapped_column(
        ForeignKey("source_documents.id"), unique=True
    )
    raw_period_start: Mapped[str]
    raw_period_end: Mapped[str]
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    ledger_balance_centavos: Mapped[int | None] = mapped_column(Integer, default=None)
    balance_as_of: Mapped[date | None] = mapped_column(Date, default=None)
    status: Mapped[str]
    new_row_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_row_count: Mapped[int] = mapped_column(Integer, default=0)


class BankTransaction(Base):
    """A checking-account row. Deduplicated by content, not FITID (D19).

    Itaú FITIDs are the posting date plus a per-day sequence in file order, so the same
    row can carry another FITID in another export. ``fitid`` is kept as provenance.

    Reported in the calendar month of ``posted_date``. Signed integer centavos: debits are
    negative. ``treatment`` decides how the row counts (D14): card payments and transfers
    are neither spending nor income.
    """

    __tablename__ = "bank_transactions"
    __table_args__ = (
        Index("ix_bank_transactions_account_posted", "bank_account_id", "posted_date"),
        CheckConstraint(
            "treatment IN ('expense', 'income', 'transfer', 'card_payment')",
            name="ck_bank_transaction_treatment",
        ),
        CheckConstraint(
            "treatment != 'card_payment' OR amount_centavos < 0",
            name="ck_bank_transaction_card_payment_debit",
        ),
        Index("ix_bank_transactions_month_treatment", "month", "treatment"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    bank_account_id: Mapped[str] = mapped_column(ForeignKey("bank_accounts.id"), index=True)
    bank_statement_id: Mapped[str] = mapped_column(ForeignKey("bank_statements.id"), index=True)
    fitid: Mapped[str]
    trntype: Mapped[str]
    raw_posted: Mapped[str]
    posted_date: Mapped[date] = mapped_column(Date)
    month: Mapped[str] = mapped_column(String(7))
    amount_centavos: Mapped[int] = mapped_column(Integer)
    memo: Mapped[str]
    merchant_key: Mapped[str] = mapped_column(index=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    treatment: Mapped[str]
    card_statement_id: Mapped[str | None] = mapped_column(
        ForeignKey("statements.id"), index=True, default=None
    )
    review_reason: Mapped[str | None] = mapped_column(default=None)


class ImportRun(Base):
    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'completed', 'failed', 'interrupted')"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str]
    error_message: Mapped[str | None] = mapped_column(default=None)


class SourceDocument(Base):
    __tablename__ = "source_documents"
    __table_args__ = (
        CheckConstraint("status IN ('accepted', 'needs_review', 'failed')"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("import_runs.id"), index=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    archive_key: Mapped[str] = mapped_column(unique=True)
    original_filename: Mapped[str]
    file_size_bytes: Mapped[int] = mapped_column(Integer)
    adapter_version: Mapped[str]
    # Newest adapter that re-parsed these bytes without replacing the stored draft.
    retry_adapter_version: Mapped[str | None] = mapped_column(default=None)
    status: Mapped[str]
    warnings_json: Mapped[str]
    statement_id: Mapped[str | None] = mapped_column(
        ForeignKey("statements.id"), index=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ImportRunFile(Base):
    __tablename__ = "import_run_files"
    __table_args__ = (
        CheckConstraint("status IN ('accepted', 'needs_review', 'duplicate', 'failed')"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("import_runs.id"), index=True)
    source_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_documents.id"), index=True, default=None
    )
    statement_id: Mapped[str | None] = mapped_column(
        ForeignKey("statements.id"), index=True, default=None
    )
    filename: Mapped[str]
    sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str]
    warnings_json: Mapped[str]
    message: Mapped[str | None] = mapped_column(default=None)


class OwnerCredential(Base):
    __tablename__ = "owner_credentials"
    __table_args__ = (CheckConstraint("id = 1"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    password_hash: Mapped[str]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(unique=True, index=True)
    csrf_token: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
