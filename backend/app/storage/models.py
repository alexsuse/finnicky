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
    amount_centavos: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str]
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"), index=True)
    installment_current: Mapped[int | None]
    installment_total: Mapped[int | None]
    source_page: Mapped[int]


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
