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
    """One month of history.

    The original fields describe card bills only (by due month): ``status``,
    ``spending_centavos``, ``statement_count``, ``categories``, ``cardholders`` and ``cards``.
    The ``bank_*`` fields describe checking-account rows posted in the month (D13), and the
    ``combined_*``, ``income_centavos`` and ``net_centavos`` fields use the same definitions
    as GET /api/overview/{month}, so a month's history equals its combined month. A missing
    source has null amounts; ``combined_status`` says whether both, one or neither exist.
    """

    month: str
    status: Literal["available", "missing"]  # Card bills.
    spending_centavos: int | None  # Card spending; null when no accepted bill is due.
    statement_count: int
    categories: list[Breakdown]
    cardholders: list[Breakdown]
    cards: list[Breakdown]
    bank_status: Literal["available", "missing"]
    bank_expense_centavos: int | None  # Null when no accepted statement covers it.
    bank_income_centavos: int | None
    combined_status: Literal["complete", "partial", "missing"]
    # Card spending + bank expenses; null only when both sources are missing.
    combined_spending_centavos: int | None
    income_centavos: int | None  # Bank income (0 if only the card bill exists).
    net_centavos: int | None  # income - combined spending.
    combined_categories: list[Breakdown]  # Card spending + bank expenses.
    # Only with ?category_id=: that category's card spending (null without a bill), bank
    # expenses (null without a statement) and their sum (null only when both are missing).
    category_card_centavos: int | None = None
    category_bank_centavos: int | None = None
    category_spending_centavos: int | None = None


class MonthlyHistory(BaseModel):
    currency: Literal["BRL"] = "BRL"
    category_id: str | None = None  # Echo of ?category_id=; null for all categories.
    category: str | None = None  # That category's name.
    months: list[MonthPoint]


class HistoryRange(BaseModel):
    """Months with any accepted card bill (due month) or bank statement (posting month).

    Null when nothing has been accepted. ``max_months`` is GET /api/months's range limit.
    """

    first_month: str | None
    last_month: str | None
    max_months: int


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


# --- Checking-account statements, combined month and categorization (FND-03) ---

Treatment = Literal["expense", "income", "transfer", "card_payment"]
OwnerTreatment = Literal["expense", "income", "transfer"]


class BankTransactionView(BaseModel):
    id: str
    bank_account_id: str
    account_last4: str
    posted_date: date
    raw_posted: str
    month: str
    description: str
    merchant_key: str
    amount_centavos: int  # Signed: debits are negative.
    trntype: str
    treatment: Treatment
    category_id: str
    category: str
    card_statement_id: str | None
    card_statement_month: str | None
    review_reason: str | None


class BankStatementSummary(BaseModel):
    id: str
    bank_account_id: str
    account_label: str
    account_last4: str
    period_start: date
    period_end: date
    ledger_balance_centavos: int | None
    balance_as_of: date | None


class BankMonthDetail(BaseModel):
    """Checking-account rows posted in the month (D13). Amounts are positive totals."""

    month: str
    currency: Literal["BRL"] = "BRL"
    statements: list[BankStatementSummary]
    income_centavos: int
    expense_centavos: int
    transfer_centavos: int
    card_payment_centavos: int
    net_centavos: int  # income - expense; transfers and card payments excluded (D14).
    filters_applied: bool
    categories: list[Breakdown]  # Expense rows only.
    transactions: list[BankTransactionView]


class CardPaymentView(BaseModel):
    card_statement_id: str
    card_month: str
    amount_due_centavos: int
    paid_centavos: int
    paid_on: date | None


