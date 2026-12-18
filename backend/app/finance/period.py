"""Combined and checking-account periods: an inclusive range of months (D23).

A period is the union of its months. Card bills count in their due month and bank rows in
their posting month (D01, D13), so every counted row belongs to exactly one month and period
totals equal the sum of the monthly combined totals (D14). What does not add up month by
month is handled explicitly:

- amounts due are listed per bill and never summed (a carried balance appears in two bills);
- unreviewed merchants are a set union, not a sum of monthly counts;
- months without a source are listed as missing, never counted as zero;
- a bank month is "partial" when accepted statements cover only some of its days.

Design and measurements: docs/period-selection-study.md. All amounts are integer centavos.
Never log descriptions or amounts from here.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    BankPeriod,
    BankPeriodMonth,
    BankStatementSummary,
    Breakdown,
    CombinedTransactionView,
    PeriodBillView,
    PeriodMonthView,
    PeriodPaymentView,
)
from app.api.schemas import CombinedPeriod as CombinedPeriodSchema
from app.finance.bank import (
    ACCEPTED,
    CARD_PAYMENT,
    _breakdown,
    _interleave,
    _month_bounds,
    _ruled_keys,
    bank_month,
)
from app.reporting.service import detail as card_month_detail
from app.storage.models import BankStatement, BankTransaction, Category, Statement, Transaction

MAX_MONTHS = 120  # Same bound as GET /api/months.

Coverage = Literal["full", "partial", "missing"]
Status = Literal["complete", "partial", "missing"]


class PeriodError(ValueError):
    """Reversed, malformed or too long period."""


def month_range(from_month: str, to_month: str) -> list[str]:
    """Inclusive list of YYYY-MM keys; at most MAX_MONTHS."""
    try:
        start = _ordinal(from_month)
        end = _ordinal(to_month)
    except ValueError as exc:
        raise PeriodError("Use YYYY-MM months") from exc
    if start > end or end - start >= MAX_MONTHS:
        raise PeriodError(f"Use an ordered range of at most {MAX_MONTHS} months")
    return [f"{index // 12:04}-{index % 12 + 1:02}" for index in range(start, end + 1)]


def _ordinal(month: str) -> int:
    year, mon = month.split("-")
    if len(year) != 4 or len(mon) != 2 or not 1 <= int(mon) <= 12:
        raise ValueError(month)
    return int(year) * 12 + int(mon) - 1


@dataclass(frozen=True)
class PeriodMonth:
    """One month inside the period, with the same null-for-missing rules as the history."""

    month: str
    card_spending: int | None  # None: no accepted bill due this month.
    bank_expense: int | None  # None: no accepted statement covers the month.
    bank_income: int | None
    bank_coverage: Coverage

    @property
    def status(self) -> Status:
        sources = (self.card_spending is not None) + (self.bank_expense is not None)
        return ("missing", "partial", "complete")[sources]


@dataclass(frozen=True)
class PeriodBill:
    """A card bill due inside the period. Amounts due are shown per bill, never summed."""

    statement_id: str
    month: str
    due_date: date
    amount_due: int
    paid_on: date | None  # Linked payment (D15), wherever it posted; None if not linked.
    paid: int | None
    payment_in_period: bool


@dataclass(frozen=True)
class PeriodPayment:
    """A linked card payment posted inside the period; its bill may be due outside it."""

    card_statement_id: str
    card_month: str
    amount_due: int
    paid: int
    paid_on: date
    bill_in_period: bool


@dataclass(frozen=True)
class CombinedPeriod:
    from_month: str
    to_month: str
    months: list[PeriodMonth]
    card_spending: int
    bank_expense: int
    bank_income: int
    bank_transfer: int
    card_payment: int
    categories: list[Breakdown]
    bills: list[PeriodBill]
    payments: list[PeriodPayment]
    unreviewed_merchants: int
    transactions: list[CombinedTransactionView] | None

    @property
    def spending(self) -> int:
        return self.card_spending + self.bank_expense

    @property
    def income(self) -> int:
        return self.bank_income

    @property
    def net(self) -> int:
        return self.income - self.spending

    @property
    def missing_card_months(self) -> list[str]:
        return [m.month for m in self.months if m.card_spending is None]

    @property
    def missing_bank_months(self) -> list[str]:
        return [m.month for m in self.months if m.bank_expense is None]

    @property
    def partial_bank_months(self) -> list[str]:
        return [m.month for m in self.months if m.bank_coverage == "partial"]

    @property
    def status(self) -> Status:
        statuses = {m.status for m in self.months}
        if statuses == {"complete"}:
            return "complete"
        return "missing" if statuses == {"missing"} else "partial"


def _bank_coverage(
    months: list[str], periods: list[tuple[date, date]], row_months: set[str]
) -> dict[str, Coverage]:
    """full when accepted statements cover every day of the month (any account).

    Like bank_month, a month counts as covered when a statement overlaps it or rows posted in
    it; "partial" marks the overlap of only some days (e.g. an export ending on the 10th).
    """
    result: dict[str, Coverage] = {}
    for month in months:
        first, last = _month_bounds(month)
        clipped = sorted(
            (max(start, first), min(end, last))
            for start, end in periods
            if start <= last and end >= first
        )
        if not clipped:
            result[month] = "partial" if month in row_months else "missing"
            continue
        reached = first - timedelta(days=1)
        for start, end in clipped:
            if start > reached + timedelta(days=1):
                break
            reached = max(reached, end)
        result[month] = "full" if reached >= last else "partial"
    return result


def combined_period(
    db: Session, from_month: str, to_month: str, *, include_transactions: bool = False
) -> CombinedPeriod:
    """Combined totals for an inclusive range of months, with range queries.

    The totals use one grouped query per source instead of one report per month. The
    timeline, when requested, is the concatenation of each month's combined timeline (the
    bill due that month interleaved with the rows posted that month), so a period never
    re-sorts purchases across bills and never invents a year for undated installments.
    """
    months = month_range(from_month, to_month)
    first, _ = _month_bounds(months[0])
    _, last = _month_bounds(months[-1])
    in_range = (months[0], months[-1])

    # Card bills by due month: spending and categories per month in one grouped query.
    bills = db.scalars(
        select(Statement)
        .where(Statement.month.between(*in_range), Statement.status == ACCEPTED)
        .order_by(Statement.month, Statement.due_date, Statement.id)
    ).all()
    card_by_month: dict[str, int] = {bill.month: 0 for bill in bills}
    categories: dict[tuple[str, str], int] = defaultdict(int)
    for month, cat_id, cat_name, amount in db.execute(
        select(Statement.month, Category.id, Category.name, func.sum(Transaction.amount_centavos))
        .join(Statement, Transaction.statement_id == Statement.id)
        .join(Category, Transaction.category_id == Category.id)
        .where(Statement.month.between(*in_range), Statement.status == ACCEPTED)
        .group_by(Statement.month, Category.id, Category.name)
    ):
        card_by_month[month] += amount
        categories[(cat_id, cat_name)] += amount

    # Bank rows by posting month and treatment in one grouped query.
    sums: dict[tuple[str, str], int] = defaultdict(int)
    transfer = 0
    for month, treatment, cat_id, cat_name, amount, absolute in db.execute(
        select(
            BankTransaction.month, BankTransaction.treatment, Category.id, Category.name,
            func.sum(BankTransaction.amount_centavos),
            func.sum(func.abs(BankTransaction.amount_centavos)),
        )
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .join(Category, BankTransaction.category_id == Category.id)
        .where(BankTransaction.month.between(*in_range), BankStatement.status == ACCEPTED)
        .group_by(BankTransaction.month, BankTransaction.treatment, Category.id, Category.name)
    ):
        sums[(month, treatment)] += amount
        if treatment == "expense":
            categories[(cat_id, cat_name)] -= amount
        elif treatment == "transfer":
            transfer += absolute
    row_months = {month for month, _ in sums}
    periods = [
        (start, end)
        for start, end in db.execute(
            select(BankStatement.period_start, BankStatement.period_end).where(
                BankStatement.status == ACCEPTED,
                BankStatement.period_start <= last,
                BankStatement.period_end >= first,
            )
        )
    ]
    coverage = _bank_coverage(months, periods, row_months)

    points = []
    for month in months:
        bank_available = coverage[month] != "missing"
        points.append(PeriodMonth(
            month=month,
            card_spending=card_by_month.get(month),
            bank_expense=-sums[(month, "expense")] if bank_available else None,
            bank_income=sums[(month, "income")] if bank_available else None,
            bank_coverage=coverage[month],
        ))

    # Bills due in the period and payments posted in it (D15 links), from both ends.
    bill_ids = [bill.id for bill in bills]
    payment_rows = db.execute(
        select(BankTransaction, Statement)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .join(Statement, BankTransaction.card_statement_id == Statement.id)
        .where(
            BankTransaction.treatment == CARD_PAYMENT,
            BankStatement.status == ACCEPTED,
            (BankTransaction.month.between(*in_range)) | (Statement.id.in_(bill_ids)),
        )
        .order_by(BankTransaction.posted_date, BankTransaction.id)
    ).all()
    paid_by_bill = {bill.id: row for row, bill in payment_rows}
    period_bills = []
    for bill in bills:
        row = paid_by_bill.get(bill.id)
        period_bills.append(PeriodBill(
            statement_id=bill.id, month=bill.month, due_date=bill.due_date,
            amount_due=bill.amount_due_centavos,
            paid_on=row.posted_date if row else None,
            paid=-row.amount_centavos if row else None,
            payment_in_period=bool(row) and months[0] <= row.month <= months[-1],
        ))
    payments = [
        PeriodPayment(
            card_statement_id=bill.id, card_month=bill.month,
            amount_due=bill.amount_due_centavos, paid=-row.amount_centavos,
            paid_on=row.posted_date, bill_in_period=months[0] <= bill.month <= months[-1],
        )
        for row, bill in payment_rows
        if months[0] <= row.month <= months[-1]
    ]

    # Merchants: a set over the whole period, so a merchant seen in three months counts once.
    card_keys = db.scalars(
        select(Transaction.merchant_key)
        .join(Statement, Transaction.statement_id == Statement.id)
        .where(Statement.month.between(*in_range), Statement.status == ACCEPTED)
        .distinct()
    )
    bank_keys = db.scalars(
        select(BankTransaction.merchant_key)
        .join(BankStatement, BankTransaction.bank_statement_id == BankStatement.id)
        .where(
            BankTransaction.month.between(*in_range),
            BankStatement.status == ACCEPTED,
            BankTransaction.treatment != CARD_PAYMENT,
        )
        .distinct()
    )
    unreviewed = (set(card_keys) | set(bank_keys)) - _ruled_keys(db)

    transactions = None
    if include_transactions:
        transactions = []
        for month in months:
            transactions.extend(_interleave(card_month_detail(db, month), bank_month(db, month)))

    return CombinedPeriod(
        from_month=months[0],
        to_month=months[-1],
        months=points,
        card_spending=sum(card_by_month.values()),
        bank_expense=-sum(v for (_, t), v in sums.items() if t == "expense"),
        bank_income=sum(v for (_, t), v in sums.items() if t == "income"),
        bank_transfer=transfer,
        card_payment=-sum(v for (_, t), v in sums.items() if t == CARD_PAYMENT),
        categories=_breakdown(categories),
        bills=period_bills,
        payments=payments,
        unreviewed_merchants=len(unreviewed),
        transactions=transactions,
    )


# --- API views (D23) ----------------------------------------------------------------------

TIMELINE_MAX_MONTHS = 12  # Longer periods omit the row timeline (thousands of rows).


def combined_period_view(
    db: Session, from_month: str, to_month: str
) -> CombinedPeriodSchema | None:
    """GET /api/overview?from_month&to_month. None when every month is missing."""
    months = month_range(from_month, to_month)
    period = combined_period(
        db, from_month, to_month, include_transactions=len(months) <= TIMELINE_MAX_MONTHS
    )
    if period.status == "missing":
        return None
    return CombinedPeriodSchema(
        from_month=period.from_month,
        to_month=period.to_month,
        status=period.status,
        months=[
            PeriodMonthView(
                month=m.month,
                status=m.status,
                card_spending_centavos=m.card_spending,
                bank_expense_centavos=m.bank_expense,
                bank_income_centavos=m.bank_income,
                bank_coverage=m.bank_coverage,
            )
            for m in period.months
        ],
        missing_card_months=period.missing_card_months,
        missing_bank_months=period.missing_bank_months,
        partial_bank_months=period.partial_bank_months,
        card_spending_centavos=period.card_spending,
        bank_expense_centavos=period.bank_expense,
        bank_income_centavos=period.bank_income,
        bank_transfer_centavos=period.bank_transfer,
        card_payment_centavos=period.card_payment,
        spending_centavos=period.spending,
        income_centavos=period.income,
        net_centavos=period.net,
        categories=period.categories,
        bills=[
            PeriodBillView(
                card_statement_id=b.statement_id,
                card_month=b.month,
                due_date=b.due_date,
                amount_due_centavos=b.amount_due,
                paid_centavos=b.paid,
                paid_on=b.paid_on,
                payment_in_period=b.payment_in_period,
            )
            for b in period.bills
        ],
        payments=[
            PeriodPaymentView(
                card_statement_id=p.card_statement_id,
                card_month=p.card_month,
                amount_due_centavos=p.amount_due,
                paid_centavos=p.paid,
                paid_on=p.paid_on,
                bill_in_period=p.bill_in_period,
            )
            for p in period.payments
        ],
        unreviewed_merchants=period.unreviewed_merchants,
        transactions=period.transactions,
        transactions_omitted=period.transactions is None,
    )


def bank_period(
    db: Session,
    from_month: str,
    to_month: str,
    *,
    category_id: str | None = None,
    treatment: str | None = None,
) -> BankPeriod | None:
    """GET /api/bank?from_month&to_month: the month reports of the range, combined.

    Built from ``bank_month`` per month so a period of one month is exactly that month's
    Extrato. None when no month in the range has bank coverage.
    """
    months = month_range(from_month, to_month)
    reports = {
        month: bank_month(db, month, category_id=category_id, treatment=treatment)
        for month in months
    }
    if all(report is None for report in reports.values()):
        return None
    first, _ = _month_bounds(months[0])
    _, last = _month_bounds(months[-1])
    periods = [
        (start, end)
        for start, end in db.execute(
            select(BankStatement.period_start, BankStatement.period_end).where(
                BankStatement.status == ACCEPTED,
                BankStatement.period_start <= last,
                BankStatement.period_end >= first,
            )
        )
    ]
    row_months = {month for month, report in reports.items() if report is not None}
    coverage = _bank_coverage(months, periods, row_months)

    categories: dict[tuple[str, str], int] = defaultdict(int)
    statements: dict[str, BankStatementSummary] = {}
    transactions = []
    totals = defaultdict(int)
    points = []
    for month in months:
        report = reports[month]
        if report is None:
            points.append(BankPeriodMonth(
                month=month, coverage=coverage[month],
                income_centavos=None, expense_centavos=None, net_centavos=None,
            ))
            continue
        # A month report exists, so it is at least partially covered.
        month_coverage = "full" if coverage[month] == "full" else "partial"
        points.append(BankPeriodMonth(
            month=month, coverage=month_coverage,
            income_centavos=report.income_centavos,
            expense_centavos=report.expense_centavos,
            net_centavos=report.net_centavos,
        ))
        for key in ("income", "expense", "transfer", "card_payment"):
            totals[key] += getattr(report, f"{key}_centavos")
        for item in report.categories:
            categories[(item.id, item.label)] += item.amount_centavos
        for statement in report.statements:
            statements.setdefault(statement.id, statement)
        transactions.extend(report.transactions)
    return BankPeriod(
        from_month=months[0],
        to_month=months[-1],
        months=points,
        missing_months=[p.month for p in points if p.income_centavos is None],
        partial_months=[p.month for p in points if p.coverage == "partial"],
        statements=sorted(statements.values(), key=lambda s: (s.period_start, s.id)),
        income_centavos=totals["income"],
        expense_centavos=totals["expense"],
        transfer_centavos=totals["transfer"],
        card_payment_centavos=totals["card_payment"],
        net_centavos=totals["income"] - totals["expense"],
        filters_applied=category_id is not None or treatment is not None,
        categories=_breakdown(categories),
        transactions=transactions,
    )
