"""Checking-account month, combined month and merchant categorization (RPT-02).

All amounts are integer centavos. Only rows of accepted bank statements and accepted card
statements count. Bank rows are signed (debits negative); card payments and transfers are
neither spending nor income (D14). Never log descriptions or amounts from here.
"""

import calendar
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.schemas import (
    BankMonthDetail,
    BankStatementSummary,
    BankTransactionView,
    Breakdown,
    CardPaymentView,
    CategorizationQueue,
    CategorySuggestion,
    CombinedMonth,
    CombinedTransactionView,
    MerchantClassificationResult,
    MerchantSummary,
    MerchantTransactions,
    MerchantTransactionView,
    MonthlyDetail,
    MonthPoint,
    SimilarMerchant,
    SimilarMerchants,
)
from app.finance.service import InvalidReferenceError, NotFoundError
from app.finance.similar import merchant_family, preselect, similarity
from app.reporting.service import detail as card_month_detail
from app.storage.models import (
    BankAccount,
    BankStatement,
    BankTransaction,
    Card,
    Category,
    MerchantCategory,
    MerchantTreatment,
    Statement,
    Transaction,
)

ACCEPTED = "accepted"
UNASSIGNED = "unassigned"
CARD_PAYMENT = "card_payment"


def _month_bounds(month: str) -> tuple[date, date]:
    year, mon = (int(part) for part in month.split("-"))
    return date(year, mon, 1), date(year, mon, calendar.monthrange(year, mon)[1])


def _breakdown(values: dict[tuple[str, str], int]) -> list[Breakdown]:
    """Same ordering as the card month report: by label."""
    return [
        Breakdown(id=key, label=label, amount_centavos=amount)
        for (key, label), amount in sorted(
            values.items(), key=lambda item: (item[0][1], item[0][0] or "")
        )
    ]


@dataclass(frozen=True)
class BankTotals:
    income: int
    expense: int
    transfer: int
    card_payment: int

    @property
    def net(self) -> int:
        return self.income - self.expense


def _totals(rows: list[BankTransaction]) -> BankTotals:
    sums = defaultdict(int)
    transfer = 0
    for row in rows:
        sums[row.treatment] += row.amount_centavos
        if row.treatment == "transfer":
            transfer += abs(row.amount_centavos)
    return BankTotals(
        income=sums["income"],
        expense=-sums["expense"],
        transfer=transfer,
        card_payment=-sums[CARD_PAYMENT],
    )


def _covering_statements(db: Session, month: str) -> list[BankStatementSummary]:
    first, last = _month_bounds(month)
    rows = db.execute(
        select(BankStatement, BankAccount)
        .join(BankAccount, BankStatement.bank_account_id == BankAccount.id)
        .where(
            BankStatement.status == ACCEPTED,
            BankStatement.period_start <= last,
            BankStatement.period_end >= first,
        )
        .order_by(BankStatement.period_start, BankStatement.id)
    ).all()
    return [
        BankStatementSummary(
            id=statement.id,
            bank_account_id=account.id,
            account_label=account.label,
            account_last4=account.last4,
            period_start=statement.period_start,
            period_end=statement.period_end,
            ledger_balance_centavos=statement.ledger_balance_centavos,
            balance_as_of=statement.balance_as_of,
        )
        for statement, account in rows
    ]


