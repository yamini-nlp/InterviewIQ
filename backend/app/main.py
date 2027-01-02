from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from contextlib import asynccontextmanager
import asyncio
import hmac
import time
import uuid
import logging
import re

from app.database import connect_db, close_db, start_reconnect_if_needed
from app.core.redis_client import connect_redis, close_redis
from app.core.logging_config import configure_logging, set_request_id, set_user_id
from app.core.exceptions import register_exception_handlers
from app.core import metrics
from app.routers import questions, evaluate, simulate, reports, integrity
from app.routers import mlim, sessions, privacy
from app.auth.router import router as auth_router
from app.config import settings
from app.services.retention_service import retention_loop

configure_logging()
logger = logging.getLogger(__name__)

_PROCESS_START_TIME = time.time()
_APP_VERSION = "3.2.0"
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if (
        settings.environment == "production"
        and not settings.proxy_shared_secret
        and settings.backend_proxy_hops <= 0
    ):
        logger.warning(
            "PROXY_SHARED_SECRET and BACKEND_PROXY_HOPS are unset: client IPs cannot be "
            "trusted behind a proxy, so sign-in limits fall back to per-email limits"
        )
    await connect_db()
    start_reconnect_if_needed()
    await connect_redis()
    retention_task = asyncio.create_task(retention_loop())
    yield
    retention_task.cancel()
    await close_db()
    await close_redis()


_IS_DEVELOPMENT = settings.environment == "development"

app = FastAPI(
    title="InterviewIQ API",
    version=_APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs" if _IS_DEVELOPMENT else None,
    redoc_url="/redoc" if _IS_DEVELOPMENT else None,
    openapi_url="/openapi.json" if _IS_DEVELOPMENT else None,
)

register_exception_handlers(app)

origins = [o.strip() for o in settings.allowed_origins.split(",")]
hosts = [h.strip() for h in settings.allowed_hosts.split(",")]

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=hosts,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    supplied_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_id if _REQUEST_ID_RE.fullmatch(supplied_id) else str(uuid.uuid4())
    set_request_id(request_id)
    set_user_id(None)
    start_time = time.perf_counter()
    response: Response = None
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        duration = time.perf_counter() - start_time
        route = request.scope.get("route")
        route_path = route.path if route is not None else "unmatched"
        try:
            metrics.record_request(request.method, route_path, status_code, duration)
        except Exception:
            logger.warning("Failed to record request metrics", exc_info=True)
        if response is not None:
            response.headers["X-Request-ID"] = request_id


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


app.include_router(auth_router)
app.include_router(questions.router)
app.include_router(evaluate.router)
app.include_router(simulate.router)
app.include_router(reports.router)
app.include_router(mlim.router)
app.include_router(integrity.router)
app.include_router(sessions.router)
app.include_router(privacy.router)


if settings.metrics_enabled:
    @app.get("/metrics")
    async def get_metrics(request: Request):
        if settings.metrics_token:
            supplied = request.headers.get("authorization", "")
            expected = f"Bearer {settings.metrics_token}"
            if not hmac.compare_digest(supplied.encode(), expected.encode()):
                return PlainTextResponse("Not found", status_code=404)
        elif not _IS_DEVELOPMENT:
            return PlainTextResponse("Not found", status_code=404)
        return PlainTextResponse(
            metrics.render_prometheus_text(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )


@app.get("/health")
async def health():
    from app.database import get_db
    from app.core.redis_client import get_redis
    db_ok = get_db() is not None
    redis_ok = get_redis() is not None
    groq_configured = bool(settings.groq_api_key)
    uptime_seconds = time.time() - _PROCESS_START_TIME
    return {
        "status": "ok" if db_ok else "degraded",
        "db": db_ok,
        "redis": redis_ok,
        "version": _APP_VERSION,
        "groq_configured": groq_configured,
        "uptime_seconds": round(uptime_seconds, 3),
    }


@app.get("/ready")
async def ready():
    from app.database import get_db

    db = get_db()
    db_ok = False
    if db is not None:
        try:
            await asyncio.wait_for(db.command("ping"), timeout=2.0)
            db_ok = True
        except Exception as e:
            logger.warning(f"Readiness check failed: {e}")
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={"status": "ready" if db_ok else "unavailable", "db": db_ok},
    )
