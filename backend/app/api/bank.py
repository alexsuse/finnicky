"""Checking-account month, combined month and categorization routes (RPT-02).

FND-03 stubs: the contracts are final; RPT-02 implements the bodies.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    BankMonthDetail,
    CategorizationQueue,
    CombinedMonth,
    MerchantClassificationRequest,
    MerchantClassificationResult,
    OwnerTreatment,
    Treatment,
)
from app.auth.security import get_db, require_csrf, require_session

router = APIRouter(prefix="/api", tags=["bank"])

MonthPath = Annotated[str, Path(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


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
    raise HTTPException(501, "Bank months are not available yet")


@router.get(
    "/overview/{month}",
    response_model=CombinedMonth,
    dependencies=[Depends(require_session)],
)
def overview(month: MonthPath, db: Session = Depends(get_db)):
    """Card + bank month. 404 when neither a card bill nor a bank statement covers it."""
    raise HTTPException(501, "Combined months are not available yet")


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
    raise HTTPException(501, "Categorization is not available yet")


@router.post(
    "/merchant-classifications",
    response_model=MerchantClassificationResult,
    dependencies=[Depends(require_csrf)],
)
def classify_merchant(payload: MerchantClassificationRequest, db: Session = Depends(get_db)):
    """Set the merchant's category and/or bank treatment, merchant-wide (D12, D16)."""
    raise HTTPException(501, "Categorization is not available yet")


__all__ = ["router", "OwnerTreatment"]
