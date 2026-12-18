"""Checking-account month, combined month and categorization routes (RPT-02).

Contracts from FND-03; logic lives in app.finance.bank.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    BankMonthDetail,
    BankPeriod,
    CategorizationQueue,
    CombinedMonth,
    CombinedPeriod,
    MerchantClassificationRequest,
    MerchantClassificationResult,
    MerchantTransactions,
    MerchantTransactionsRequest,
    OwnerTreatment,
    SimilarMerchants,
    SimilarMerchantsRequest,
    Treatment,
)
from app.auth.security import get_db, require_csrf, require_session
from app.finance import bank as service
from app.finance import period as period_service
from app.finance.service import InvalidReferenceError, NotFoundError

router = APIRouter(prefix="/api", tags=["bank"])

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
MonthPath = Annotated[str, Path(pattern=MONTH_PATTERN)]
MonthQuery = Annotated[str, Query(pattern=MONTH_PATTERN)]


@router.get(
    "/overview",
    response_model=CombinedPeriod,
    dependencies=[Depends(require_session)],
)
def overview_period(from_month: MonthQuery, to_month: MonthQuery, db: Session = Depends(get_db)):
    """Card + bank over an inclusive range of months (D23).

    400 for a reversed range or one over 120 months; 404 when every month is missing.
    """
    try:
        result = period_service.combined_period_view(db, from_month, to_month)
    except period_service.PeriodError as exc:
        raise HTTPException(400, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "No card bill or checking-account statement covers this period")
    return result


@router.get(
    "/bank",
    response_model=BankPeriod,
    dependencies=[Depends(require_session)],
)
def bank_period(
    from_month: MonthQuery,
    to_month: MonthQuery,
    category_id: str | None = None,
    treatment: Treatment | None = None,
    db: Session = Depends(get_db),
):
    """Checking-account rows posted in an inclusive range of months (D23).

    400 for a reversed or too long range; 404 when no month has a statement or rows.
    """
    try:
        result = period_service.bank_period(
            db, from_month, to_month, category_id=category_id, treatment=treatment
        )
    except period_service.PeriodError as exc:
        raise HTTPException(400, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "No checking-account statement covers this period")
    return result


@router.get(
    "/bank/months/{month}",
    response_model=BankMonthDetail,
    dependencies=[Depends(require_session)],
)
def bank_month(
    month: MonthPath,
    category_id: str | None = None,
    treatment: Treatment | None = None,
    db: Session = Depends(get_db),
):
    """Rows posted in the month. 404 when no accepted statement covers the month."""
    result = service.bank_month(db, month, category_id=category_id, treatment=treatment)
    if result is None:
        raise HTTPException(404, "No checking-account statement covers this month")
    return result


@router.get(
    "/overview/{month}",
    response_model=CombinedMonth,
    dependencies=[Depends(require_session)],
)
def overview(month: MonthPath, db: Session = Depends(get_db)):
    """Card + bank month. 404 when neither a card bill nor a bank statement covers it."""
    result = service.combined_month(db, month)
    if result is None:
        raise HTTPException(404, "No card bill or checking-account statement covers this month")
    return result


@router.get(
    "/categorization/merchants",
    response_model=CategorizationQueue,
    dependencies=[Depends(require_session)],
)
def categorization_queue(
    status: Literal["pending", "all"] = "pending",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    db: Session = Depends(get_db),
):
    """Merchants by total impact; pending = no owner category or treatment rule yet."""
    return service.categorization_queue(db, status=status, limit=limit)


@router.post(
    "/merchant-classifications",
    response_model=MerchantClassificationResult,
    dependencies=[Depends(require_csrf)],
)
def classify_merchant(payload: MerchantClassificationRequest, db: Session = Depends(get_db)):
    """Set the merchant's category and/or bank treatment, merchant-wide (D12, D16)."""
    try:
        return service.classify_merchants(
            db, payload.merchant_key, also_merchant_keys=payload.also_merchant_keys,
            category_id=payload.category_id, treatment=payload.treatment,
        )
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidReferenceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post(
    "/merchant-transactions",
    response_model=MerchantTransactions,
    dependencies=[Depends(require_csrf)],
)
def merchant_transactions(payload: MerchantTransactionsRequest, db: Session = Depends(get_db)):
    """Preview the rows a classification of the merchant would change (read-only).

    POST only so the merchant key stays in the body and out of URLs and access logs.
    """
    try:
        return service.merchant_transactions(db, payload.merchant_key, payload.limit)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post(
    "/merchant-similar",
    response_model=SimilarMerchants,
    dependencies=[Depends(require_csrf)],
)
def similar_merchants(payload: SimilarMerchantsRequest, db: Session = Depends(get_db)):
    """Merchants that look like variants of this one, and a category suggestion (D18).

    Read-only. POST only so the merchant key stays in the body and out of access logs.
    """
    try:
        return service.similar_merchants(db, payload.merchant_key, payload.limit)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


__all__ = ["router", "OwnerTreatment"]
