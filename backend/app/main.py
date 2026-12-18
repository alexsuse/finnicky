from os import getenv
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.api.auth import router as auth_router
from app.api.bank import router as bank_router
from app.api.finance import router as finance_router
from app.api.imports import ImportConfig
from app.api.imports import router as imports_router
from app.api.schemas import ErrorResponse, HistoryRange, MonthlyDetail, MonthlyHistory
from app.auth.rate_limit import LoginRateLimiter
from app.auth.security import require_session
from app.finance.bank import history_point, history_range
from app.reporting.service import detail
from app.storage.database import DEMO_PATH, make_engine
from app.storage.models import Category

Month = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
MAX_HISTORY_MONTHS = 120


def create_app(engine=None, *, import_config=None):
    database_path, inbox, archive, account = (
        getenv("FINNICKY_DATABASE"),
        getenv("FINNICKY_INBOX"),
        getenv("FINNICKY_ARCHIVE"),
        getenv("FINNICKY_IMPORT_ACCOUNT"),
    )
    if import_config is None and any((inbox, archive, account)):
        if not all((database_path, archive, account)):
            raise RuntimeError(
                "Configure archive, account, and database together; the inbox is optional"
            )
        if Path(database_path).resolve() == DEMO_PATH.resolve():
            raise RuntimeError("Import mode requires a dedicated database")
        if inbox and Path(inbox).resolve() == Path(archive).resolve():
            raise RuntimeError("Inbox and archive must use separate directories")
        import_config = ImportConfig(Path(inbox) if inbox else None, Path(archive), account)
    elif import_config is not None:
        inbox_dir, archive_dir, account_key = import_config
        import_config = ImportConfig(
            Path(inbox_dir) if inbox_dir else None, Path(archive_dir), account_key
        )
    app = FastAPI(
        title="Finnicky synthetic demo",
        version="0.1.0",
        responses={
            400: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    database = engine if engine is not None else make_engine()
    app.state.database = database
    app.state.rate_limiter = LoginRateLimiter()
    app.state.import_config = import_config
    app.state.scan_lock = Lock()
    app.include_router(auth_router)
    app.include_router(imports_router)
    app.include_router(finance_router)
    app.include_router(bank_router)

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {"code": str(exc.status_code), "message": str(exc.detail), "details": []}
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, exc):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Invalid request",
                    "details": [".".join(str(x) for x in err["loc"]) for err in exc.errors()],
                }
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": "import" if import_config else "synthetic-demo"}

    @app.get(
        "/api/months/range",
        response_model=HistoryRange,
        dependencies=[Depends(require_session)],
    )
    def history_months_range():
        with Session(database) as session:
            first, last = history_range(session)
        return HistoryRange(first_month=first, last_month=last, max_months=MAX_HISTORY_MONTHS)

    @app.get("/api/months", response_model=MonthlyHistory, dependencies=[Depends(require_session)])
    def history(
        from_month: Month = "2026-10", to_month: Month = "2026-12",
        category_id: str | None = None,
    ):
        def ordinal(value):
            year, month = map(int, value.split("-"))
            return year * 12 + month - 1

        start, end = ordinal(from_month), ordinal(to_month)
        if start > end or end - start >= MAX_HISTORY_MONTHS:
            raise HTTPException(
                400, f"Use an ordered range of at most {MAX_HISTORY_MONTHS} months"
            )
        with Session(database) as session:
            category_name = None
            if category_id is not None:
                category = session.get(Category, category_id)
                if category is None:
                    raise HTTPException(422, "Unknown category")
                category_name = category.name
            points = [
                history_point(session, f"{index // 12:04}-{index % 12 + 1:02}", category_id)
                for index in range(start, end + 1)
            ]
        return MonthlyHistory(category_id=category_id, category=category_name, months=points)

    @app.get(
        "/api/months/{month}",
        response_model=MonthlyDetail,
        dependencies=[Depends(require_session)],
    )
    def monthly(
        month: str, cardholder_id: str | None = None, category_id: str | None = None,
        card_id: str | None = None,
    ):
        import re

        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise HTTPException(422, "Invalid month; use YYYY-MM")
        with Session(database) as session:
            result = detail(session, month, cardholder_id, category_id, card_id=card_id)
        if result is None:
            raise HTTPException(404, "No accepted statement for this month")
        return result

    @app.get("/api/{unknown:path}", include_in_schema=False)
    def unknown_api(unknown: str):
        raise HTTPException(404, "Unknown API route")

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = create_app()
