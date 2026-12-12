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


class CategoryOverride(Base):
    """Legacy per-transaction override; superseded by MerchantCategory (CAT-02)."""

    __tablename__ = "category_overrides"
    transaction_id: Mapped[str] = mapped_column(
        ForeignKey("transactions.id"), primary_key=True
    )
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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
