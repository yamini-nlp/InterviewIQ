from motor.motor_asyncio import AsyncIOMotorClient
from app.config import settings
import asyncio
import certifi
import logging

logger = logging.getLogger(__name__)

client = None
db = None
_reconnect_task = None

_PLAIN_LOCAL_HOSTS = {"localhost", "127.0.0.1", "mongo", "mongodb"}


def _requires_tls(url: str) -> bool:
    lowered = url.lower()
    if "tls=false" in lowered or "ssl=false" in lowered:
        return False
    if lowered.startswith("mongodb+srv://"):
        return True
    if "tls=true" in lowered or "ssl=true" in lowered:
        return True
    host_part = lowered.split("://", 1)[-1].split("@")[-1].split("/")[0].split("?")[0]
    hosts = [h.split(":")[0] for h in host_part.split(",") if h]
    return not all(h in _PLAIN_LOCAL_HOSTS for h in hosts)


async def connect_db():
    global client, db
    try:
        client_kwargs = {
            "serverSelectionTimeoutMS": 10000,
            "connectTimeoutMS": 10000,
            "socketTimeoutMS": 30000,
            "maxPoolSize": 50,
            "minPoolSize": 5,
        }
        if _requires_tls(settings.mongodb_url):
            client_kwargs["tlsCAFile"] = certifi.where()
        client = AsyncIOMotorClient(settings.mongodb_url, **client_kwargs)
        await client.admin.command("ping")
        db = client[settings.db_name]
        await _ensure_indexes()
        logger.info("MongoDB connected and indexes ensured")
    except Exception as e:
        logger.error(f"MongoDB connection failed: {e}")
        if client is not None:
            client.close()
        client = None
        db = None


async def _reconnect_loop():
    while db is None:
        await asyncio.sleep(15)
        logger.info("Retrying MongoDB connection")
        await connect_db()


def start_reconnect_if_needed():
    global _reconnect_task
    if db is None and (_reconnect_task is None or _reconnect_task.done()):
        _reconnect_task = asyncio.create_task(_reconnect_loop())


async def _ensure_indexes():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("id", unique=True)
    await db.sessions.create_index([("user_id", 1), ("created_at", -1)])
    await db.sessions.create_index("id", unique=True)
    await db.reports.create_index([("session_id", 1), ("user_id", 1)], unique=True)
    await db.mlim_analyses.create_index([("session_id", 1), ("user_id", 1)])
    await db.mlim_analyses.create_index("timestamp")
    await db.integrity_events.create_index([("session_id", 1), ("user_id", 1)])
    await db.mlim_escalations.create_index([("user_id", 1), ("status", 1)])
    await db.mlim_escalations.create_index([("session_id", 1)])
    await db.mlim_escalations.create_index("created_at")
    await db.mlim_fairness_probes.create_index([("run_at", -1)])
    await db.refresh_tokens.create_index("jti", unique=True)
    await db.refresh_tokens.create_index("expires_at", expireAfterSeconds=0)
    await _migrate_session_expiry()
    await db.sessions.create_index("created_at_utc", expireAfterSeconds=60 * 60 * 24 * 90)


async def _migrate_session_expiry():
    try:
        await db.sessions.drop_index("created_at_1")
    except Exception:
        pass
    try:
        await db.sessions.update_many(
            {"created_at_utc": {"$exists": False}, "created_at": {"$type": "string"}},
            [
                {
                    "$set": {
                        "created_at_utc": {
                            "$dateFromString": {"dateString": "$created_at", "onError": None, "onNull": None}
                        }
                    }
                }
            ],
        )
    except Exception as e:
        logger.warning(f"Session expiry backfill skipped: {e}")


async def close_db():
    global client
    if _reconnect_task is not None and not _reconnect_task.done():
        _reconnect_task.cancel()
    if client:
        client.close()
        logger.info("MongoDB connection closed")


def get_db():
    return db