from fastapi import APIRouter, HTTPException, UploadFile, File, Depends
from app.models.question import GenerateQuestionsRequest
from app.services.question_service import generate_questions
from app.services.groq_service import transcribe_audio
from app.database import get_db
from app.models.session import SessionMode
from app.core.llm_guard import llm_limit
from app.core import metrics
from datetime import datetime, timezone
import uuid
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/questions", tags=["questions"])

MAX_AUDIO_BYTES = 25 * 1024 * 1024


@router.post("/generate")
async def generate(request: GenerateQuestionsRequest, current_user: dict = Depends(llm_limit("generate", 5))):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=503, detail="Database unavailable. Please try again shortly.")

        questions = await generate_questions(
            request.job_role,
            request.job_description,
            request.resume_text,
            request.num_technical,
            request.num_behavioral,
            request.num_scenario,
        )
        session_id = str(uuid.uuid4())
        requested_mode = request.mode if request.mode in (SessionMode.practice.value, SessionMode.simulation.value) else SessionMode.practice.value
        created_at = datetime.now(timezone.utc)
        session_data = {
            "id": session_id,
            "user_id": current_user["id"],
            "job_role": request.job_role,
            "job_description": request.job_description,
            "resume_text": request.resume_text or "",
            "mode": requested_mode,
            "questions": [q.model_dump() for q in questions],
            "answers": [],
            "feedbacks": [],
            "integrity_events": [],
            "created_at": created_at.isoformat(),
            "created_at_utc": created_at,
            "completed_at": None,
            "overall_score": None,
        }
        try:
            await db.sessions.insert_one(session_data.copy())
        except Exception as db_error:
            metrics.record_mongo_error(operation="sessions_insert")
            logger.error(f"DB save failed for session {session_id}: {db_error}")
            raise HTTPException(status_code=503, detail="Your session could not be saved. Please try again.")

        return {"session_id": session_id, "questions": [q.model_dump() for q in questions]}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in POST /api/questions/generate: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.post("/transcribe")
async def transcribe(audio: UploadFile = File(...), current_user: dict = Depends(llm_limit("transcribe", 15))):
    try:
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Empty audio upload")
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Audio file is too large")
        content_type = (audio.content_type or "audio/webm").split(";")[0].strip() or "audio/webm"
        text = await transcribe_audio(audio_bytes, audio.filename or "audio.webm", content_type)
        return {"transcript": text}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in POST /api/questions/transcribe: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )
