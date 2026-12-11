from datetime import date
from typing import Literal

from pydantic import BaseModel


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
    amount_centavos: int
    kind: Literal["purchase", "fee", "iof", "refund"]
    category_id: str
    category: str
    card_id: str | None
    card_last4: str | None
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
    transactions: list[TransactionView]


class MonthPoint(BaseModel):
    month: str
    status: Literal["available", "missing"]
    spending_centavos: int | None
    statement_count: int
    categories: list[Breakdown]
    cardholders: list[Breakdown]


class MonthlyHistory(BaseModel):
    currency: Literal["BRL"] = "BRL"
    months: list[MonthPoint]
