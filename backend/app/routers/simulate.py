from fastapi import APIRouter, HTTPException, Depends
from app.services.groq_service import call_groq
from app.prompts.simulator import build_clarification_prompt, build_simulator_prompt
from app.models.session import Answer
from app.database import get_db
from app.core.llm_guard import llm_limit
from app.core.session_access import require_owned_session, require_question
from app.core import metrics
from pydantic import BaseModel, Field
from typing import Literal, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/simulate", tags=["simulate"])


class SimulateRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=100)
    question_id: str = Field(..., min_length=1, max_length=100)
    answer_text: str = Field(..., max_length=8000)
    interviewer_style: Literal["professional", "friendly", "strict"] = "professional"
    mlim_modifier: Optional[
        Literal[
            "proceed_standard",
            "gentle_probe",
            "escalate_difficulty",
            "clarify_and_simplify",
            "acknowledge_and_redirect",
            "validate_and_reinforce",
            "encourage_retry",
            "redirect_to_question",
        ]
    ] = None
    clarification_prompt: Optional[str] = Field(None, max_length=500)


async def _upsert_answer(db, session_id: str, user_id: str, answer: dict):
    result = await db.sessions.update_one(
        {
            "id": session_id,
            "user_id": user_id,
            "answers.question_id": answer["question_id"],
        },
        {"$set": {"answers.$[el]": answer}},
        array_filters=[{"el.question_id": answer["question_id"]}],
    )
    if result.matched_count == 0:
        await db.sessions.update_one(
            {"id": session_id, "user_id": user_id},
            {"$push": {"answers": answer}},
        )


@router.post("/respond")
async def respond(request: SimulateRequest, current_user: dict = Depends(llm_limit("simulate", 20))):
    try:
        db = get_db()

        session = await require_owned_session(db, request.session_id, current_user["id"])
        question_text = require_question(session, request.question_id)["text"]

        answer = Answer(
            question_id=request.question_id,
            text=request.answer_text,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        try:
            await _upsert_answer(db, request.session_id, current_user["id"], answer.model_dump())
        except Exception as db_error:
            metrics.record_mongo_error(operation="sessions_update")
            logger.error(f"DB save failed for session {request.session_id}: {db_error}")
            raise HTTPException(status_code=503, detail="Your answer could not be saved. Please try again.")

        if request.clarification_prompt:
            prompt = build_clarification_prompt(
                question_text, request.answer_text, request.clarification_prompt
            )
        else:
            prompt = build_simulator_prompt(
                question_text,
                request.answer_text,
                request.interviewer_style,
                mlim_modifier=request.mlim_modifier or "",
            )

        fallback = request.clarification_prompt or "Thank you. I've noted that."
        try:
            response = await call_groq(prompt, max_tokens=600, temperature=0.6)
        except Exception as e:
            logger.warning(f"Interviewer reply failed for session {request.session_id}: {e}")
            response = ""
        reply = (response or "").strip().strip('"') or fallback

        return {"response": reply}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in POST /api/simulate/respond for session "
            f"{request.session_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )
