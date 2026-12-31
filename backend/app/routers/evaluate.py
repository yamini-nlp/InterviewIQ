from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from datetime import datetime, timezone
import logging

from app.services.evaluation_service import evaluate_answer, is_skipped_answer, skipped_feedback
from app.models.session import Answer
from app.services.text_utils import was_pasted
from app.database import get_db
from app.core.llm_guard import llm_limit
from app.core.session_access import require_owned_session, require_question
from app.core import metrics

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/evaluate", tags=["evaluate"])


class EvaluateRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    question_id: str = Field(..., min_length=1, max_length=100)
    answer_text: str = Field(..., max_length=8000)


async def _upsert(db, session_id: str, user_id: str, field: str, item: dict) -> None:
    result = await db.sessions.update_one(
        {"id": session_id, "user_id": user_id, f"{field}.question_id": item["question_id"]},
        {"$set": {f"{field}.$[el]": item}},
        array_filters=[{"el.question_id": item["question_id"]}],
    )
    if result.matched_count == 0:
        await db.sessions.update_one(
            {"id": session_id, "user_id": user_id},
            {"$push": {field: item}},
        )


async def _save(db, session_id: str, user_id: str, field: str, item: dict) -> None:
    try:
        await _upsert(db, session_id, user_id, field, item)
    except Exception as db_error:
        metrics.record_mongo_error(operation="sessions_update")
        logger.error(f"DB save failed for session {session_id}: {db_error}")
        raise HTTPException(status_code=503, detail="Your answer could not be saved. Please try again.")


@router.post("/answer")
async def evaluate(request: EvaluateRequest, current_user: dict = Depends(llm_limit("evaluate", 20))):
    db = get_db()
    session = await require_owned_session(db, request.session_id, current_user["id"])
    question = require_question(session, request.question_id)

    answer = Answer(
        question_id=request.question_id,
        text=request.answer_text,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    await _save(db, request.session_id, current_user["id"], "answers", answer.model_dump())

    if is_skipped_answer(request.answer_text):
        feedback = skipped_feedback(request.question_id)
    else:
        try:
            feedback = await evaluate_answer(
                question_id=request.question_id,
                question_text=question["text"],
                category=question["category"],
                difficulty=question["difficulty"],
                answer_text=request.answer_text,
                job_role=session.get("job_role", ""),
                pasted=was_pasted(await require_owned_session(db, request.session_id, current_user["id"]), request.question_id),
            )
        except Exception as e:
            logger.error(
                f"Evaluation failed for session {request.session_id}: {e}",
                exc_info=True,
            )
            raise HTTPException(
                status_code=502,
                detail="Your answer was saved but could not be scored. Please try again.",
            )

    await _save(db, request.session_id, current_user["id"], "feedbacks", feedback.model_dump())
    return feedback.model_dump()