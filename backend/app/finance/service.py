from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import CardholderView, CardView, CategoryView, TransactionView
from app.reporting.service import to_transaction_view
from app.storage.models import Card, Cardholder, Category, CategoryOverride, Transaction


class NotFoundError(Exception):
    """Raised when a target entity does not exist."""


class InvalidReferenceError(Exception):
    """Raised when a referenced category or cardholder does not exist."""


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def update_transaction_category(
    db: Session,
    transaction_id: str,
    category_id: str,
    now: datetime | None = None,
) -> TransactionView:
    """Persist a manual category override and update the transaction's category."""
    tx = db.get(Transaction, transaction_id)
    if tx is None:
        raise NotFoundError("Transaction not found")

    category = db.get(Category, category_id)
    if category is None:
        raise InvalidReferenceError("Unknown category")

    timestamp = _utc_now(now)
    override = db.get(CategoryOverride, transaction_id)
    if override is None:
        db.add(
            CategoryOverride(
                transaction_id=transaction_id,
                category_id=category_id,
                updated_at=timestamp,
            )
        )
    else:
        override.category_id = category_id
        override.updated_at = timestamp

    tx.category_id = category_id
    db.commit()

    row = db.execute(
        select(Transaction, Card, Cardholder, Category)
        .outerjoin(Card, Transaction.card_id == Card.id)
        .outerjoin(Cardholder, Card.holder_id == Cardholder.id)
        .join(Category, Transaction.category_id == Category.id)
        .where(Transaction.id == transaction_id)
    ).one()
    return to_transaction_view(*row)


def reapply_category_overrides(db: Session, statement_id: str | None = None) -> int:
    """Reapply durable category overrides onto transactions (e.g. after reimport)."""
    query = select(Transaction, CategoryOverride).join(
        CategoryOverride, Transaction.id == CategoryOverride.transaction_id
    )
    if statement_id is not None:
        query = query.where(Transaction.statement_id == statement_id)

    updated = 0
    for tx, override in db.execute(query):
        if tx.category_id != override.category_id:
            tx.category_id = override.category_id
            updated += 1
    if updated:
        db.commit()
    return updated


def update_card_cardholder(
    db: Session,
    card_id: str,
    holder_id: str | None,
    *,
    is_virtual: bool = False,
    printed_holder_card_id: str | None = None,
) -> CardView:
    """Explicitly assign or unassign a cardholder on a card."""
    card = db.get(Card, card_id)
    if card is None:
        raise NotFoundError("Card not found")
    if sum((is_virtual, holder_id is not None, printed_holder_card_id is not None)) > 1:
        raise InvalidReferenceError("Choose one type of cardholder assignment")

    if printed_holder_card_id is not None:
        source = db.get(Card, printed_holder_card_id)
        if (
            source is None or source.account_id != card.account_id
            or not source.printed_holder or not source.printed_holder.strip()
            or source.is_virtual
        ):
            raise InvalidReferenceError("Printed cardholder is unavailable")
        holder_id = str(uuid4())
        holder_name = source.printed_holder.strip()
        db.add(Cardholder(id=holder_id, display_name=holder_name))
        db.flush()
    elif holder_id is not None:
        holder = db.get(Cardholder, holder_id)
        if holder is None:
            raise InvalidReferenceError("Unknown cardholder")
        holder_name = holder.display_name
    else:
        holder_name = "Cartão virtual" if is_virtual else "Sem titular"

    card.holder_id = holder_id
    card.is_virtual = is_virtual
    db.commit()

    return CardView(
        id=card.id,
        account_id=card.account_id,
        last4=card.last4,
        holder_id=card.holder_id,
        cardholder=holder_name,
        is_virtual=card.is_virtual,
    )


def list_categories(db: Session) -> list[CategoryView]:
    """Return all categories ordered by display name."""
    rows = db.scalars(select(Category).order_by(Category.name, Category.id)).all()
    return [CategoryView(id=row.id, name=row.name) for row in rows]


def list_cardholders(db: Session) -> list[CardholderView]:
    """Return all cardholders ordered by display name."""
    rows = db.scalars(
        select(Cardholder).order_by(Cardholder.display_name, Cardholder.id)
    ).all()
    return [CardholderView(id=row.id, display_name=row.display_name) for row in rows]
