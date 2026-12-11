from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import Breakdown, MonthlyDetail, TransactionView
from app.storage.models import Card, Cardholder, Category, Statement, Transaction


def to_transaction_view(
    row: Transaction,
    card: Card | None,
    person: Cardholder | None,
    cat: Category,
) -> TransactionView:
    """Build a TransactionView from joined ORM rows."""
    person_id, person_name = (
        (person.id, person.display_name) if person else (None, "Sem titular")
    )
    return TransactionView(
        id=row.id,
        statement_id=row.statement_id,
        raw_date=row.raw_date,
        purchase_date=row.purchase_date,
        description=row.description,
        amount_centavos=row.amount_centavos,
        kind=row.kind,
        category_id=cat.id,
        category=cat.name,
        card_id=card.id if card else None,
        card_last4=card.last4 if card else None,
        cardholder_id=person_id,
        cardholder=person_name,
        installment_current=row.installment_current,
        installment_total=row.installment_total,
    )


def detail(
    session: Session, month: str, holder: str | None = None, category: str | None = None
) -> MonthlyDetail | None:
    statements = session.scalars(
        select(Statement).where(Statement.month == month, Statement.status == "accepted")
    ).all()
    if not statements:
        return None
    query = (
        select(Transaction, Card, Cardholder, Category)
        .outerjoin(Card, Transaction.card_id == Card.id)
        .outerjoin(Cardholder, Card.holder_id == Cardholder.id)
        .join(Category, Transaction.category_id == Category.id)
        .where(Transaction.statement_id.in_([s.id for s in statements]))
        .order_by(Transaction.source_row_key, Transaction.id)
    )
    if holder is not None:
        query = query.where(
            Cardholder.id.is_(None) if holder == "unassigned" else Cardholder.id == holder
        )
    if category is not None:
        query = query.where(Category.id == category)
    transactions = []
    categories = defaultdict(int)
    holders = defaultdict(int)
    for row, card, person, cat in session.execute(query):
        view = to_transaction_view(row, card, person, cat)
        transactions.append(view)
        categories[(cat.id, cat.name)] += row.amount_centavos
        holders[(view.cardholder_id, view.cardholder)] += row.amount_centavos

    def breakdown(values):
        return [
            Breakdown(id=key, label=label, amount_centavos=amount)
            for (key, label), amount in sorted(values.items(), key=lambda item: item[0][1])
        ]

    return MonthlyDetail(
        month=month,
        statement_count=len(statements),
        statement_amount_due_centavos=sum(s.amount_due_centavos for s in statements),
        spending_centavos=sum(t.amount_centavos for t in transactions),
        filters_applied=holder is not None or category is not None,
        categories=breakdown(categories),
        cardholders=breakdown(holders),
        transactions=transactions,
    )