class CombinedTransactionView(BaseModel):
    """One row of the integrated month: a card row of the bill due this month, or a bank
    row posted this month.

    ``amount_centavos`` is signed from the owner's side: negative is money out (card
    purchases, fees, IOF, bank debits), positive is money in (card refunds, bank credits).
    ``effect`` says how the row counts: rows with "spending" add up to -spending and rows
    with "income" add up to income. "excluded" rows (transfers and the bank debit that pays
    a card bill) count as neither, because the bill's purchases are already listed (D14).
    """

    id: str
    source: Literal["card", "bank"]
    month: str  # Reporting month: the bill's due month (card) or the posting month (bank).
    occurred_on: date | None  # Purchase date (card) or posting date (bank); None if unknown.
    raw_date: str  # As printed; card installments may have no year.
    description: str
    merchant_key: str
    amount_centavos: int
    effect: Literal["spending", "income", "excluded"]
    category_id: str
    category: str
    last4: str | None  # Card or account final digits.
    cardholder: str | None  # Card rows only.
    card_kind: Literal["purchase", "fee", "iof", "refund"] | None  # Card rows only.
    treatment: Treatment | None  # Bank rows only.
    installment_current: int | None
    installment_total: int | None
    card_statement_month: str | None  # Bank card-payment rows: the bill they pay.


class CombinedMonth(BaseModel):
    """Card spending by due month plus bank expenses by posting month."""

    month: str
    currency: Literal["BRL"] = "BRL"
    card_available: bool
    bank_available: bool
    card_spending_centavos: int | None
    card_amount_due_centavos: int | None
    bank_expense_centavos: int | None
    bank_income_centavos: int | None
    spending_centavos: int
    income_centavos: int
    net_centavos: int
    categories: list[Breakdown]  # Card spending + bank expenses by category.
    card_payments: list[CardPaymentView]  # Bills whose payment was posted this month.
    # Card rows of the bill due this month and bank rows posted this month, by date; card
    # rows without a known purchase date come last, in bill order. Always unfiltered.
    transactions: list[CombinedTransactionView]
    unreviewed_merchants: int


Coverage = Literal["full", "partial", "missing"]
MonthStatus = Literal["complete", "partial", "missing"]


class PeriodMonthView(BaseModel):
    """One month of a combined period; a missing source has null amounts (never zero)."""

    month: str
    status: MonthStatus  # complete: card bill and bank rows; partial: one; missing: neither.
    card_spending_centavos: int | None  # Null without an accepted bill due this month.
    bank_expense_centavos: int | None  # Null without bank coverage.
    bank_income_centavos: int | None
    bank_coverage: Coverage  # partial: statements cover only some days of the month.


class PeriodBillView(BaseModel):
    """A card bill due in the period. Amounts due are listed per bill, never summed."""

    card_statement_id: str
    card_month: str
    due_date: date
    amount_due_centavos: int
    paid_centavos: int | None  # Linked payment (D15), wherever it posted; null if none.
    paid_on: date | None
    payment_in_period: bool


class PeriodPaymentView(BaseModel):
    """A linked card payment posted in the period; its bill may be due outside it."""

    card_statement_id: str
    card_month: str
    amount_due_centavos: int
    paid_centavos: int
    paid_on: date
    bill_in_period: bool


class CombinedPeriod(BaseModel):
    """The combined month over an inclusive range of months (D23).

    Totals are sums over the months that have each source; missing months are listed, not
    counted as zero, and ``status`` is complete only when every month is. ``transactions``
    concatenates each month's timeline in month order (GET /api/overview/{month}); it is
    null with ``transactions_omitted`` for periods longer than 12 months.
    """

    from_month: str
    to_month: str
    currency: Literal["BRL"] = "BRL"
    status: MonthStatus
    months: list[PeriodMonthView]
    missing_card_months: list[str]
    missing_bank_months: list[str]
    partial_bank_months: list[str]
    card_spending_centavos: int
    bank_expense_centavos: int
    bank_income_centavos: int
    bank_transfer_centavos: int
    card_payment_centavos: int
    spending_centavos: int
    income_centavos: int
    net_centavos: int
    categories: list[Breakdown]  # Card spending + bank expenses by category.
    bills: list[PeriodBillView]  # Bills due in the period.
    payments: list[PeriodPaymentView]  # Card payments posted in the period.
    unreviewed_merchants: int  # Distinct merchants in the period without an owner rule.
    transactions: list[CombinedTransactionView] | None
    transactions_omitted: bool


