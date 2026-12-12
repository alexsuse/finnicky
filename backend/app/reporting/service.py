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
        merchant_key=row.merchant_key,
        amount_centavos=row.amount_centavos,
        kind=row.kind,
        category_id=cat.id,
        category=cat.name,
        card_id=card.id if card else None,
        card_last4=card.last4 if card else None,
        card_printed_holder=card.printed_holder if card else None,
        card_is_virtual=card.is_virtual if card else False,
        cardholder_id=person_id,
        cardholder=person_name,
        installment_current=row.installment_current,
        installment_total=row.installment_total,
    )


def detail(
    session: Session, month: str, holder: str | None = None, category: str | None = None,
    *, card_id: str | None = None,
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
    if card_id is not None:
        query = query.where(
            Transaction.card_id.is_(None) if card_id == "unassigned"
            else Transaction.card_id == card_id
        )
    transactions = []
    categories = defaultdict(int)
    holders = defaultdict(int)
    cards = defaultdict(int)
    for row, card, person, cat in session.execute(query):
        view = to_transaction_view(row, card, person, cat)
        transactions.append(view)
        categories[(cat.id, cat.name)] += row.amount_centavos
        holders[(view.cardholder_id, view.cardholder)] += row.amount_centavos
        label = "Sem cartão"
        if card is not None:
            label = f"Final {card.last4}"
            printed_or_assigned = "Cartão virtual" if card.is_virtual else (
                person.display_name if person else card.printed_holder
            )
            if printed_or_assigned:
                label = f"{label} · {printed_or_assigned}"
        cards[(view.card_id, label)] += row.amount_centavos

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
        filters_applied=any(value is not None for value in (holder, category, card_id)),
        categories=breakdown(categories),
        cardholders=breakdown(holders),
        cards=breakdown(cards),
        transactions=transactions,
    )
