from fastapi import APIRouter, HTTPException, Request, Response, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.database import get_db
from app.auth.service import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.auth.dependencies import get_current_user
from app.core.rate_limiter import check_rate_limit
from app.core.logging_config import set_user_id
from app.core.login_throttle import clear_failures, ensure_not_locked, record_failure, throttle_key
from app.config import settings
from datetime import datetime, timezone, timedelta
from pymongo.errors import DuplicateKeyError
import hashlib
import hmac
import ipaddress
import logging
import uuid
import re

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

ACCESS_COOKIE = "iq_access_token"
REFRESH_COOKIE = "iq_refresh_token"

GENERIC_INVALID_CREDENTIALS_MESSAGE = "Incorrect email or password. Please try again."
EMAIL_TAKEN_MESSAGE = "This email is already registered. Please sign in instead."
_DUMMY_PASSWORD_HASH = hash_password("placeholder-password-for-timing")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 100
MAX_PASSWORD_BYTES = 72
SHARED_LIMIT_MULTIPLIER = 10


def _cookie_settings() -> tuple[bool, str]:
    if settings.environment == "development":
        return False, "lax"
    return True, "lax"


def set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    secure, samesite = _cookie_settings()
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
        httponly=True,
        secure=secure,
        samesite=samesite,
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path="/",
        httponly=True,
        secure=secure,
        samesite=samesite,
    )


def clear_auth_cookies(response: Response) -> None:
    secure, samesite = _cookie_settings()
    response.delete_cookie(key=ACCESS_COOKIE, path="/", secure=secure, samesite=samesite)
    response.delete_cookie(key=REFRESH_COOKIE, path="/", secure=secure, samesite=samesite)


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise HTTPException(status_code=400, detail="Password must be at most 72 bytes")
    if not re.search(r"[A-Z]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least one uppercase letter")
    if not re.search(r"[0-9]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least one number")


def _valid_ip(value: str) -> "str | None":
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def resolve_client_ip(request: Request) -> tuple[str, bool]:
    """Return the client IP and whether it came from a configured, trusted source."""
    secret = settings.proxy_shared_secret
    supplied = request.headers.get("x-proxy-secret", "")
    if secret and hmac.compare_digest(supplied.encode(), secret.encode()):
        client_ip = _valid_ip(request.headers.get("x-client-ip", ""))
        if client_ip:
            return client_ip, True
    hops = settings.backend_proxy_hops
    if hops > 0:
        chain = [p for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(chain) >= hops:
            client_ip = _valid_ip(chain[-hops])
            if client_ip:
                return client_ip, True
    return (request.client.host if request.client else "unknown"), False


async def limit_auth_attempts(
    action: str, request: Request, email: str, limit: int, window_seconds: int
) -> str:
    """Limit per client IP when it is trusted. Otherwise the address may be a proxy shared by
    every visitor, so limit per email and keep only a looser cap on the shared address."""
    client_ip, trusted = resolve_client_ip(request)
    if trusted:
        await check_rate_limit(f"{action}:{client_ip}", limit=limit, window_seconds=window_seconds)
        return client_ip
    email_hash = hashlib.sha256(email.encode("utf-8")).hexdigest()
    await check_rate_limit(f"{action}:email:{email_hash}", limit=limit, window_seconds=window_seconds)
    await check_rate_limit(
        f"{action}:shared:{client_ip}",
        limit=limit * SHARED_LIMIT_MULTIPLIER,
        window_seconds=window_seconds,
    )
    return client_ip


def _rejected_refresh(detail: str) -> JSONResponse:
    response = JSONResponse(status_code=401, content={"detail": detail})
    clear_auth_cookies(response)
    return response


async def _rotated_within_grace(db, stored: dict) -> bool:
    rotated_at = stored.get("rotated_at")
    if not rotated_at:
        return False
    if not rotated_at.tzinfo:
        rotated_at = rotated_at.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - rotated_at).total_seconds()
    if age > settings.refresh_reuse_grace_seconds:
        return False
    return await db.refresh_tokens.find_one({"jti": stored.get("replaced_by")}) is not None


class RegisterRequest(BaseModel):
    email: str = Field(..., max_length=MAX_EMAIL_LENGTH)
    password: str = Field(..., max_length=128)
    name: str = Field(..., max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=MAX_EMAIL_LENGTH)
    password: str = Field(..., max_length=128)