def bank_month(
    db: Session,
    month: str,
    *,
    category_id: str | None = None,
    treatment: str | None = None,
) -> BankMonthDetail | None:
    """Rows posted in ``month``; None when no accepted statement covers it and it has no rows.

    Filters narrow ``transactions`` only; totals and categories cover the whole month.
    """
    statements = _covering_statements(db, month)
    rows = db.execute(
        select(BankTransaction, BankAccount, Category, Statement.month)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .join(BankAccount, BankTransaction.bank_account_id == BankAccount.id)
        .join(Category, BankTransaction.category_id == Category.id)
        .outerjoin(Statement, BankTransaction.card_statement_id == Statement.id)
        .where(BankTransaction.month == month, BankStatement.status == ACCEPTED)
        .order_by(BankTransaction.posted_date, BankTransaction.id)
    ).all()
    if not statements and not rows:
        return None

    totals = _totals([row for row, *_ in rows])
    categories: dict[tuple[str, str], int] = defaultdict(int)
    transactions = []
    for row, account, cat, card_month in rows:
        if row.treatment == "expense":
            categories[(cat.id, cat.name)] -= row.amount_centavos
        if category_id is not None and row.category_id != category_id:
            continue
        if treatment is not None and row.treatment != treatment:
            continue
        transactions.append(
            BankTransactionView(
                id=row.id,
                bank_account_id=row.bank_account_id,
                account_last4=account.last4,
                posted_date=row.posted_date,
                raw_posted=row.raw_posted,
                month=row.month,
                description=row.memo,
                merchant_key=row.merchant_key,
                amount_centavos=row.amount_centavos,
                trntype=row.trntype,
                treatment=row.treatment,
                category_id=cat.id,
                category=cat.name,
                card_statement_id=row.card_statement_id,
                card_statement_month=card_month,
                review_reason=row.review_reason,
            )
        )
    return BankMonthDetail(
        month=month,
        statements=statements,
        income_centavos=totals.income,
        expense_centavos=totals.expense,
        transfer_centavos=totals.transfer,
        card_payment_centavos=totals.card_payment,
        net_centavos=totals.net,
        filters_applied=category_id is not None or treatment is not None,
        categories=_breakdown(categories),
        transactions=transactions,
    )


def _ruled_keys(db: Session) -> set[str]:
    keys = set(db.scalars(select(MerchantCategory.merchant_key)))
    keys.update(db.scalars(select(MerchantTreatment.merchant_key)))
    return keys


@dataclass(frozen=True)
class CombinedTotals:
    """The combined month's money (D14): one definition for the overview and the history."""

    card_spending: int | None
    bank_expense: int | None
    bank_income: int | None
    categories: list[Breakdown]

    @property
    def spending(self) -> int:
        return (self.card_spending or 0) + (self.bank_expense or 0)

    @property
    def income(self) -> int:
        return self.bank_income or 0

    @property
    def net(self) -> int:
        return self.income - self.spending


def combined_totals(
    card: MonthlyDetail | None, bank: BankMonthDetail | None
) -> CombinedTotals:
    """Card spending (due month) + bank expenses (posting month), merged categories.

    Both parts must be unfiltered month reports.
    """
    categories: dict[tuple[str, str], int] = defaultdict(int)
    labels: dict[str | None, str] = {}
    for part in (card, bank):
        if part is None:
            continue
        for item in part.categories:
            labels.setdefault(item.id, item.label)
            categories[(item.id, labels[item.id])] += item.amount_centavos
    return CombinedTotals(
        card_spending=card.spending_centavos if card else None,
        bank_expense=bank.expense_centavos if bank else None,
        bank_income=bank.income_centavos if bank else None,
        categories=_breakdown(categories),
    )


def _category_amount(part: MonthlyDetail | BankMonthDetail | None, category_id: str) -> int | None:
    """A category's spending in one unfiltered month report; null when the source is missing."""
    if part is None:
        return None
    return sum(item.amount_centavos for item in part.categories if item.id == category_id)


