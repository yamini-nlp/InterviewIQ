from fastapi import APIRouter, Depends

from app.auth.dependencies import get_current_user
from app.core.session_access import require_owned_session
from app.database import get_db

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("/{session_id}")
async def get_session_state(session_id: str, current_user: dict = Depends(get_current_user)):
    session = await require_owned_session(get_db(), session_id, current_user["id"])
    return {
        "session_id": session["id"],
        "mode": session.get("mode", "practice"),
        "job_role": session.get("job_role", ""),
        "job_description": session.get("job_description", ""),
        "questions": session.get("questions", []),
        "answered_question_ids": [a["question_id"] for a in session.get("answers", [])],
        "completed": bool(session.get("completed_at")),
    }