class BankPeriodMonth(BaseModel):
    month: str
    coverage: Coverage
    income_centavos: int | None  # Null when no statement covers the month.
    expense_centavos: int | None
    net_centavos: int | None


class BankPeriod(BaseModel):
    """Checking-account rows posted in an inclusive range of months (D13, D23).

    Totals are sums over the covered months. Filters narrow ``transactions`` only, as in
    GET /api/bank/months/{month}.
    """

    from_month: str
    to_month: str
    currency: Literal["BRL"] = "BRL"
    months: list[BankPeriodMonth]
    missing_months: list[str]
    partial_months: list[str]
    statements: list[BankStatementSummary]
    income_centavos: int
    expense_centavos: int
    transfer_centavos: int
    card_payment_centavos: int
    net_centavos: int
    filters_applied: bool
    categories: list[Breakdown]  # Expense rows only.
    transactions: list[BankTransactionView]  # By posting date.


class MerchantSummary(BaseModel):
    merchant_key: str
    description: str  # A representative printed description.
    sources: list[Literal["card", "bank"]]
    transaction_count: int
    total_centavos: int  # Sum of absolute amounts, for ordering by impact.
    category_id: str
    category: str
    treatment: OwnerTreatment | None  # Bank merchants only; None for card-only merchants.
    reviewed: bool  # True when an owner category or treatment rule exists.


class CategorizationQueue(BaseModel):
    pending_count: int
    reviewed_count: int
    merchants: list[MerchantSummary]


class MerchantClassificationRequest(BaseModel):
    """Merchant key travels in the body, never the URL, so access logs never hold it."""

    merchant_key: str = Field(min_length=1)
    category_id: str | None = None
    treatment: OwnerTreatment | None = None
    # D18: the owner may extend the same choice to merchants they confirmed as similar.
    # A treatment reaches only those with checking-account rows.
    also_merchant_keys: list[str] = Field(default_factory=list, max_length=500)


class MerchantClassificationResult(BaseModel):
    merchant_key: str
    category_id: str
    treatment: OwnerTreatment | None
    affected_card_transactions: int
    affected_bank_transactions: int
    merchants_updated: int = 1  # The merchant itself plus confirmed similar merchants.


class MerchantTransactionsRequest(BaseModel):
    """Merchant key travels in the body, never the URL, so access logs never hold it."""

    merchant_key: str = Field(min_length=1)
    limit: int = Field(default=100, ge=1, le=500)


class MerchantTransactionView(BaseModel):
    """One row a merchant-wide classification would reach."""

    id: str
    source: Literal["card", "bank"]
    occurred_on: date | None  # Purchase date (card) or posting date (bank); None if unknown.
    raw_date: str  # As printed; card installments may have no year.
    report_month: str  # Card: bill due month. Bank: posting month.
    description: str
    amount_centavos: int  # Card: as on the bill (refunds negative). Bank: signed.
    category_id: str
    category: str
    treatment: Treatment | None  # Bank rows only.
    last4: str | None  # Card or account final digits.
    installment_current: int | None
    installment_total: int | None
    in_reports: bool  # False while its bill or statement still needs review.


class MerchantTransactions(BaseModel):
    merchant_key: str
    total_count: int
    transactions: list[MerchantTransactionView]  # Newest first, at most `limit`.


class SimilarMerchantsRequest(BaseModel):
    """Merchant key travels in the body, never the URL, so access logs never hold it."""

    merchant_key: str = Field(min_length=1)
    limit: int = Field(default=50, ge=1, le=500)


class SimilarMerchant(MerchantSummary):
    score: float  # 1 = same core name; 0.95 = one name inside the other; else fuzzy.
    preselected: bool  # Exact or contained variants start ticked; fuzzy ones do not.


class CategorySuggestion(BaseModel):
    """The category (and bank treatment) of the most similar merchant the owner reviewed."""

    category_id: str
    category: str
    treatment: OwnerTreatment | None
    based_on_merchant_key: str
    based_on_description: str


class SimilarMerchants(BaseModel):
    merchant_key: str
    suggestion: CategorySuggestion | None
    merchants: list[SimilarMerchant]  # Most similar first, at most `limit`.
