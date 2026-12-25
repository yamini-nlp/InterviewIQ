import logging

from fastapi import HTTPException

from app.core import metrics

logger = logging.getLogger(__name__)


async def require_owned_session(db, session_id: str, user_id: str) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    try:
        session = await db.sessions.find_one({"id": session_id}, {"_id": 0})
    except Exception as db_error:
        metrics.record_mongo_error(operation="sessions_find_one")
        logger.error(f"DB read failed for session {session_id}: {db_error}", exc_info=True)
        raise HTTPException(status_code=503, detail="Database error")
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


def require_question(session: dict, question_id: str) -> dict:
    for question in session.get("questions", []):
        if question.get("id") == question_id:
            return question
    raise HTTPException(status_code=404, detail="Question not found in this session")