def history_point(db: Session, month: str, category_id: str | None = None) -> MonthPoint:
    """One month of GET /api/months: card-only fields plus bank and combined totals.

    With ``category_id``, also that category's card spending, bank expenses and their sum,
    from the same unfiltered reports, so the category amounts add up to the month's.
    """
    card = card_month_detail(db, month)
    bank = bank_month(db, month)
    totals = combined_totals(card, bank)
    sources = (card is not None) + (bank is not None)
    any_source = sources > 0
    category: dict[str, int | None] = {}
    if category_id is not None:
        card_part = _category_amount(card, category_id)
        bank_part = _category_amount(bank, category_id)
        category = {
            "category_card_centavos": card_part,
            "category_bank_centavos": bank_part,
            "category_spending_centavos": (
                (card_part or 0) + (bank_part or 0) if any_source else None
            ),
        }
    return MonthPoint(
        **category,
        month=month,
        status="available" if card else "missing",
        spending_centavos=totals.card_spending,
        statement_count=card.statement_count if card else 0,
        categories=card.categories if card else [],
        cardholders=card.cardholders if card else [],
        cards=card.cards if card else [],
        bank_status="available" if bank else "missing",
        bank_expense_centavos=totals.bank_expense,
        bank_income_centavos=totals.bank_income,
        combined_status=("missing", "partial", "complete")[sources],
        combined_spending_centavos=totals.spending if any_source else None,
        income_centavos=totals.income if any_source else None,
        net_centavos=totals.net if any_source else None,
        combined_categories=totals.categories,
    )


def _month_of(value: date | None) -> str | None:
    return value.strftime("%Y-%m") if value else None


def history_range(db: Session) -> tuple[str | None, str | None]:
    """First and last month with any accepted card bill or accepted bank statement.

    Card bills count in their due month; a bank statement counts in every month its period
    covers and in the posting month of its rows, as in GET /api/bank/months/{month}.
    """
    card_first, card_last = db.execute(
        select(func.min(Statement.month), func.max(Statement.month))
        .where(Statement.status == ACCEPTED)
    ).one()
    period_first, period_last = db.execute(
        select(func.min(BankStatement.period_start), func.max(BankStatement.period_end))
        .where(BankStatement.status == ACCEPTED)
    ).one()
    rows_first, rows_last = db.execute(
        select(func.min(BankTransaction.month), func.max(BankTransaction.month))
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .where(BankStatement.status == ACCEPTED)
    ).one()
    firsts = [m for m in (card_first, _month_of(period_first), rows_first) if m]
    lasts = [m for m in (card_last, _month_of(period_last), rows_last) if m]
    return (min(firsts) if firsts else None, max(lasts) if lasts else None)


def combined_month(db: Session, month: str) -> CombinedMonth | None:
    """Card spending (due month) + bank expenses (posting month). None when neither exists."""
    card = card_month_detail(db, month)
    bank = bank_month(db, month)
    if card is None and bank is None:
        return None
    totals = combined_totals(card, bank)

    payments = db.execute(
        select(BankTransaction, Statement)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .join(Statement, BankTransaction.card_statement_id == Statement.id)
        .where(
            BankTransaction.month == month,
            BankTransaction.treatment == CARD_PAYMENT,
            BankStatement.status == ACCEPTED,
        )
        .order_by(BankTransaction.posted_date, BankTransaction.id)
    ).all()

    card_keys = db.scalars(
        select(Transaction.merchant_key)
        .join(Statement, Transaction.statement_id == Statement.id)
        .where(Statement.month == month, Statement.status == ACCEPTED)
    )
    bank_keys = db.scalars(
        select(BankTransaction.merchant_key)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .where(
            BankTransaction.month == month,
            BankStatement.status == ACCEPTED,
            BankTransaction.treatment != CARD_PAYMENT,
        )
    )
    unreviewed = (set(card_keys) | set(bank_keys)) - _ruled_keys(db)

    return CombinedMonth(
        month=month,
        card_available=card is not None,
        bank_available=bank is not None,
        card_spending_centavos=totals.card_spending,
        card_amount_due_centavos=card.statement_amount_due_centavos if card else None,
        bank_expense_centavos=totals.bank_expense,
        bank_income_centavos=totals.bank_income,
        spending_centavos=totals.spending,
        income_centavos=totals.income,
        net_centavos=totals.net,
        categories=totals.categories,
        card_payments=[
            CardPaymentView(
                card_statement_id=bill.id,
                card_month=bill.month,
                amount_due_centavos=bill.amount_due_centavos,
                paid_centavos=-row.amount_centavos,
                paid_on=row.posted_date,
            )
            for row, bill in payments
        ],
        unreviewed_merchants=len(unreviewed),
        transactions=_interleave(card, bank),
    )


