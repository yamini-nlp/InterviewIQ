from fastapi import APIRouter, Depends, HTTPException
from app.auth.dependencies import get_current_user
from app.database import get_db
from app.core import metrics
from app.core.session_access import require_owned_session
from pydantic import BaseModel, Field, field_validator
from typing import List, Dict, Literal
from collections import defaultdict
import datetime
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrity", tags=["integrity"])


class IntegrityEvent(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    event_type: Literal[
        "tab_switch", "copy_paste", "window_blur", "right_click", "devtools_open",
        "inactivity", "multiple_faces", "no_face", "mic_muted",
    ]
    timestamp: float
    count: int = Field(..., ge=0, le=100000)
    metadata: dict = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def metadata_must_be_small(cls, value: dict) -> dict:
        if len(str(value)) > 500:
            raise ValueError("metadata is too large")
        return value


class IntegrityBatch(BaseModel):
    events: List[IntegrityEvent] = Field(..., max_length=100)


@router.post("/events")
async def log_events(batch: IntegrityBatch, current_user: dict = Depends(get_current_user)):
    if not batch.events:
        return {"logged": 0}

    db = get_db()
    for session_id in {e.session_id for e in batch.events}:
        await require_owned_session(db, session_id, current_user["id"])

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    docs = [
        {**e.model_dump(), "user_id": current_user["id"], "logged_at": now}
        for e in batch.events
    ]
    try:
        await db.integrity_events.insert_many(docs)

        events_by_session: Dict[str, list] = defaultdict(list)
        for e in batch.events:
            events_by_session[e.session_id].append({**e.model_dump(), "logged_at": now})

        for session_id, events in events_by_session.items():
            await db.sessions.update_one(
                {"id": session_id, "user_id": current_user["id"]},
                {"$push": {"integrity_events": {"$each": events, "$slice": -500}}},
            )
    except Exception as db_error:
        metrics.record_mongo_error(operation="integrity_events_insert")
        logger.warning(f"Integrity event persistence failed: {db_error}")
        raise HTTPException(status_code=503, detail="Database error")

    return {"logged": len(batch.events)}
