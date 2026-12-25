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


async def _create_index(collection, keys, **options):
    try:
        await collection.create_index(keys, **options)
    except Exception as e:
        logger.error(f"Index creation failed on {collection.name} for {keys}: {e}")


async def _ensure_indexes():
    await _create_index(db.users, "email", unique=True)
    await _create_index(db.users, "id", unique=True)
    await _create_index(db.sessions, [("user_id", 1), ("created_at", -1)])
    await _create_index(db.sessions, "id", unique=True)
    await _create_index(db.reports, [("session_id", 1), ("user_id", 1)], unique=True)
    await _create_index(db.mlim_analyses, [("session_id", 1), ("user_id", 1)])
    await _create_index(db.mlim_analyses, "timestamp")
    await _create_index(db.integrity_events, [("session_id", 1), ("user_id", 1)])
    await _create_index(db.mlim_escalations, [("user_id", 1), ("status", 1)])
    await _create_index(db.mlim_escalations, [("session_id", 1)])
    await _create_index(db.mlim_escalations, "created_at")
    await _create_index(db.mlim_fairness_probes, [("run_at", -1)])
    await _create_index(db.login_throttle, "key", unique=True)
    await _create_index(db.login_throttle, "expires_at", expireAfterSeconds=0)
    await _create_index(db.mlim_fairness_probes, "requested_by")
    await _create_index(db.mlim_fairness_probes, "id")
    await _create_index(db.refresh_tokens, "jti", unique=True)
    await _create_index(db.refresh_tokens, "expires_at", expireAfterSeconds=0)
    await _migrate_session_expiry()
    await _create_index(db.sessions, "created_at_utc", expireAfterSeconds=60 * 60 * 24 * 90)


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