_BANK_EFFECT = {"expense": "spending", "income": "income"}


def _interleave(card, bank) -> list[CombinedTransactionView]:
    """Card rows of the due-month bill and bank rows of the posting month, by date.

    Same-day rows keep card before bank and each source's own order. Card rows without a
    purchase date (installments whose year is not printed) go last; no year is invented.
    """
    rows: list[tuple[tuple, CombinedTransactionView]] = []
    for index, row in enumerate(card.transactions if card else []):
        view = CombinedTransactionView(
            id=row.id,
            source="card",
            month=card.month,
            occurred_on=row.purchase_date,
            raw_date=row.raw_date,
            description=row.description,
            merchant_key=row.merchant_key,
            amount_centavos=-row.amount_centavos,
            effect="spending",
            category_id=row.category_id,
            category=row.category,
            last4=row.card_last4,
            cardholder=row.cardholder,
            card_kind=row.kind,
            treatment=None,
            installment_current=row.installment_current,
            installment_total=row.installment_total,
            card_statement_month=None,
        )
        rows.append(((row.purchase_date is None, row.purchase_date or date.min, 0, index), view))
    for index, row in enumerate(bank.transactions if bank else []):
        view = CombinedTransactionView(
            id=row.id,
            source="bank",
            month=row.month,
            occurred_on=row.posted_date,
            raw_date=row.raw_posted,
            description=row.description,
            merchant_key=row.merchant_key,
            amount_centavos=row.amount_centavos,
            effect=_BANK_EFFECT.get(row.treatment, "excluded"),
            category_id=row.category_id,
            category=row.category,
            last4=row.account_last4,
            cardholder=None,
            card_kind=None,
            treatment=row.treatment,
            installment_current=None,
            installment_total=None,
            card_statement_month=row.card_statement_month,
        )
        rows.append(((False, row.posted_date, 1, index), view))
    return [view for _, view in sorted(rows, key=lambda item: item[0])]


# --- Merchant categorization (D12, D16) ---


@dataclass
class _Merchant:
    key: str
    sources: set[str] = field(default_factory=set)
    count: int = 0
    total: int = 0
    latest: tuple = ()
    description: str = ""
    categories: Counter = field(default_factory=Counter)
    treatments: Counter = field(default_factory=Counter)

    def add(self, source, amount, category_id, recency, description, treatment=None):
        self.sources.add(source)
        self.count += 1
        self.total += abs(amount)
        self.categories[category_id] += 1
        if treatment is not None:
            self.treatments[treatment] += 1
        if not self.latest or recency > self.latest:
            self.latest = recency
            self.description = description


def _most_common(counter: Counter) -> str | None:
    if not counter:
        return None
    # Highest count; ties resolve to the alphabetically first value for stability.
    return min(counter.items(), key=lambda item: (-item[1], item[0]))[0]


def _collect_merchants(db: Session, key: str | None = None) -> dict[str, _Merchant]:
    """Card rows of accepted bills and accepted bank rows except card payments."""
    merchants: dict[str, _Merchant] = {}

    card_query = (
        select(
            Transaction.merchant_key, Transaction.amount_centavos, Transaction.category_id,
            Transaction.purchase_date, Statement.due_date, Transaction.id,
            Transaction.description,
        )
        .join(Statement, Transaction.statement_id == Statement.id)
        .where(Statement.status == ACCEPTED)
    )
    bank_query = (
        select(
            BankTransaction.merchant_key, BankTransaction.amount_centavos,
            BankTransaction.category_id, BankTransaction.posted_date, BankTransaction.id,
            BankTransaction.memo, BankTransaction.treatment,
        )
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .where(BankStatement.status == ACCEPTED, BankTransaction.treatment != CARD_PAYMENT)
    )
    if key is not None:
        card_query = card_query.where(Transaction.merchant_key == key)
        bank_query = bank_query.where(BankTransaction.merchant_key == key)

    for mkey, amount, cat_id, purchase_date, due_date, row_id, description in db.execute(
        card_query
    ):
        recency = (purchase_date or due_date, due_date, row_id)
        merchants.setdefault(mkey, _Merchant(mkey)).add(
            "card", amount, cat_id, recency, description
        )
    for mkey, amount, cat_id, posted, row_id, memo, treatment in db.execute(bank_query):
        merchants.setdefault(mkey, _Merchant(mkey)).add(
            "bank", amount, cat_id, (posted, posted, row_id), memo, treatment
        )
    return merchants


