import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pymongo import ReturnDocument

from app.config import settings

THROTTLE_MESSAGE = "Too many attempts. Try again later."


def throttle_key(client_ip: str, email: str) -> str:
    return hashlib.sha256(f"{client_ip}|{email}".encode()).hexdigest()


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def ensure_not_locked(db, key: str) -> None:
    record = await db.login_throttle.find_one({"key": key})
    if not record:
        return
    now = datetime.now(timezone.utc)
    locked_until = record.get("locked_until")
    if locked_until and _as_utc(locked_until) > now:
        retry_after = max(1, int((_as_utc(locked_until) - now).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail=THROTTLE_MESSAGE,
            headers={"Retry-After": str(retry_after)},
        )
    expires_at = record.get("expires_at")
    if locked_until or (expires_at and _as_utc(expires_at) <= now):
        await db.login_throttle.delete_one({"key": key})


async def record_failure(db, key: str) -> None:
    window = timedelta(minutes=settings.account_lockout_duration_minutes)
    now = datetime.now(timezone.utc)
    record = await db.login_throttle.find_one_and_update(
        {"key": key},
        {"$inc": {"failed": 1}, "$set": {"expires_at": now + window}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    if record and record.get("failed", 0) >= settings.account_lockout_threshold:
        await db.login_throttle.update_one({"key": key}, {"$set": {"locked_until": now + window}})


async def clear_failures(db, key: str) -> None:
    await db.login_throttle.delete_one({"key": key})
