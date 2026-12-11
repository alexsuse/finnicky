"""Source-neutral bill boundary. Monetary values are integer BRL centavos."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftWarning(Contract):
    code: str
    message: str
    source_page: int | None = Field(default=None, ge=1)


class DraftCard(Contract):
    source_key: str
    last4: str = Field(pattern=r"^\d{4}$")
    printed_holder: str
    domestic_subtotal_centavos: int | None = None


class DraftTransaction(Contract):
    source_row_key: str
    card_source_key: str | None = None
    raw_date: str
    purchase_date: date | None = None
    description: str
    amount_centavos: int
    kind: Literal["purchase", "fee", "iof", "refund"]
    installment_current: int | None = Field(default=None, ge=1)
    installment_total: int | None = Field(default=None, ge=1)
    source_page: int = Field(ge=1)
    bank_category: str | None = None
    original_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    original_amount_text: str | None = None
    conversion_rate_text: str | None = None

    @model_validator(mode="after")
    def validate_financial_fields(self):
        current, total = self.installment_current, self.installment_total
        if (current is None) != (total is None) or (
            current is not None and total is not None and current > total
        ):
            raise ValueError("Invalid installment pair")
        if (self.kind == "refund" and self.amount_centavos > 0) or (
            self.kind != "refund" and self.amount_centavos < 0
        ):
            raise ValueError("Amount sign does not match transaction kind")
        return self


class BillImportDraft(Contract):
    schema_version: Literal["1"] = "1"
    source: str
    source_key: str
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    account_source_key: str
    due_date: date
    amount_due_centavos: int
    previous_balance_centavos: int = 0
    payments_centavos: int = Field(default=0, ge=0)
    adjustments_centavos: int = 0
    adjustment_explanation: str | None = None
    cards: list[DraftCard]
    transactions: list[DraftTransaction]
    warnings: list[DraftWarning] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_identity(self):
        keys = [card.source_key for card in self.cards]
        rows = [row.source_row_key for row in self.transactions]
        if len(set(keys)) != len(keys) or len(set(rows)) != len(rows):
            raise ValueError("Duplicate source identities")
        if any(
            t.card_source_key is not None and t.card_source_key not in keys
            for t in self.transactions
        ):
            raise ValueError("Unknown card reference")
        if self.adjustments_centavos and not self.adjustment_explanation:
            raise ValueError("Adjustments require source explanation")
        return self