def _resolved(
    merchant: _Merchant | None,
    category_rule: MerchantCategory | None,
    treatment_rule: MerchantTreatment | None,
) -> tuple[str | None, str | None]:
    category_id = category_rule.category_id if category_rule else None
    if category_id is None and merchant is not None:
        category_id = _most_common(merchant.categories)
    treatment = treatment_rule.treatment if treatment_rule else None
    if treatment is None and merchant is not None and "bank" in merchant.sources:
        treatment = _most_common(merchant.treatments)
    return category_id, treatment


def categorization_queue(db: Session, *, status: str = "pending", limit: int = 50):
    merchants = _collect_merchants(db)
    category_rules = {r.merchant_key: r for r in db.scalars(select(MerchantCategory))}
    treatment_rules = {r.merchant_key: r for r in db.scalars(select(MerchantTreatment))}
    names = {cat_id: name for cat_id, name in db.execute(select(Category.id, Category.name))}

    summaries = []
    for key, merchant in merchants.items():
        category_rule = category_rules.get(key)
        treatment_rule = treatment_rules.get(key)
        category_id, treatment = _resolved(merchant, category_rule, treatment_rule)
        summaries.append(
            MerchantSummary(
                merchant_key=key,
                description=merchant.description,
                sources=[s for s in ("card", "bank") if s in merchant.sources],
                transaction_count=merchant.count,
                total_centavos=merchant.total,
                category_id=category_id,
                category=names.get(category_id, ""),
                treatment=treatment,
                reviewed=category_rule is not None or treatment_rule is not None,
            )
        )
    summaries.sort(key=lambda item: (-item.total_centavos, item.merchant_key))
    reviewed_count = sum(1 for item in summaries if item.reviewed)
    visible = summaries if status == "all" else [s for s in summaries if not s.reviewed]
    return CategorizationQueue(
        pending_count=len(summaries) - reviewed_count,
        reviewed_count=reviewed_count,
        merchants=visible[:limit],
    )


