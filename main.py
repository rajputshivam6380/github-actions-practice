# For testing purpose
# Hello Shivam
from contextlib import asynccontextmanager
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from app.core.config import settings
from app.core.rate_limiter import limiter
import asyncio
from fastapi import FastAPI, Request, Depends
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import Base, SessionLocal, engine, get_db
from app import models
from app.services.salary_service import salary_service
from app.services.transaction_service import transaction_service
from app.routers import user_router, auth_router, admin_router
from app.routers.auth_router import get_current_user
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exceptions import RequestValidationError
from app.middleware.standard_response import StandardResponseMiddleware
from app.core.response import standard_response
import logging
import os
from fnmatch import fnmatch
from fastapi import UploadFile, File, HTTPException
from fastapi.staticfiles import StaticFiles
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
ALLOWED_PDF_TYPE = "application/pdf"
from app.routers import transaction_router
from app.routers import budget_router
from app.routers import salary_router
from app.routers import dashboard_router
from app.routers import account_router
from app.routers import reports_router
from app.routers import statement_router
from app.routers import bank_link_router
from app.routers import payment_router
from app.routers import feature_router
from app.routers import work_calendar_router
from app.routers import leave_overtime_router
from app.routers import notification_deduction_router
from app.routers import savings_goal_router
from app.routers import activity_router
from app.routers import notifications_router
from app.utils.activity_cleanup import cleanup_stale_sessions
logger = logging.getLogger(__name__)

API_V1_COMMON_PREFIX = "/api/v1"

async def _salary_auto_credit_scheduler():
    while True:
        db = SessionLocal()
        try:
            updated = salary_service.process_due_auto_credits(db)
            if updated:
                logger.info("Auto-credited %s due salary record(s).", updated)
        except Exception as exc:
            logger.warning("Salary auto-credit scheduler error: %s", exc)
        finally:
            db.close()
        await asyncio.sleep(3600)


async def _stale_session_cleanup_scheduler():
    while True:
        db = SessionLocal()
        try:
            closed = cleanup_stale_sessions(db, stale_minutes=5)
            if closed:
                logger.info("Closed %s stale user activity session(s).", closed)
        except Exception as exc:
            logger.warning("Stale session cleanup error: %s", exc)
        finally:
            db.close()
        await asyncio.sleep(300)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    init_db = SessionLocal()
    try:
        transaction_service.ensure_default_payment_methods(init_db)
    finally:
        init_db.close()
    scheduler_task = asyncio.create_task(_salary_auto_credit_scheduler())
    cleanup_task = asyncio.create_task(_stale_session_cleanup_scheduler())
    try:
        yield
    finally:
        scheduler_task.cancel()
        cleanup_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        engine.dispose()

app = FastAPI(title="Finsmart backend", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_middleware(StandardResponseMiddleware)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
):
    message = (
        exc.detail
        if isinstance(exc.detail, str)
        else "Request failed"
    )

    body = standard_response(
        success=False,
        status_code=exc.status_code,
        message=message,
        error={
            "code": "HTTP_ERROR",
            "details": (
                exc.detail
                if not isinstance(exc.detail, str)
                else None
            ),
        },
    )

    return JSONResponse(
        status_code=exc.status_code,
        content=body,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    details = [
        {
            "field": ".".join(str(part) for part in error["loc"]),
            # "message": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]

    body = standard_response(
        success=False,
        status_code=422,
        message="Validation error",
        error={
            "code": "VALIDATION_ERROR",
            "details": details,
        },
    )

    return JSONResponse(
        status_code=422,
        content=body,
    )


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exception_handler(
    request: Request,
    exc: RateLimitExceeded,
):
    body = standard_response(
        success=False,
        status_code=429,
        message="Too many requests. Please try again shortly.",
        error={
            "code": "RATE_LIMIT_EXCEEDED",
            "details": str(exc.detail),
        },
    )
    return JSONResponse(
        status_code=429,
        content=body,
    )


@app.exception_handler(Exception)
async def unexpected_exception_handler(
    request: Request,
    exc: Exception,
):
    logger.exception(
        "Unhandled exception on %s",
    )

    body = standard_response(
        success=False,
        status_code=500,
        message="Internal Server Error",
        error={
            "code": "INTERNAL_SERVER_ERROR",
            "details": None,
        },
    )

    return JSONResponse(
        status_code=500,
        content=body,
    )


_cors_origins = (
    ["*"]
    if settings.CORS_ORIGINS.strip() == "*"
    else [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(user_router.user_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(auth_router.auth_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(admin_router.admin_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(transaction_router.transaction_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(budget_router.budget_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(notification_deduction_router.deduction_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(notification_deduction_router.notification_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(salary_router.salary_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(dashboard_router.dashboard_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(account_router.account_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(reports_router.report_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(statement_router.statement_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(bank_link_router.bank_link_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(payment_router.payment_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(feature_router.feature_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(work_calendar_router.work_calendar_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(leave_overtime_router.leave_overtime_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(savings_goal_router.savings_goal_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(activity_router.activity_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(activity_router.admin_analytics_router, prefix=API_V1_COMMON_PREFIX)
app.include_router(notifications_router.notification_router, prefix=API_V1_COMMON_PREFIX)
os.makedirs("uploads/avatars", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")


@app.get("/")
def home():
    return {"message": "This is the finsmart backend"}

@app.get(
    "/health",
    tags=["Health"],
    dependencies=[Depends(get_current_user)],
)
def db_check(
    db: Session = Depends(get_db),
):
    """
    Database connectivity check.

    Restricted to administrators to prevent database information
    leakage to unauthenticated callers.
    """

    try:
        result = db.execute(
            text("SELECT 1;")
        ).fetchone()

        if result and result[0] == 1:
            db_kind = (
                "PostgreSQL"
                if "postgres" in settings.DATABASE_URL
                else "SQLite" if settings.DATABASE_URL.startswith("sqlite") else "MySQL"
            )
            return {
                "status": "connected",
                "database": db_kind,
                "message": "Database connectivity is fully functional!",
            }

    except Exception as e:
        return {
            "status": "failed",
            "message": str(e),
        }

    return {
        "status": "failed",
        "message": "Database connectivity check failed.",
    }