@router.post("/register", status_code=201)
async def register(req: RegisterRequest, request: Request, response: Response):
    email = req.email.lower().strip()
    name = req.name.strip()
    if not email or len(email) > MAX_EMAIL_LENGTH or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    if not name or len(name) > MAX_NAME_LENGTH:
        raise HTTPException(status_code=400, detail="Please enter your name (up to 100 characters)")
    validate_password(req.password)
    await limit_auth_attempts("register", request, email, limit=10, window_seconds=3600)
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    password_hash = hash_password(req.password)
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN_MESSAGE)
    user_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    try:
        await db.users.insert_one(
            {
                "id": user_id,
                "email": email,
                "name": name,
                "password_hash": password_hash,
                "created_at": now,
                "last_login": None,
            }
        )
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN_MESSAGE)
    access = create_access_token(user_id)
    refresh, jti = create_refresh_token(user_id)
    expire_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    await db.refresh_tokens.insert_one(
        {"jti": jti, "user_id": user_id, "expires_at": expire_at}
    )
    set_auth_cookies(response, access, refresh)
    return {
        "user": {
            "id": user_id,
            "email": email,
            "name": name,
        },
    }


@router.post("/login")
async def login(req: LoginRequest, request: Request, response: Response):
    email = req.email.lower().strip()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    if not req.password:
        raise HTTPException(status_code=400, detail="Please enter your password")
    client_ip = await limit_auth_attempts(
        "login",
        request,
        email,
        limit=settings.rate_limit_login,
        window_seconds=settings.rate_limit_window_seconds,
    )
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    key = throttle_key(client_ip, email)
    await ensure_not_locked(db, key)
    user = await db.users.find_one({"email": email})
    password_hash = user["password_hash"] if user else _DUMMY_PASSWORD_HASH
    password_ok = len(req.password.encode("utf-8")) <= MAX_PASSWORD_BYTES and verify_password(req.password, password_hash)

    if not user or not password_ok:
        await record_failure(db, key)
        logger.warning("Failed login attempt")
        raise HTTPException(status_code=401, detail=GENERIC_INVALID_CREDENTIALS_MESSAGE)

    await clear_failures(db, key)
    now = datetime.now(timezone.utc).isoformat()
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"last_login": now}},
    )
    access = create_access_token(user["id"])
    refresh, jti = create_refresh_token(user["id"])
    expire_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    await db.refresh_tokens.insert_one(
        {"jti": jti, "user_id": user["id"], "expires_at": expire_at}
    )
    set_auth_cookies(response, access, refresh)
    return {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "name": user["name"],
        },
    }


@router.post("/refresh")
async def refresh(request: Request, response: Response):
    refresh_token = request.cookies.get(REFRESH_COOKIE)
    if not refresh_token:
        raise HTTPException(status_code=401, detail="No refresh token provided")
    payload = decode_token(refresh_token)
    if not payload or payload.get("type") != "refresh" or not payload.get("sub") or not payload.get("jti"):
        return _rejected_refresh("Invalid refresh token")
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    user_id = payload["sub"]
    jti = payload["jti"]
    new_access = create_access_token(user_id)
    new_refresh, new_jti = create_refresh_token(user_id)
    now = datetime.now(timezone.utc)
    await db.refresh_tokens.insert_one(
        {
            "jti": new_jti,
            "user_id": user_id,
            "expires_at": now + timedelta(days=settings.refresh_token_expire_days),
        }
    )
    claimed = await db.refresh_tokens.find_one_and_update(
        {"jti": jti, "rotated_at": None},
        {"$set": {"rotated_at": now, "replaced_by": new_jti}},
    )
    if not claimed:
        stored = await db.refresh_tokens.find_one({"jti": jti})
        if not stored or not await _rotated_within_grace(db, stored):
            logger.warning(
                "Refresh token reuse detected; revoking all sessions for user",
                extra={"reused_token_user_id": user_id},
            )
            await db.refresh_tokens.delete_many({"user_id": user_id})
            return _rejected_refresh("Refresh token revoked or not found")
    set_auth_cookies(response, new_access, new_refresh)
    return {"message": "Session refreshed"}


@router.get("/me")
async def me(current_user: dict = Depends(get_current_user)):
    return {
        "user": {
            "id": current_user["id"],
            "email": current_user["email"],
            "name": current_user["name"],
        }
    }

@router.post("/logout")
async def logout(request: Request, response: Response):
    refresh_token = request.cookies.get(REFRESH_COOKIE)
    if refresh_token:
        payload = decode_token(refresh_token)
        if payload:
            jti = payload.get("jti")
            db = get_db()
            if db is not None and jti:
                await db.refresh_tokens.delete_one({"jti": jti})
                await db.refresh_tokens.delete_many({"replaced_by": jti})
    clear_auth_cookies(response)
    return {"message": "Logged out"}


@router.post("/logout-all")
async def logout_all(
    request: Request, response: Response, current_user: dict = Depends(get_current_user)
):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    set_user_id(current_user["id"])
    result = await db.refresh_tokens.delete_many({"user_id": current_user["id"]})
    logger.info(
        "User revoked all sessions",
        extra={"revoked_sessions_user_id": current_user["id"], "revoked_count": result.deleted_count},
    )
    clear_auth_cookies(response)
    return {"message": "Signed out of all devices", "revoked_count": result.deleted_count}