def classify_merchant(
    db: Session,
    merchant_key: str,
    *,
    category_id: str | None = None,
    treatment: str | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> MerchantClassificationResult:
    """Set a merchant's category and/or bank treatment for every past and future row.

    Raises InvalidReferenceError (422) or NotFoundError (404). Amounts never change, so
    card bill spending totals are unaffected. One database transaction.
    """
    if category_id is None and treatment is None:
        raise InvalidReferenceError("Provide a category or a treatment")
    if category_id is not None and db.get(Category, category_id) is None:
        raise NotFoundError("Unknown category")

    card_rows = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.merchant_key == merchant_key)
    ) or 0
    bank_rows = db.scalar(
        select(func.count())
        .select_from(BankTransaction)
        .where(BankTransaction.merchant_key == merchant_key)
    ) or 0
    if card_rows == 0 and bank_rows == 0:
        raise NotFoundError("Unknown merchant")
    if treatment is not None and bank_rows == 0:
        raise InvalidReferenceError("Treatment applies only to checking-account merchants")

    timestamp = now or datetime.now(UTC)
    affected_card = 0
    affected_bank = 0
    if category_id is not None:
        rule = db.get(MerchantCategory, merchant_key)
        if rule is None:
            db.add(MerchantCategory(
                merchant_key=merchant_key, category_id=category_id, updated_at=timestamp
            ))
        else:
            rule.category_id = category_id
            rule.updated_at = timestamp
        db.execute(
            update(Transaction)
            .where(Transaction.merchant_key == merchant_key)
            .values(category_id=category_id)
            .execution_options(synchronize_session="fetch")
        )
        db.execute(
            update(BankTransaction)
            .where(BankTransaction.merchant_key == merchant_key)
            .values(category_id=category_id)
            .execution_options(synchronize_session="fetch")
        )
        affected_card = card_rows
        affected_bank = bank_rows
    if treatment is not None:
        rule = db.get(MerchantTreatment, merchant_key)
        if rule is None:
            db.add(MerchantTreatment(
                merchant_key=merchant_key, treatment=treatment, updated_at=timestamp
            ))
        else:
            rule.treatment = treatment
            rule.updated_at = timestamp
        result = db.execute(
            update(BankTransaction)
            .where(
                BankTransaction.merchant_key == merchant_key,
                BankTransaction.treatment != CARD_PAYMENT,
            )
            .values(treatment=treatment)
            .execution_options(synchronize_session="fetch")
        )
        if category_id is None:
            affected_bank = result.rowcount
    db.flush()

    resolved_category, resolved_treatment = _resolved(
        _collect_merchants(db, merchant_key).get(merchant_key),
        db.get(MerchantCategory, merchant_key),
        db.get(MerchantTreatment, merchant_key),
    )
    if resolved_category is None:
        # Only rows outside accepted statements: fall back to any row's category.
        resolved_category = db.scalar(
            select(Transaction.category_id).where(Transaction.merchant_key == merchant_key)
        ) or db.scalar(
            select(BankTransaction.category_id).where(BankTransaction.merchant_key == merchant_key)
        )
    if commit:
        db.commit()
    return MerchantClassificationResult(
        merchant_key=merchant_key,
        category_id=resolved_category,
        treatment=resolved_treatment,
        affected_card_transactions=affected_card,
        affected_bank_transactions=affected_bank,
    )


def merchant_transactions(db: Session, merchant_key: str, limit: int = 100) -> MerchantTransactions:
    """Every card and bank row a merchant-wide classification of the key would reach.

    Includes rows of bills or statements still under review (classification reaches them
    too) and flags them. Newest first: by known date, else by the report month.
    """
    names = {row.id: row.name for row in db.scalars(select(Category))}
    rows: list[MerchantTransactionView] = []
    for tx, month, status, last4 in db.execute(
        select(Transaction, Statement.month, Statement.status, Card.last4)
        .join(Statement, Transaction.statement_id == Statement.id)
        .outerjoin(Card, Transaction.card_id == Card.id)
        .where(Transaction.merchant_key == merchant_key)
    ).all():
        rows.append(MerchantTransactionView(
            id=tx.id, source="card", occurred_on=tx.purchase_date, raw_date=tx.raw_date,
            report_month=month, description=tx.description,
            amount_centavos=tx.amount_centavos, category_id=tx.category_id,
            category=names.get(tx.category_id, tx.category_id), treatment=None, last4=last4,
            installment_current=tx.installment_current,
            installment_total=tx.installment_total, in_reports=status == ACCEPTED,
        ))
    for tx, status, last4 in db.execute(
        select(BankTransaction, BankStatement.status, BankAccount.last4)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .join(BankAccount, BankTransaction.bank_account_id == BankAccount.id)
        .where(BankTransaction.merchant_key == merchant_key)
    ).all():
        rows.append(MerchantTransactionView(
            id=tx.id, source="bank", occurred_on=tx.posted_date, raw_date=tx.raw_posted,
            report_month=tx.month, description=tx.memo, amount_centavos=tx.amount_centavos,
            category_id=tx.category_id, category=names.get(tx.category_id, tx.category_id),
            treatment=tx.treatment, last4=last4, installment_current=None,
            installment_total=None, in_reports=status == ACCEPTED,
        ))
    if not rows:
        raise NotFoundError("No transactions for this merchant")
    # Undated card rows (installments without a year) sort at the start of their bill month.
    rows.sort(
        key=lambda r: (r.occurred_on or date.fromisoformat(f"{r.report_month}-01"), r.id),
        reverse=True,
    )
    return MerchantTransactions(
        merchant_key=merchant_key, total_count=len(rows), transactions=rows[:limit]
    )


