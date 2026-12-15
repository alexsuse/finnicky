from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CardholdersResponse,
    CardholderUpdateRequest,
    CardholderView,
    CardView,
    CategoriesResponse,
    CategoryUpdateRequest,
    CategoryUpdateResult,
    CategoryView,
)
from app.auth.security import get_db, require_csrf, require_session
from app.finance.merchants import merchant_key
from app.finance.service import (
    InvalidReferenceError,
    NotFoundError,
    list_cardholders,
    list_categories,
    update_card_cardholder,
    update_transaction_category,
)
from app.storage.models import AuthSession, Cardholder, Category

router = APIRouter(prefix="/api", tags=["finance"])


class CatalogName(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def checked_name(payload: CatalogName) -> str:
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Name is required")
    return name


@router.post(
    "/categories",
    response_model=CategoryView,
    status_code=201,
    dependencies=[Depends(require_csrf)],
    responses={409: {"description": "A category with the same name already exists"}},
)
def create_category(payload: CatalogName, db: Session = Depends(get_db)):
    name = checked_name(payload)
    # Names that differ only in case, accents or spacing are the same category.
    wanted = merchant_key(name)
    if any(merchant_key(existing) == wanted for existing in db.scalars(select(Category.name))):
        raise HTTPException(409, "A category with this name already exists")
    row = Category(id=str(uuid4()), name=" ".join(name.split()))
    db.add(row)
    db.commit()
    return CategoryView(id=row.id, name=row.name)


@router.post(
    "/cardholders",
    response_model=CardholderView,
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
def create_cardholder(payload: CatalogName, db: Session = Depends(get_db)):
    row = Cardholder(id=str(uuid4()), display_name=checked_name(payload))
    db.add(row)
    db.commit()
    return CardholderView(id=row.id, display_name=row.display_name)


@router.patch(
    "/transactions/{transaction_id}/category",
    response_model=CategoryUpdateResult,
)
def patch_transaction_category(
    transaction_id: str,
    payload: CategoryUpdateRequest,
    db: Session = Depends(get_db),
    _session: AuthSession = Depends(require_csrf),
):
    try:
        result = update_transaction_category(db, transaction_id, payload.category_id)
        return CategoryUpdateResult(
            transaction=result.transaction,
            merchant_key=result.merchant_key,
            category_id=result.category_id,
            affected_transactions=result.affected_transactions,
        )
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidReferenceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch(
    "/cards/{card_id}/cardholder",
    response_model=CardView,
)
def patch_card_cardholder(
    card_id: str,
    payload: CardholderUpdateRequest,
    db: Session = Depends(get_db),
    _session: AuthSession = Depends(require_csrf),
):
    try:
        return update_card_cardholder(
            db, card_id, payload.holder_id, is_virtual=payload.is_virtual,
            printed_holder_card_id=payload.printed_holder_card_id,
        )
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidReferenceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/categories", response_model=CategoriesResponse)
def get_categories(
    db: Session = Depends(get_db),
    _session: AuthSession = Depends(require_session),
):
    return CategoriesResponse(categories=list_categories(db))


@router.get("/cardholders", response_model=CardholdersResponse)
def get_cardholders(
    db: Session = Depends(get_db),
    _session: AuthSession = Depends(require_session),
):
    return CardholdersResponse(cardholders=list_cardholders(db))
