from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[str] = []


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Breakdown(BaseModel):
    id: str | None
    label: str
    amount_centavos: int


class TransactionView(BaseModel):
    id: str
    statement_id: str
    raw_date: str
    purchase_date: date | None
    description: str
    merchant_key: str
    amount_centavos: int
    kind: Literal["purchase", "fee", "iof", "refund"]
    category_id: str
    category: str
    card_id: str | None
    card_last4: str | None
    card_printed_holder: str | None
    card_is_virtual: bool
    cardholder_id: str | None
    cardholder: str
    installment_current: int | None
    installment_total: int | None


class MonthlyDetail(BaseModel):
    month: str
    currency: Literal["BRL"] = "BRL"
    statement_count: int
    statement_amount_due_centavos: int
    spending_centavos: int
    filters_applied: bool
    categories: list[Breakdown]
    cardholders: list[Breakdown]
    cards: list[Breakdown]
    transactions: list[TransactionView]


class MonthPoint(BaseModel):
    month: str
    status: Literal["available", "missing"]
    spending_centavos: int | None
    statement_count: int
    categories: list[Breakdown]
    cardholders: list[Breakdown]
    cards: list[Breakdown]


class MonthlyHistory(BaseModel):
    currency: Literal["BRL"] = "BRL"
    months: list[MonthPoint]


class CategoryUpdateRequest(BaseModel):
    category_id: str = Field(min_length=1)


class CategoryUpdateResult(BaseModel):
    """A category change applies to every transaction with the same merchant key."""

    transaction: TransactionView
    merchant_key: str
    category_id: str
    affected_transactions: int


class CardholderUpdateRequest(BaseModel):
    holder_id: str | None
    is_virtual: bool = False
    printed_holder_card_id: str | None = None


class CardView(BaseModel):
    id: str
    account_id: str
    last4: str
    holder_id: str | None
    cardholder: str
    is_virtual: bool


class CategoryView(BaseModel):
    id: str
    name: str


class CategoriesResponse(BaseModel):
    categories: list[CategoryView]


class CardholderView(BaseModel):
    id: str
    display_name: str


class CardholdersResponse(BaseModel):
    cardholders: list[CardholderView]
