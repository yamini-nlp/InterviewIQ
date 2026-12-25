import asyncio
import logging

from app.database import get_db

logger = logging.getLogger(__name__)

SESSION_CHILD_COLLECTIONS = ("reports", "mlim_analyses", "mlim_escalations", "integrity_events")
PURGE_INTERVAL_SECONDS = 3600
RETRY_INTERVAL_SECONDS = 60
BATCH_SIZE = 500


async def _purge_batch(db, collection, session_ids: list) -> int:
    existing = set()
    async for session in db.sessions.find({"id": {"$in": session_ids}}, {"_id": 0, "id": 1}):
        existing.add(session["id"])
    orphaned = [session_id for session_id in session_ids if session_id not in existing]
    if not orphaned:
        return 0
    result = await collection.delete_many({"session_id": {"$in": orphaned}})
    return result.deleted_count


async def purge_orphaned_records(db) -> int:
    deleted = 0
    for name in SESSION_CHILD_COLLECTIONS:
        collection = db[name]
        batch: list = []
        async for row in collection.aggregate([{"$group": {"_id": "$session_id"}}], allowDiskUse=True):
            batch.append(row["_id"])
            if len(batch) >= BATCH_SIZE:
                deleted += await _purge_batch(db, collection, batch)
                batch = []
        if batch:
            deleted += await _purge_batch(db, collection, batch)
    return deleted


async def retention_loop() -> None:
    while True:
        delay = RETRY_INTERVAL_SECONDS
        db = get_db()
        if db is not None:
            try:
                deleted = await purge_orphaned_records(db)
                if deleted:
                    logger.info(f"Retention purge removed {deleted} orphaned records")
                delay = PURGE_INTERVAL_SECONDS
            except Exception as e:
                logger.warning(f"Retention purge failed: {e}")
        await asyncio.sleep(delay)