def classify_merchants(
    db: Session,
    merchant_key: str,
    *,
    also_merchant_keys: list[str],
    category_id: str | None = None,
    treatment: str | None = None,
) -> MerchantClassificationResult:
    """Classify a merchant and the similar merchants the owner confirmed (D18), atomically.

    The treatment reaches only confirmed merchants that have checking-account rows; a
    card-only similar merchant takes the category alone. Unknown keys fail the whole call.
    """
    now = datetime.now(UTC)
    others = [key for key in dict.fromkeys(also_merchant_keys) if key != merchant_key]
    try:
        result = classify_merchant(
            db, merchant_key, category_id=category_id, treatment=treatment, now=now,
            commit=False,
        )
        card, bank = result.affected_card_transactions, result.affected_bank_transactions
        for key in others:
            has_bank = db.scalar(
                select(func.count()).select_from(BankTransaction)
                .where(BankTransaction.merchant_key == key)
            )
            other_treatment = treatment if has_bank else None
            if category_id is None and other_treatment is None:
                continue  # A treatment-only choice does not apply to card-only merchants.
            other = classify_merchant(
                db, key, category_id=category_id, treatment=other_treatment, now=now,
                commit=False,
            )
            card += other.affected_card_transactions
            bank += other.affected_bank_transactions
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result.model_copy(update={
        "affected_card_transactions": card,
        "affected_bank_transactions": bank,
        "merchants_updated": 1 + len(others),
    })


def similar_merchants(db: Session, merchant_key: str, limit: int = 50) -> SimilarMerchants:
    """Merchants whose descriptions look like variants of this one, and a suggestion.

    Comparison is pairwise (never transitive) against every merchant in reports. People
    paid by PIX match only on the identical printed name.
    """
    merchants = categorization_queue(db, status="all", limit=1_000_000).merchants
    target = next((m for m in merchants if m.merchant_key == merchant_key), None)
    if target is None:
        raise NotFoundError("Unknown merchant")
    family = merchant_family(merchant_key)
    scored = []
    for other in merchants:
        if other.merchant_key == merchant_key:
            continue
        score = similarity(family, merchant_family(other.merchant_key))
        if score:
            scored.append((score, other))
    scored.sort(key=lambda item: (-item[0], not item[1].reviewed,
                                  -item[1].total_centavos, item[1].merchant_key))

    suggestion = None
    # "Sem categoria" is never a useful suggestion (a merchant reviewed only for treatment).
    reviewed = [(score, other) for score, other in scored
                if other.reviewed and other.category_id != UNASSIGNED]
    if reviewed:
        best = reviewed[0][0]
        top = [other for score, other in reviewed if score == best]
        votes = Counter(other.category_id for other in top)
        category_id = min(votes.items(), key=lambda item: (-item[1], item[0]))[0]
        source = next(other for other in top if other.category_id == category_id)
        bank_sources = [o for o in top if "bank" in o.sources and o.treatment is not None]
        suggested_treatment = None
        if "bank" in target.sources and bank_sources:
            suggested_treatment = Counter(o.treatment for o in bank_sources).most_common(1)[0][0]
        suggestion = CategorySuggestion(
            category_id=category_id, category=source.category, treatment=suggested_treatment,
            based_on_merchant_key=source.merchant_key,
            based_on_description=source.description,
        )
    return SimilarMerchants(
        merchant_key=merchant_key,
        suggestion=suggestion,
        merchants=[
            SimilarMerchant(**other.model_dump(), score=round(score, 3),
                            preselected=preselect(score) and not other.reviewed)
            for score, other in scored[:limit]
        ],
    )
