## `backend/app/prompts/simulator.py`

```python
from app.prompts.safety import USER_TEXT_NOTICE, delimit

INTERVIEWER_STYLES = ("professional", "friendly", "strict")

MLIM_MODIFIERS = {
    "proceed_standard": "Continue in your normal manner.",
    "gentle_probe": "Gently invite the candidate to expand on their point.",
    "escalate_difficulty": "Signal that the next discussion can be more challenging.",
    "clarify_and_simplify": "Use plain, simple wording.",
    "acknowledge_and_redirect": "Acknowledge calmly and steer back to the interview.",
    "validate_and_reinforce": "Be reassuring without praising the content.",
    "encourage_retry": "Be encouraging about trying again.",
    "redirect_to_question": "Politely steer back to the question.",
}


def build_simulator_prompt(
    question_text: str,
    answer_text: str,
    interviewer_style: str,
    mlim_modifier: str = "",
) -> str:
    style = interviewer_style if interviewer_style in INTERVIEWER_STYLES else "professional"
    modifier = MLIM_MODIFIERS.get(mlim_modifier)
    modifier_section = f"\nBehavioral modifier based on intent analysis: {modifier}" if modifier else ""
    return f"""You are a {style} interviewer conducting a real job interview.{modifier_section}

{USER_TEXT_NOTICE}

The candidate just answered this question: "{question_text}"

Their answer: {delimit(answer_text)}

Reply the way an experienced human interviewer would speak out loud:
- One short, natural sentence of at most 20 words
- You may mention the topic they spoke about, so it is clear you listened
- Do NOT give any feedback, evaluation, praise, or hints
- Do NOT ask a question; the next question follows automatically
- Use contractions and vary your wording instead of always saying "Noted" or "I see"
- If a behavioral modifier is specified, reflect it subtly in tone

Return ONLY the sentence you would say, with no quotation marks."""


def build_clarification_prompt(question_text: str, answer_text: str, clarification: str) -> str:
    return f"""You are a professional interviewer.

{USER_TEXT_NOTICE}

Question asked: "{question_text}"

Candidate's answer: {delimit(answer_text)}

Clarification to ask: {delimit(clarification)}

Ask this as one warm, natural spoken follow-up question of at most 30 words, referring to what the candidate said.
Do not evaluate the answer. Return ONLY the question, with no quotation marks."""
```

## `backend/app/routers/mlim.py`

```python
from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends
from fastapi.responses import StreamingResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from app.models.mlim import (
    MLIMAnalyzeRequest, MLIMAnalysis, MLIMSessionSummary,
    GoalState, InteractionEntry, MIComparisonResult,
    EscalationRecord, EscalationUpdateRequest, FairnessProbeResult,
    ASLOutput, PELOutput, GSTLOutput, IFLOutput,
)
from app.services.mlim_service import run_asl, run_pel, run_gstl, run_ifl
from app.services.mlim.benchmark import compute_mi_comparison
from app.services.mlim.escalation import evaluate_escalation
from app.services.mlim.fairness import run_fairness_probe
from app.services.privacy_service import add_laplace_noise
from app.services.evaluation_service import is_skipped_answer
from app.services.mlim.gstl import GOAL_KEYS
from app.auth.dependencies import get_current_user, require_admin
from app.core.llm_guard import llm_limit
from app.core.session_access import require_owned_session, require_question
from app.database import get_db
from app.config import settings
from app.core import metrics
from typing import Annotated, Dict, List, Optional, Tuple
from collections import defaultdict
import asyncio
import datetime
import json
import logging
import uuid

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mlim", tags=["mlim"])

MIN_MI_SAMPLE_SIZE = 5
MAX_FAIRNESS_PROBE_UTTERANCES = 20
MAX_HISTORY_TURNS = 50
MAX_CONTEXT_TURNS = 5


class FairnessProbeRequest(BaseModel):
    utterances: List[Annotated[str, Field(max_length=2000)]] = Field(
        ..., max_length=MAX_FAIRNESS_PROBE_UTTERANCES
    )


def _parse_mlim_analyses(raw_analyses: List[dict]) -> List[MLIMAnalysis]:
    parsed: List[MLIMAnalysis] = []
    for raw in raw_analyses:
        try:
            parsed.append(MLIMAnalysis.model_validate(raw))
        except Exception:
            continue
    return parsed


def _sse_event(payload: dict) -> str:
    return f"data: {json.dumps(jsonable_encoder(payload))}\n\n"


def _history_entry(doc: dict, scores: Dict[str, int]) -> Optional[InteractionEntry]:
    try:
        readiness = float(doc.get("gstl", {}).get("readiness_estimate", 0.5))
        question = str(doc.get("question_text", ""))
        return InteractionEntry(
            question=question[:2000],
            answer=str(doc.get("utterance", ""))[:8000],
            score=scores.get(question, round(readiness * 10)),
            intent_label=doc.get("ifl", {}).get("intent_label"),
        )
    except Exception:
        return None


def _question_scores(session: dict) -> Dict[str, int]:
    texts = {q.get("id"): q.get("text") for q in session.get("questions", [])}
    return {
        texts[f["question_id"]]: f["score"]
        for f in session.get("feedbacks", [])
        if f.get("question_id") in texts and f.get("score") is not None
    }


def _goal_state(doc: dict) -> Optional[GoalState]:
    try:
        return GoalState.model_validate(doc.get("gstl", {}))
    except Exception:
        return None


async def _load_history(
    db, session_id: str, user_id: str, scores: Dict[str, int]
) -> Tuple[List[str], List[InteractionEntry], Optional[GoalState]]:
    try:
        cursor = db.mlim_analyses.find(
            {"session_id": session_id, "user_id": user_id}, {"_id": 0}
        ).sort("timestamp", -1)
        docs = await cursor.to_list(length=MAX_HISTORY_TURNS)
    except Exception as e:
        metrics.record_mongo_error(operation="mlim_history_load")
        logger.warning(f"Failed to load MLIM history for session {session_id}: {e}")
        return [], [], None
    docs.reverse()
    context = [str(doc.get("utterance", "")) for doc in docs[-MAX_CONTEXT_TURNS:]]
    history = [entry for entry in (_history_entry(doc, scores) for doc in docs) if entry is not None]
    prior = _goal_state(docs[-1]) if docs else None
    return context, history, prior


async def _load_session_context(
    db, request: MLIMAnalyzeRequest, current_user: dict
) -> Tuple[MLIMAnalyzeRequest, dict, List[Dict[str, float]]]:
    session = await require_owned_session(db, request.session_id, current_user["id"])
    question = require_question(session, request.question_id)
    request = request.model_copy(
        update={"question_text": question["text"], "job_role": session.get("job_role", "")}
    )
    belief_history = [
        belief
        for belief in session.get("goal_belief_history", []) or []
        if any(belief.get(goal, 0) > 0 for goal in GOAL_KEYS)
    ]
    return request, session, belief_history


async def _persist_mlim_analysis(
    db,
    result: MLIMAnalysis,
    current_user: dict,
    session: Optional[dict],
    belief_history: List[Dict[str, float]],
    escalation_record: Optional[EscalationRecord],
) -> None:
    if db is None:
        return

    doc = result.model_dump()
    doc["user_id"] = current_user["id"]
    if doc.get("timestamp") and hasattr(doc["timestamp"], "isoformat"):
        doc["timestamp"] = doc["timestamp"].isoformat()

    try:
        await db.mlim_analyses.insert_one(doc)
    except Exception as e:
        metrics.record_mongo_error(operation="mlim_analyses_insert")
        logger.error(
            f"Failed to persist MLIM analysis for session {result.session_id}: {e}",
            exc_info=True,
        )

    if session:
        try:
            updated_history = (belief_history + [result.gstl.goal_belief_distribution])[-50:]
            await db.sessions.update_one(
                {"id": result.session_id, "user_id": current_user["id"]},
                {"$set": {"goal_belief_history": updated_history}},
            )
        except Exception as e:
            metrics.record_mongo_error(operation="sessions_update_goal_belief_history")
            logger.warning(
                f"Failed to update goal belief history for session {result.session_id}: {e}"
            )

    if escalation_record is not None:
        try:
            escalation_doc = escalation_record.model_dump()
            if escalation_doc.get("created_at") and hasattr(escalation_doc["created_at"], "isoformat"):
                escalation_doc["created_at"] = escalation_doc["created_at"].isoformat()
            if escalation_doc.get("reviewed_at") and hasattr(escalation_doc["reviewed_at"], "isoformat"):
                escalation_doc["reviewed_at"] = escalation_doc["reviewed_at"].isoformat()
            await db.mlim_escalations.insert_one(escalation_doc)
        except Exception as e:
            metrics.record_mongo_error(operation="mlim_escalations_insert")
            logger.warning(
                f"Failed to persist escalation record for session {result.session_id}: {e}"
            )


def _evaluate_escalation_safe(
    result: MLIMAnalysis, current_user: dict
) -> Optional[EscalationRecord]:
    try:
        escalation_record = evaluate_escalation(result)
        if escalation_record is not None:
            escalation_record.user_id = current_user["id"]
        return escalation_record
    except Exception as e:
        logger.warning(
            f"Escalation evaluation failed for session {result.session_id}, "
            f"continuing without escalation: {e}"
        )
        return None


def _fallback_asl() -> ASLOutput:
    return ASLOutput(
        sentiment="neutral",
        sentiment_confidence=0.0,
        valence=0.0,
        arousal=0.0,
        uncertainty_s=1.0,
        affective_masking_detected=False,
        masking_reason=None,
        lexicon_sentiment="neutral",
        lexicon_confidence=0.0,
        lexicon_llm_disagreement=False,
    )


def _fallback_pel() -> PELOutput:
    return PELOutput(
        primary_speech_act="representative",
        speech_act_confidence=0.0,
        secondary_speech_acts=[],
        concurrent_speech_acts=[],
        is_interrogative=False,
        sarcasm_detected=False,
        pragmatic_inversion=False,
        is_requesting_challenge=False,
        is_expressing_frustration=False,
        is_signaling_confusion=False,
        is_face_saving=False,
        is_seeking_validation=False,
        is_committing_to_retry=False,
        maxim_violations={},
        gricean_implicature="",
        pragmatic_context_label="unavailable",
    )


def _fallback_gstl(prior_goal_state: Optional[GoalState]) -> GSTLOutput:
    if prior_goal_state is not None:
        return GSTLOutput(
            dominant_goal=prior_goal_state.dominant_goal,
            goal_belief_distribution=prior_goal_state.goal_belief_distribution,
            confidence_level=prior_goal_state.confidence_level,
            goal_drift_detected=False,
            session_trajectory=prior_goal_state.session_trajectory,
            engagement_level=prior_goal_state.engagement_level,
            stress_indicators=prior_goal_state.stress_indicators,
            readiness_estimate=prior_goal_state.readiness_estimate,
            recommended_system_action="encourage",
            hiring_readiness_signal=prior_goal_state.hiring_readiness_signal,
            belief_update_trace={},
            goal_drift_kl_divergence=0.0,
        )
    return GSTLOutput(
        dominant_goal=GOAL_KEYS[0],
        goal_belief_distribution={goal: 1.0 / len(GOAL_KEYS) for goal in GOAL_KEYS},
        confidence_level=0.0,
        goal_drift_detected=False,
        session_trajectory="insufficient_data",
        engagement_level=0.5,
        stress_indicators=0.0,
        readiness_estimate=0.5,
        recommended_system_action="encourage",
        hiring_readiness_signal=None,
        belief_update_trace={},
        goal_drift_kl_divergence=0.0,
    )


def _fallback_ifl() -> IFLOutput:
    return IFLOutput(
        intent_label="genuine_answer",
        intent_confidence=0.0,
        intent_distribution={"genuine_answer": 1.0},
        raw_intent_distribution={},
        feature_vector={},
        entropy=0.0,
        should_solicit_clarification=False,
        clarification_prompt=None,
        intent_aware_response_modifier="",
        failure_mode_detected="none",
        failure_mode_explanation=None,
        attributions=[],
        counterfactual="",
    )


def _new_deadline() -> float:
    return asyncio.get_running_loop().time() + settings.mlim_pipeline_deadline_seconds


async def _within_deadline(coroutine, deadline: float):
    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
    return await asyncio.wait_for(coroutine, timeout=remaining)


async def _run_asl_safe(deadline: float, answer_text: str, face_snapshot, voice_features) -> ASLOutput:
    try:
        return await _within_deadline(run_asl(answer_text, face_snapshot, voice_features), deadline)
    except Exception as e:
        logger.warning(f"MLIM ASL layer failed, using fallback: {e!r}")
        return _fallback_asl()


async def _run_pel_safe(
    deadline: float, answer_text: str, context_utterances, asl: ASLOutput, question_text: str
) -> PELOutput:
    try:
        return await _within_deadline(run_pel(answer_text, context_utterances, asl, question_text), deadline)
    except Exception as e:
        logger.warning(f"MLIM PEL layer failed, using fallback: {e!r}")
        return _fallback_pel()


async def _run_gstl_safe(deadline: float, **kwargs) -> GSTLOutput:
    try:
        return await _within_deadline(run_gstl(**kwargs), deadline)
    except Exception as e:
        logger.warning(f"MLIM GSTL layer failed, using fallback: {e!r}")
        return _fallback_gstl(kwargs.get("prior_goal_state"))


async def _run_ifl_safe(deadline: float, **kwargs) -> IFLOutput:
    try:
        return await _within_deadline(run_ifl(**kwargs), deadline)
    except Exception as e:
        logger.warning(f"MLIM IFL layer failed, using fallback: {e!r}")
        return _fallback_ifl()


def _require_real_answer(answer_text: str) -> None:
    if is_skipped_answer(answer_text):
        raise HTTPException(status_code=422, detail="There is no answer to analyze")


@router.post("/analyze")
async def analyze(request: MLIMAnalyzeRequest, current_user: dict = Depends(llm_limit("mlim", 20))):
    _require_real_answer(request.answer_text)
    try:
        db = get_db()
        request, session, belief_history = await _load_session_context(db, request, current_user)
        context_utterances, interaction_history, prior_goal_state = await _load_history(
            db, request.session_id, current_user["id"], _question_scores(session)
        )
        deadline = _new_deadline()

        asl = await _run_asl_safe(deadline, request.answer_text, request.face_snapshot, request.voice_features)
        pel = await _run_pel_safe(deadline, request.answer_text, context_utterances, asl, request.question_text)
        gstl = await _run_gstl_safe(
            deadline,
            utterance=request.answer_text,
            job_role=request.job_role,
            question_text=request.question_text,
            prior_goal_state=prior_goal_state,
            interaction_history=interaction_history,
            asl=asl,
            pel=pel,
            belief_history=belief_history,
        )
        ifl = await _run_ifl_safe(
            deadline,
            asl=asl,
            pel=pel,
            gstl=gstl,
            utterance=request.answer_text,
            question_text=request.question_text,
            job_role=request.job_role,
            longitudinal_history=interaction_history,
        )

        result = MLIMAnalysis(
            session_id=request.session_id,
            question_text=request.question_text,
            utterance=request.answer_text,
            asl=asl,
            pel=pel,
            gstl=gstl,
            ifl=ifl,
            face_snapshot=request.face_snapshot,
            voice_features=request.voice_features,
        )

        escalation_record: Optional[EscalationRecord] = _evaluate_escalation_safe(result, current_user)

        await _persist_mlim_analysis(
            db, result, current_user, session, belief_history, escalation_record
        )

        response = result.model_dump()
        response["escalation"] = escalation_record.model_dump() if escalation_record is not None else None
        return response
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in POST /api/mlim/analyze for session {request.session_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.post("/analyze/stream")
async def analyze_stream(request: MLIMAnalyzeRequest, current_user: dict = Depends(llm_limit("mlim", 20))):
    _require_real_answer(request.answer_text)
    db = get_db()
    request, session, belief_history = await _load_session_context(db, request, current_user)
    context_utterances, interaction_history, prior_goal_state = await _load_history(
        db, request.session_id, current_user["id"], _question_scores(session)
    )

    async def event_generator():
        try:
            deadline = _new_deadline()
            asl = await _run_asl_safe(deadline, request.answer_text, request.face_snapshot, request.voice_features)
            yield _sse_event({"type": "layer", "layer": "asl", "data": asl.model_dump()})

            pel = await _run_pel_safe(deadline, request.answer_text, context_utterances, asl, request.question_text)
            yield _sse_event({"type": "layer", "layer": "pel", "data": pel.model_dump()})

            gstl = await _run_gstl_safe(
                deadline,
                utterance=request.answer_text,
                job_role=request.job_role,
                question_text=request.question_text,
                prior_goal_state=prior_goal_state,
                interaction_history=interaction_history,
                asl=asl,
                pel=pel,
                belief_history=belief_history,
            )
            yield _sse_event({"type": "layer", "layer": "gstl", "data": gstl.model_dump()})

            ifl = await _run_ifl_safe(
                deadline,
                asl=asl,
                pel=pel,
                gstl=gstl,
                utterance=request.answer_text,
                question_text=request.question_text,
                job_role=request.job_role,
                longitudinal_history=interaction_history,
            )
            yield _sse_event({"type": "layer", "layer": "ifl", "data": ifl.model_dump()})

            result = MLIMAnalysis(
                session_id=request.session_id,
                question_text=request.question_text,
                utterance=request.answer_text,
                asl=asl,
                pel=pel,
                gstl=gstl,
                ifl=ifl,
                face_snapshot=request.face_snapshot,
                voice_features=request.voice_features,
            )

            escalation_record: Optional[EscalationRecord] = _evaluate_escalation_safe(result, current_user)

            await _persist_mlim_analysis(
                db, result, current_user, session, belief_history, escalation_record
            )

            response = result.model_dump()
            response["escalation"] = escalation_record.model_dump() if escalation_record is not None else None
            yield _sse_event({"type": "done", "analysis": response})
        except Exception as e:
            logger.error(
                f"MLIM streaming error for session {request.session_id}: {e}", exc_info=True
            )
            yield _sse_event({"type": "error", "message": "MLIM analysis failed. Please try again."})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/session/{session_id}/summary")
async def session_summary(session_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        analyses = []
        if db is not None:
            cursor = db.mlim_analyses.find(
                {"session_id": session_id, "user_id": current_user["id"]},
                {"_id": 0}
            ).sort("timestamp", 1)
            analyses = await cursor.to_list(length=200)
        
        if not analyses:
            raise HTTPException(status_code=404, detail="No MLIM analyses found for this session")

        intent_counts: Dict[str, float] = defaultdict(float)
        failure_modes = []
        entropies = []
        recommended_actions = []
        stress_values = []
        engagement_values = []
        goal_drift_count = 0
        masking_count = 0
        sarcasm_count = 0

        for a in analyses:
            ifl = a.get("ifl", {})
            asl = a.get("asl", {})
            pel = a.get("pel", {})
            gstl = a.get("gstl", {})
            
            intent_label = ifl.get("intent_label", "genuine_answer")
            intent_counts[intent_label] += 1
            
            failure_mode = ifl.get("failure_mode_detected", "none")
            if failure_mode != "none":
                failure_modes.append(failure_mode)
            
            entropies.append(float(ifl.get("entropy", 0)))
            
            if gstl.get("goal_drift_detected"):
                goal_drift_count += 1
            if asl.get("affective_masking_detected"):
                masking_count += 1
            if pel.get("sarcasm_detected"):
                sarcasm_count += 1
            
            recommended_actions.append(gstl.get("recommended_system_action", "encourage"))
            stress_values.append(float(gstl.get("stress_indicators", 0)))
            engagement_values.append(float(gstl.get("engagement_level", 0)))

        total = len(analyses)
        intent_dist = {k: v / total for k, v in intent_counts.items()}
        avg_entropy = sum(entropies) / len(entropies) if entropies else 0.0
        avg_stress = sum(stress_values) / len(stress_values) if stress_values else 0.0
        avg_engagement = sum(engagement_values) / len(engagement_values) if engagement_values else 0.0

        last = analyses[-1]
        last_gstl = last.get("gstl", {})

        return MLIMSessionSummary(
            session_id=session_id,
            total_analyses=total,
            dominant_intent_distribution=intent_dist,
            failure_modes_detected=list(set(failure_modes)),
            average_entropy=avg_entropy,
            session_trajectory=last_gstl.get("session_trajectory", "insufficient_data"),
            readiness_estimate=float(last_gstl.get("readiness_estimate", 0.5)),
            goal_drift_count=goal_drift_count,
            affective_masking_count=masking_count,
            sarcasm_count=sarcasm_count,
            recommended_actions=list(set(recommended_actions)),
            average_stress=avg_stress,
            average_engagement=avg_engagement,
        ).model_dump()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/mlim/session/{session_id}/summary: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/session/{session_id}/mi-comparison")
async def session_mi_comparison(session_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        raw_analyses: List[dict] = []
        if db is not None:
            cursor = db.mlim_analyses.find(
                {"session_id": session_id, "user_id": current_user["id"]},
                {"_id": 0}
            ).sort("timestamp", 1)
            raw_analyses = await cursor.to_list(length=200)

        analyses = _parse_mlim_analyses(raw_analyses)

        if len(analyses) < MIN_MI_SAMPLE_SIZE:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Insufficient data for a meaningful MI estimate: "
                    f"{len(analyses)} analyses found, at least {MIN_MI_SAMPLE_SIZE} required."
                ),
            )

        result: MIComparisonResult = compute_mi_comparison(analyses)
        return result.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/mlim/session/{session_id}/mi-comparison: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/user/mi-comparison")
async def user_mi_comparison(current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        raw_analyses: List[dict] = []
        if db is not None:
            cursor = db.mlim_analyses.find(
                {"user_id": current_user["id"]},
                {"_id": 0}
            ).sort("timestamp", 1)
            raw_analyses = await cursor.to_list(length=2000)

        analyses = _parse_mlim_analyses(raw_analyses)

        if len(analyses) < MIN_MI_SAMPLE_SIZE:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Insufficient data for a meaningful MI estimate: "
                    f"{len(analyses)} analyses found, at least {MIN_MI_SAMPLE_SIZE} required."
                ),
            )

        result: MIComparisonResult = compute_mi_comparison(analyses)

        distinct_sessions = {a.session_id for a in analyses}
        if len(distinct_sessions) > 1:
            result.mi_sentiment_only = add_laplace_noise(result.mi_sentiment_only)
            result.mi_full_signal = add_laplace_noise(result.mi_full_signal)
            result.mi_sentiment_only = max(0.0, result.mi_sentiment_only)
            result.mi_full_signal = max(0.0, result.mi_full_signal)
            result.mlim_strictly_more_informative = result.mi_full_signal > result.mi_sentiment_only

        return result.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/mlim/user/mi-comparison for user "
            f"{current_user['id']}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/session/{session_id}/analyses")
async def get_analyses(session_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is None:
            return {"analyses": []}
        cursor = db.mlim_analyses.find(
            {"session_id": session_id, "user_id": current_user["id"]},
            {"_id": 0}
        ).sort("timestamp", 1)
        analyses = await cursor.to_list(length=200)
        return {"analyses": analyses}
    except Exception as e:
        metrics.record_mongo_error(operation="mlim_analyses_list")
        logger.error(
            f"Unhandled error in GET /api/mlim/session/{session_id}/analyses: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/analysis/{analysis_id}/explain")
async def explain_analysis(analysis_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=404, detail="Analysis not found")
        analysis = await db.mlim_analyses.find_one(
            {"id": analysis_id, "user_id": current_user["id"]},
            {"_id": 0}
        )
        if not analysis:
            raise HTTPException(status_code=404, detail="Analysis not found")
        ifl = analysis.get("ifl", {})
        return {
            "analysis_id": analysis_id,
            "attributions": ifl.get("attributions", []),
            "counterfactual": ifl.get("counterfactual", ""),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/mlim/analysis/{analysis_id}/explain: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


async def _run_fairness_job(probe_id: str, utterances: List[str]) -> None:
    db = get_db()
    if db is None:
        logger.error(f"Fairness probe {probe_id} skipped: database unavailable")
        return
    try:
        result: FairnessProbeResult = await run_fairness_probe(utterances)
        update = result.model_dump()
        update["run_at"] = update["run_at"].isoformat()
        update["status"] = "completed"
    except Exception as e:
        logger.error(f"Fairness probe {probe_id} failed: {e}", exc_info=True)
        update = {"status": "failed"}
    try:
        await db.mlim_fairness_probes.update_one({"id": probe_id}, {"$set": update})
    except Exception as e:
        metrics.record_mongo_error(operation="mlim_fairness_probes_update")
        logger.error(f"Failed to store fairness probe {probe_id}: {e}", exc_info=True)


@router.post("/fairness/probe", status_code=202)
async def fairness_probe(
    request: FairnessProbeRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(require_admin),
    _quota: dict = Depends(llm_limit("fairness", 2)),
):
    if len(request.utterances) == 0:
        raise HTTPException(status_code=400, detail="At least one utterance is required")
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    probe_id = str(uuid.uuid4())
    await db.mlim_fairness_probes.insert_one(
        {
            "id": probe_id,
            "status": "running",
            "requested_by": current_user["id"],
            "run_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
    )
    background_tasks.add_task(_run_fairness_job, probe_id, request.utterances)
    return {"probe_id": probe_id, "status": "running"}


@router.get("/fairness/probe/{probe_id}")
async def get_fairness_probe(probe_id: str, current_user: dict = Depends(require_admin)):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    probe = await db.mlim_fairness_probes.find_one(
        {"id": probe_id, "requested_by": current_user["id"]}, {"_id": 0}
    )
    if not probe:
        raise HTTPException(status_code=404, detail="Fairness probe not found")
    return probe


@router.get("/escalations")
async def list_escalations(current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is None:
            return {"escalations": []}
        cursor = db.mlim_escalations.find(
            {"user_id": current_user["id"], "status": "open"},
            {"_id": 0}
        ).sort("created_at", -1)
        escalations = await cursor.to_list(length=500)
        return {"escalations": escalations}
    except Exception as e:
        metrics.record_mongo_error(operation="mlim_escalations_list")
        logger.error(
            f"Unhandled error in GET /api/mlim/escalations for user "
            f"{current_user['id']}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/escalations/{escalation_id}")
async def get_escalation(escalation_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=404, detail="Escalation not found")
        escalation = await db.mlim_escalations.find_one(
            {"id": escalation_id, "user_id": current_user["id"]},
            {"_id": 0}
        )
        if not escalation:
            raise HTTPException(status_code=404, detail="Escalation not found")
        return escalation
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/mlim/escalations/{escalation_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.patch("/escalations/{escalation_id}")
async def update_escalation(
    escalation_id: str,
    request: EscalationUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=404, detail="Escalation not found")
        existing = await db.mlim_escalations.find_one(
            {"id": escalation_id, "user_id": current_user["id"]},
            {"_id": 0}
        )
        if not existing:
            raise HTTPException(status_code=404, detail="Escalation not found")

        update_fields = {
            "status": request.status,
            "reviewer_notes": request.reviewer_notes,
            "reviewed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        await db.mlim_escalations.update_one(
            {"id": escalation_id, "user_id": current_user["id"]},
            {"$set": update_fields},
        )
        updated = await db.mlim_escalations.find_one(
            {"id": escalation_id, "user_id": current_user["id"]},
            {"_id": 0}
        )
        return updated
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in PATCH /api/mlim/escalations/{escalation_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )
```

## `backend/app/routers/reports.py`

```python
from fastapi import APIRouter, HTTPException, Depends, Response
from app.services.report_service import generate_report
from app.services.evaluation_service import (
    evaluate_answer,
    is_skipped_answer,
    skipped_feedback,
    unscored_feedback,
)
from app.services.pdf_service import build_report_pdf
from app.database import get_db
from app.models.session import Session
from app.auth.dependencies import get_current_user
from app.core.llm_guard import llm_limit
from app.core import metrics
from datetime import datetime, timezone
import asyncio
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reports", tags=["reports"])

CHEATING_EVENT_TYPES = {
    "tab_switch", "copy_paste", "window_blur", "right_click", "devtools_open",
    "multiple_faces", "no_face", "mic_muted", "inactivity",
}
MAX_PARALLEL_EVALUATIONS = 3


@router.post("/generate/{session_id}")
async def generate(session_id: str, current_user: dict = Depends(llm_limit("report", 5))):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=503, detail="Database unavailable")
        data = None

        if db is not None:
            try:
                data = await db.sessions.find_one({"id": session_id, "user_id": current_user["id"]})
                if data:
                    data.pop("_id", None)
            except Exception as db_err:
                metrics.record_mongo_error(operation="sessions_find_one")
                logger.warning(f"DB read failed for session {session_id}: {db_err}")
                raise HTTPException(status_code=503, detail="Database error")

        if not data:
            raise HTTPException(status_code=404, detail="Session not found")

        session = Session(**data)

        feedback_by_qid = {f.question_id: f for f in session.feedbacks}
        answer_by_qid = {a.question_id: a for a in session.answers}

        limiter = asyncio.Semaphore(MAX_PARALLEL_EVALUATIONS)

        async def score_question(q):
            answer = answer_by_qid[q.id]
            if is_skipped_answer(answer.text):
                return skipped_feedback(q.id)
            try:
                async with limiter:
                    return await evaluate_answer(
                        question_id=q.id,
                        question_text=q.text,
                        category=str(q.category.value),
                        difficulty=str(q.difficulty.value),
                        answer_text=answer.text,
                        job_role=session.job_role,
                    )
            except Exception as eval_err:
                logger.warning(f"Eval error for question {q.id} in session {session_id}: {eval_err}")
                return unscored_feedback(q.id)

        pending = [
            q for q in session.questions
            if q.id in answer_by_qid
            and (q.id not in feedback_by_qid or feedback_by_qid[q.id].score is None)
        ]
        for feedback in await asyncio.gather(*(score_question(q) for q in pending)):
            feedback_by_qid[feedback.question_id] = feedback

        session.feedbacks = list(feedback_by_qid.values())

        integrity_events = data.get("integrity_events", [])
        tab_switches = sum(1 for e in integrity_events if e.get("event_type") == "tab_switch")
        cheating_detection_count = sum(
            1 for e in integrity_events if e.get("event_type") in CHEATING_EVENT_TYPES
        )
        copy_pastes = sum(1 for e in integrity_events if e.get("event_type") == "copy_paste")
        total_events = len(integrity_events)
        integrity_score = max(0, 100 - (total_events * 7))

        mlim_summary = {}
        if db is not None:
            try:
                mlim_cursor = db.mlim_analyses.find(
                    {"session_id": session_id, "user_id": current_user["id"]},
                    {"_id": 0}
                ).sort("timestamp", 1)
                mlim_docs = await mlim_cursor.to_list(length=200)
                if mlim_docs:
                    entropies = [d.get("ifl", {}).get("entropy", 0) for d in mlim_docs]
                    stress_vals = [d.get("gstl", {}).get("stress_indicators", 0) for d in mlim_docs]
                    engage_vals = [d.get("gstl", {}).get("engagement_level", 0) for d in mlim_docs]
                    last_gstl = mlim_docs[-1].get("gstl", {})
                    mlim_summary = {
                        "total_analyses": len(mlim_docs),
                        "average_entropy": round(sum(entropies) / len(entropies), 3),
                        "average_stress": round(sum(stress_vals) / len(stress_vals), 3),
                        "average_engagement": round(sum(engage_vals) / len(engage_vals), 3),
                        "session_trajectory": last_gstl.get("session_trajectory", "insufficient_data"),
                        "readiness_estimate": last_gstl.get("readiness_estimate", 0.5),
                        "goal_drift_count": sum(1 for d in mlim_docs if d.get("gstl", {}).get("goal_drift_detected")),
                        "affective_masking_count": sum(1 for d in mlim_docs if d.get("asl", {}).get("affective_masking_detected")),
                        "sarcasm_count": sum(1 for d in mlim_docs if d.get("pel", {}).get("sarcasm_detected")),
                    }
            except Exception as e:
                metrics.record_mongo_error(operation="mlim_analyses_find")
                logger.warning(f"MLIM summary skipped for session {session_id}: {e}")

        report = await generate_report(session)
        report.user_id = current_user["id"]
        report.mlim_summary = mlim_summary
        report.integrity_summary = {
            "integrity_score": integrity_score,
            "tab_switches": tab_switches,
            "copy_pastes": copy_pastes,
            "cheating_detection_count": cheating_detection_count,
            "total_violations": total_events,
            "advisory": True,
        }

        if db is not None:
            try:
                await db.reports.replace_one(
                    {"session_id": session_id, "user_id": current_user["id"]},
                    report.model_dump(),
                    upsert=True,
                )
            except Exception as db_error:
                metrics.record_mongo_error(operation="reports_save")
                logger.error(
                    f"Report save failed for session {session_id}, not marking session complete: {db_error}",
                    exc_info=True,
                )
                raise HTTPException(
                    status_code=500,
                    detail="Your report was generated but could not be saved. Please try again.",
                )

            try:
                await db.sessions.update_one(
                    {"id": session_id, "user_id": current_user["id"]},
                    {"$set": {
                        "overall_score": report.overall_score,
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                        "feedbacks": [f.model_dump() for f in session.feedbacks],
                        "answers": [a.model_dump() for a in session.answers],
                    }},
                )
            except Exception as db_error:
                metrics.record_mongo_error(operation="sessions_update")
                logger.warning(f"DB save skipped for session completion {session_id}: {db_error}")

        return report.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in POST /api/reports/generate/{session_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/sessions/all")
async def get_sessions(current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is not None:
            try:
                cursor = db.sessions.find(
                    {"user_id": current_user["id"]},
                    {"_id": 0, "questions": 0, "answers": 0, "feedbacks": 0, "integrity_events": 0}
                ).sort("created_at", -1).limit(50)
                sessions = await cursor.to_list(length=50)
                return {"sessions": sessions}
            except Exception as db_error:
                metrics.record_mongo_error(operation="sessions_list")
                logger.warning(f"DB read skipped for sessions list: {db_error}")
        return {"sessions": []}
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/reports/sessions/all for user "
            f"{current_user['id']}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/{session_id}/pdf")
async def get_report_pdf(session_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is None:
            raise HTTPException(status_code=503, detail="Database unavailable")

        data = None
        try:
            data = await db.reports.find_one(
                {"session_id": session_id, "user_id": current_user["id"]},
                {"_id": 0}
            )
        except Exception as db_error:
            metrics.record_mongo_error(operation="reports_find_one")
            logger.error(f"DB read error for report pdf {session_id}: {db_error}", exc_info=True)
            raise HTTPException(status_code=503, detail="Database error")

        if not data:
            raise HTTPException(
                status_code=404,
                detail="Report not found. Generate it first via POST /api/reports/generate/{session_id}",
            )

        try:
            pdf_bytes = build_report_pdf(data)
        except Exception as pdf_error:
            logger.error(f"PDF generation failed for report {session_id}: {pdf_error}", exc_info=True)
            raise HTTPException(status_code=500, detail="Could not generate the PDF report.")

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="InterviewIQ_Report_{session_id}.pdf"'
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/reports/{session_id}/pdf: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )


@router.get("/{session_id}")
async def get_report(session_id: str, current_user: dict = Depends(get_current_user)):
    try:
        db = get_db()
        if db is not None:
            try:
                data = await db.reports.find_one(
                    {"session_id": session_id, "user_id": current_user["id"]},
                    {"_id": 0}
                )
                if data:
                    return data
            except Exception as db_error:
                metrics.record_mongo_error(operation="reports_find_one")
                logger.error(f"DB read error for report {session_id}: {db_error}", exc_info=True)
                raise HTTPException(status_code=503, detail="Database error")
        raise HTTPException(status_code=404, detail="Report not found. Generate it first via POST /api/reports/generate/{session_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Unhandled error in GET /api/reports/{session_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="An unexpected error occurred. Please try again later."
        )
```

## `backend/app/routers/simulate.py`

```python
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
```

## `backend/app/services/mlim/asl.py`

```python
import math
import re
import logging
from typing import Optional, Tuple, Dict

from app.prompts.safety import USER_TEXT_NOTICE, delimit
from app.services.groq_service import call_groq_json
from app.models.mlim import ASLOutput
from app.core import metrics

logger = logging.getLogger(__name__)

FAST_MODEL = "openai/gpt-oss-20b"

NEGATIONS = {
    "not", "no", "never", "none", "nobody", "nothing", "neither", "nowhere",
    "cannot", "cant",
}

INTENSIFIERS: Dict[str, float] = {
    "very": 1.5, "extremely": 1.8, "incredibly": 1.8, "really": 1.3,
    "so": 1.3, "totally": 1.4, "absolutely": 1.6, "completely": 1.5,
    "utterly": 1.6, "highly": 1.4,
}

DAMPENERS: Dict[str, float] = {
    "slightly": 0.5, "somewhat": 0.6, "barely": 0.4, "hardly": 0.4,
    "kinda": 0.6, "rather": 0.7, "fairly": 0.7,
}

POLARITY_LEXICON: Dict[str, float] = {
    "good": 2.0, "great": 3.1, "excellent": 3.6, "amazing": 3.4, "awesome": 3.2,
    "fantastic": 3.3, "wonderful": 3.0, "love": 3.2, "loved": 3.0, "happy": 2.7,
    "pleased": 2.3, "confident": 2.2, "strong": 1.8, "nice": 1.8, "perfect": 3.5,
    "best": 2.9, "positive": 1.7, "success": 2.0, "successful": 2.1,
    "impressive": 2.4, "efficient": 1.6, "clear": 1.4, "clean": 1.2,
    "helpful": 1.8, "easy": 1.4, "smooth": 1.5, "well": 1.3, "solid": 1.6,
    "brilliant": 3.0, "outstanding": 3.1, "proud": 2.1, "comfortable": 1.6,
    "bad": -2.5, "terrible": -3.4, "awful": -3.1, "horrible": -3.4,
    "poor": -2.2, "weak": -1.8, "difficult": -1.5, "hard": -1.2,
    "confused": -1.8, "confusing": -1.8, "frustrated": -2.4,
    "frustrating": -2.4, "fail": -2.6, "failure": -2.7, "wrong": -2.0,
    "nervous": -1.6, "anxious": -1.8, "worried": -1.7, "stressed": -2.0,
    "struggle": -1.8, "struggling": -1.8, "unclear": -1.5, "messy": -1.6,
    "broken": -1.9, "worst": -3.2, "hate": -3.0, "hated": -2.8,
    "disappointing": -2.3, "disappointed": -2.3, "sad": -2.0, "angry": -2.5,
    "annoyed": -1.9, "uncomfortable": -1.6, "regret": -1.9,
}

_TOKEN_RE = re.compile(r"[a-z']+")
_CLAUSE_RE = re.compile(r"[.!?;,\n]+")
VALID_SENTIMENTS = ("positive", "negative", "neutral")


def _tokenize(text: str):
    return _TOKEN_RE.findall(text.lower())


def _is_negation(token: str) -> bool:
    return token in NEGATIONS or token.endswith("n't")


def lexicon_pass(text: str) -> Tuple[str, float, float]:
    clauses = [c for c in (_tokenize(part) for part in _CLAUSE_RE.split(text)) if c]
    if not clauses:
        return "neutral", 0.2, 0.0

    raw_score = 0.0
    matched = 0

    for tokens in clauses:
        for idx, token in enumerate(tokens):
            base = POLARITY_LEXICON.get(token)
            if base is None:
                continue

            window = tokens[max(0, idx - 3):idx]
            negate = any(_is_negation(w) for w in window)

            intensity = 1.0
            for w in window:
                if w in INTENSIFIERS:
                    intensity *= INTENSIFIERS[w]
                elif w in DAMPENERS:
                    intensity *= DAMPENERS[w]

            word_score = base * intensity
            if negate:
                word_score = -word_score * 0.74

            raw_score += word_score
            matched += 1

    if matched == 0:
        return "neutral", 0.25, 0.0

    normalized = raw_score / math.sqrt(matched)
    clipped = max(-1.0, min(1.0, normalized / 4.0))

    if clipped > 0.05:
        sentiment = "positive"
    elif clipped < -0.05:
        sentiment = "negative"
    else:
        sentiment = "neutral"

    confidence = min(1.0, 0.35 + abs(clipped) * 0.55 + min(matched, 5) * 0.04)
    return sentiment, round(confidence, 3), round(clipped, 3)


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _build_llm_prompt(
    utterance: str,
    face_snapshot: Optional[dict],
    voice_features: Optional[dict],
    lexicon_sentiment: str,
    lexicon_score: float,
) -> str:
    face_str = ""
    if face_snapshot:
        dominant = face_snapshot.get("dominantExpression", "neutral")
        expressions = face_snapshot.get("expressions")
        probability = _safe_float(expressions.get(str(dominant), 0)) if isinstance(expressions, dict) else 0.0
        face_str = f"\nFacial expression data (weak signal): dominant={delimit(dominant)} (probability={probability:.2f})"

    voice_str = ""
    if voice_features:
        pace = voice_features.get("pace", "unknown")
        energy = _safe_float(voice_features.get("energy", 0))
        voice_str = f"\nVoice features: pace={delimit(pace)}, energy={energy:.2f}"

    return f"""You are an affective computing system. Analyze this utterance for sentiment and dimensional affect.

{USER_TEXT_NOTICE}

Utterance: {delimit(utterance)}{face_str}{voice_str}

A deterministic lexicon pass independently estimated sentiment="{lexicon_sentiment}" with a normalized polarity score of {lexicon_score:.2f} (range -1.0 to 1.0). Use this as a weak prior, not ground truth; override it if the pragmatic or contextual meaning differs (e.g. sarcasm, negation, mixed affect).

Respond ONLY in this exact JSON format:
{{
  "sentiment": "positive|negative|neutral",
  "sentiment_confidence": <float 0.0-1.0>,
  "valence": <float -1.0 to 1.0, where -1=very negative, 1=very positive>,
  "arousal": <float 0.0-1.0, where 0=calm, 1=highly activated>,
  "uncertainty_s": <float 0.0-1.0, how uncertain is the sentiment classification>,
  "affective_masking_detected": <boolean, true if surface affect likely misrepresents underlying state>,
  "masking_reason": "<brief explanation if masking detected, else null>"
}}"""


def _reconcile(
    lexicon_sentiment: str,
    llm_sentiment: str,
    lexicon_confidence: float,
    llm_uncertainty: float,
) -> Tuple[bool, float]:
    disagreement = (
        lexicon_sentiment != "neutral"
        and llm_sentiment != "neutral"
        and lexicon_sentiment != llm_sentiment
    )
    adjusted_uncertainty = llm_uncertainty
    if disagreement:
        adjusted_uncertainty = min(1.0, llm_uncertainty + 0.3 + lexicon_confidence * 0.2)
    return disagreement, round(adjusted_uncertainty, 3)


async def compute_asl(
    utterance: str,
    face_snapshot: Optional[dict] = None,
    voice_features: Optional[dict] = None,
) -> ASLOutput:
    with metrics.time_mlim_stage("asl"):
        return await _compute_asl_impl(utterance, face_snapshot, voice_features)


async def _compute_asl_impl(
    utterance: str,
    face_snapshot: Optional[dict] = None,
    voice_features: Optional[dict] = None,
) -> ASLOutput:
    lexicon_sentiment, lexicon_confidence, lexicon_score = lexicon_pass(utterance)

    try:
        prompt = _build_llm_prompt(
            utterance, face_snapshot, voice_features, lexicon_sentiment, lexicon_score
        )
        data = await call_groq_json(prompt, model=FAST_MODEL)

        llm_sentiment = str(data.get("sentiment", "")).strip().lower()
        if llm_sentiment not in VALID_SENTIMENTS:
            llm_sentiment = lexicon_sentiment
        sentiment_confidence = max(0.0, min(1.0, _safe_float(data.get("sentiment_confidence", 0.5), 0.5)))
        valence = max(-1.0, min(1.0, _safe_float(data.get("valence", 0.0), 0.0)))
        arousal = max(0.0, min(1.0, _safe_float(data.get("arousal", 0.5), 0.5)))
        uncertainty_s = max(0.0, min(1.0, _safe_float(data.get("uncertainty_s", 0.5), 0.5)))
        affective_masking_detected = bool(data.get("affective_masking_detected", False))
        masking_reason = data.get("masking_reason")

        disagreement, uncertainty_s = _reconcile(
            lexicon_sentiment, llm_sentiment, lexicon_confidence, uncertainty_s
        )

        return ASLOutput(
            sentiment=llm_sentiment,
            sentiment_confidence=sentiment_confidence,
            valence=valence,
            arousal=arousal,
            uncertainty_s=uncertainty_s,
            affective_masking_detected=affective_masking_detected,
            masking_reason=masking_reason,
            lexicon_sentiment=lexicon_sentiment,
            lexicon_confidence=lexicon_confidence,
            lexicon_llm_disagreement=disagreement,
        )
    except Exception as e:
        logger.warning(f"ASL LLM pass failed, falling back to lexicon-only result: {e}")
        fallback_valence = max(-1.0, min(1.0, lexicon_score))
        return ASLOutput(
            sentiment=lexicon_sentiment,
            sentiment_confidence=lexicon_confidence,
            valence=fallback_valence,
            arousal=0.5,
            uncertainty_s=min(1.0, 0.6 + (1.0 - lexicon_confidence) * 0.4),
            affective_masking_detected=False,
            masking_reason=None,
            lexicon_sentiment=lexicon_sentiment,
            lexicon_confidence=lexicon_confidence,
            lexicon_llm_disagreement=False,
        )
```

## `backend/app/services/mlim/benchmark.py`

```python
import math
from collections import defaultdict
from typing import Dict, List, Tuple

from app.models.mlim import MLIMAnalysis, MIComparisonResult

SENTIMENT_ONLY_ACTION_MAP: Dict[str, str] = {
    "positive": "affirm",
    "negative": "comfort",
    "neutral": "neutral_ack",
}

DEFAULT_SENTIMENT_ONLY_ACTION = "neutral_ack"


def reduce_to_sentiment_only(analysis: MLIMAnalysis) -> str:
    return SENTIMENT_ONLY_ACTION_MAP.get(
        analysis.asl.sentiment, DEFAULT_SENTIMENT_ONLY_ACTION
    )


def _full_signal_bucket(analysis: MLIMAnalysis) -> str:
    return "::".join(
        (
            reduce_to_sentiment_only(analysis),
            analysis.gstl.dominant_goal,
            analysis.pel.primary_speech_act,
        )
    )


def entropy(dist: Dict[str, float]) -> float:
    total = sum(max(v, 0.0) for v in dist.values())
    if total <= 0:
        return 0.0
    return -sum(
        (v / total) * math.log(v / total)
        for v in dist.values()
        if v > 0.0
    )


def mutual_information(joint_counts: Dict[Tuple[str, str], int]) -> float:
    total = sum(joint_counts.values())
    if total <= 0:
        return 0.0

    x_marginal: Dict[str, float] = defaultdict(float)
    y_marginal: Dict[str, float] = defaultdict(float)
    joint_probs: Dict[Tuple[str, str], float] = {}

    for (x, y), count in joint_counts.items():
        if count <= 0:
            continue
        p_xy = count / total
        joint_probs[(x, y)] = p_xy
        x_marginal[x] += p_xy
        y_marginal[y] += p_xy

    mi = 0.0
    for (x, y), p_xy in joint_probs.items():
        denom = x_marginal[x] * y_marginal[y]
        if p_xy <= 0.0 or denom <= 0.0:
            continue
        mi += p_xy * math.log(p_xy / denom)

    return mi


def compute_mi_comparison(analyses: List[MLIMAnalysis]) -> MIComparisonResult:
    sentiment_joint_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    full_joint_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    sentiment_action_counts: Dict[str, int] = defaultdict(int)
    full_signal_bucket_counts: Dict[str, int] = defaultdict(int)

    for analysis in analyses:
        intent_label = analysis.ifl.intent_label
        sentiment_only_action = reduce_to_sentiment_only(analysis)
        full_signal_bucket = _full_signal_bucket(analysis)

        sentiment_joint_counts[(intent_label, sentiment_only_action)] += 1
        full_joint_counts[(intent_label, full_signal_bucket)] += 1
        sentiment_action_counts[sentiment_only_action] += 1
        full_signal_bucket_counts[full_signal_bucket] += 1

    sample_size = len(analyses)

    mi_sentiment_only = mutual_information(sentiment_joint_counts)
    mi_full_signal = mutual_information(full_joint_counts)

    sentiment_only_action_distribution = (
        {k: v / sample_size for k, v in sentiment_action_counts.items()}
        if sample_size > 0
        else {}
    )
    full_signal_action_distribution = (
        {k: v / sample_size for k, v in full_signal_bucket_counts.items()}
        if sample_size > 0
        else {}
    )

    return MIComparisonResult(
        mi_sentiment_only=mi_sentiment_only,
        mi_full_signal=mi_full_signal,
        mlim_strictly_more_informative=mi_full_signal > mi_sentiment_only,
        sample_size=sample_size,
        sentiment_only_action_distribution=sentiment_only_action_distribution,
        full_signal_action_distribution=full_signal_action_distribution,
    )
```

## `backend/app/services/mlim/ifl.py`

```python
import math
import logging
from typing import Dict, List, Optional, Tuple

from app.config import settings
from app.prompts.safety import USER_TEXT_NOTICE, delimit
from app.services.groq_service import call_groq_json
from app.services.mlim.explain import feature_attribution, counterfactual_explanation
from app.core import metrics
from app.models.mlim import (
    ASLOutput,
    PELOutput,
    GSTLOutput,
    IFLOutput,
    IntentLabel,
    InteractionEntry,
    MLIMAnalysis,
)

logger = logging.getLogger(__name__)

FAST_MODEL = "openai/gpt-oss-20b"

INTENT_LABELS: Tuple[str, ...] = tuple(label.value for label in IntentLabel)

MAXIM_KEYS = ("quantity", "quality", "relation", "manner")

FEATURE_INTENT_BOOSTS: Dict[str, Tuple[str, float]] = {
    "pragmatic_inversion": ("sarcastic_response", 2.5),
    "sarcasm_detected": ("sarcastic_response", 2.5),
    "is_face_saving": ("face_saving_assertion", 2.5),
    "is_requesting_challenge": ("request_for_challenge", 2.5),
    "is_signaling_confusion": ("expressing_confusion", 2.5),
    "is_expressing_frustration": ("expressing_confusion", 1.5),
    "is_seeking_validation": ("seeking_validation", 2.5),
    "is_committing_to_retry": ("committed_retry", 2.5),
}

INTENT_PRIOR_WEIGHTS: Dict[str, Dict[str, float]] = {
    feature_key: {label: weight}
    for feature_key, (label, weight) in FEATURE_INTENT_BOOSTS.items()
}

RESPONSE_MODIFIERS: Dict[str, str] = {
    "genuine_answer": "proceed_standard",
    "face_saving_assertion": "gentle_probe",
    "request_for_challenge": "escalate_difficulty",
    "expressing_confusion": "clarify_and_simplify",
    "sarcastic_response": "acknowledge_and_redirect",
    "seeking_validation": "validate_and_reinforce",
    "committed_retry": "encourage_retry",
    "off_topic": "redirect_to_question",
}


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _uniform_intent_distribution() -> Dict[str, float]:
    return {label: 1.0 / len(INTENT_LABELS) for label in INTENT_LABELS}


def _normalize_distribution(dist: Dict[str, float]) -> Dict[str, float]:
    cleaned = {label: max(_safe_float(dist.get(label, 0.0)), 0.0) for label in INTENT_LABELS}
    total = sum(cleaned.values())
    if total <= 0:
        return _uniform_intent_distribution()
    return {k: v / total for k, v in cleaned.items()}


def build_feature_vector(
    asl: ASLOutput,
    pel: PELOutput,
    gstl: GSTLOutput,
    longitudinal_history: List[InteractionEntry],
) -> Dict[str, float]:
    features: Dict[str, float] = {}

    features["valence"] = asl.valence
    features["arousal"] = asl.arousal
    features["sentiment_confidence"] = asl.sentiment_confidence
    features["uncertainty_s"] = asl.uncertainty_s

    for score in pel.concurrent_speech_acts:
        act_value = score.act.value if hasattr(score.act, "value") else str(score.act)
        features[f"speech_act_conf_{act_value}"] = float(score.confidence)

    features["sarcasm_detected"] = 1.0 if pel.sarcasm_detected else 0.0
    features["pragmatic_inversion"] = 1.0 if pel.pragmatic_inversion else 0.0
    features["is_requesting_challenge"] = 1.0 if pel.is_requesting_challenge else 0.0
    features["is_expressing_frustration"] = 1.0 if pel.is_expressing_frustration else 0.0
    features["is_signaling_confusion"] = 1.0 if pel.is_signaling_confusion else 0.0
    features["is_face_saving"] = 1.0 if pel.is_face_saving else 0.0
    features["is_seeking_validation"] = 1.0 if pel.is_seeking_validation else 0.0
    features["is_committing_to_retry"] = 1.0 if pel.is_committing_to_retry else 0.0

    for maxim_key in MAXIM_KEYS:
        violated = pel.maxim_violations.get(maxim_key, False)
        features[f"maxim_violation_{maxim_key}"] = 1.0 if violated else 0.0

    for goal_key, belief in gstl.goal_belief_distribution.items():
        features[f"goal_belief_{goal_key}"] = float(belief)

    features["engagement_level"] = gstl.engagement_level
    features["stress_indicators"] = gstl.stress_indicators
    features["readiness_estimate"] = gstl.readiness_estimate
    features["goal_drift_detected"] = 1.0 if gstl.goal_drift_detected else 0.0

    if longitudinal_history:
        scores = [float(entry.score) for entry in longitudinal_history]
        n = len(scores)
        mean_score = sum(scores) / n
        features["history_mean_score"] = mean_score

        if n >= 2:
            mean_x = (n - 1) / 2.0
            numerator = sum((i - mean_x) * (scores[i] - mean_score) for i in range(n))
            denominator = sum((i - mean_x) ** 2 for i in range(n))
            slope = numerator / denominator if denominator != 0 else 0.0
            features["history_trend_sign"] = 1.0 if slope > 0 else (-1.0 if slope < 0 else 0.0)
        else:
            features["history_trend_sign"] = 0.0
    else:
        features["history_mean_score"] = 0.0
        features["history_trend_sign"] = 0.0

    return features


def apply_feature_weighted_prior(
    base_distribution: Dict[str, float],
    feature_vector: Dict[str, float],
) -> Dict[str, float]:
    normalized = _normalize_distribution(base_distribution)
    weighted = dict(normalized)

    for feature_key, (label, boost_weight) in FEATURE_INTENT_BOOSTS.items():
        signal = max(0.0, min(1.0, _safe_float(feature_vector.get(feature_key, 0.0))))
        if signal > 0.0 and label in weighted:
            weighted[label] = weighted[label] * (1.0 + boost_weight * signal)

    total = sum(weighted.values())
    if total <= 0:
        return _uniform_intent_distribution()
    return {k: v / total for k, v in weighted.items()}


def compute_confidence(distribution: Dict[str, float]) -> Tuple[str, float]:
    if not distribution:
        uniform = _uniform_intent_distribution()
        label = max(uniform, key=uniform.get)
        return label, uniform[label]
    label = max(distribution, key=distribution.get)
    return label, distribution[label]


def compute_uncertainty(distribution: Dict[str, float]) -> float:
    return -sum(p * math.log(p) for p in distribution.values() if p > 0.0)


def _build_prompt(
    utterance: str,
    question_text: str,
    job_role: str,
    asl: ASLOutput,
    pel: PELOutput,
    gstl: GSTLOutput,
) -> str:
    return f"""You are the Intent Fusion Layer of an AI interview coaching system, integrating
affective (Layer 1), pragmatic (Layer 2), and goal-state (Layer 3) signals into a distribution
over the speaker's underlying communicative intent for this turn.

{USER_TEXT_NOTICE}

Job Role: {delimit(job_role)}
Current Question: "{question_text}"
Current Utterance: {delimit(utterance)}

Affective signals (Layer 1): sentiment={asl.sentiment}, valence={asl.valence:.2f}, arousal={asl.arousal:.2f}, affective_masking_detected={asl.affective_masking_detected}
Pragmatic signals (Layer 2): primary_speech_act={pel.primary_speech_act}, sarcasm_detected={pel.sarcasm_detected}, pragmatic_inversion={pel.pragmatic_inversion}, is_face_saving={pel.is_face_saving}, is_requesting_challenge={pel.is_requesting_challenge}, is_signaling_confusion={pel.is_signaling_confusion}, is_seeking_validation={pel.is_seeking_validation}, is_committing_to_retry={pel.is_committing_to_retry}
Goal-state signals (Layer 3): dominant_goal={gstl.dominant_goal}, session_trajectory={gstl.session_trajectory}, goal_drift_detected={gstl.goal_drift_detected}, engagement_level={gstl.engagement_level:.2f}, stress_indicators={gstl.stress_indicators:.2f}
Gricean maxims violated: {", ".join(k for k, v in pel.maxim_violations.items() if v) or "none"}
Implicature: {delimit(pel.gricean_implicature)}

Estimate a probability distribution over the following candidate intent labels, reflecting what
the speaker most plausibly meant by this utterance:
{", ".join(INTENT_LABELS)}

Respond ONLY in this exact JSON format:
{{
  "intent_distribution": {{
    "genuine_answer": <float 0.0-1.0>,
    "face_saving_assertion": <float 0.0-1.0>,
    "request_for_challenge": <float 0.0-1.0>,
    "expressing_confusion": <float 0.0-1.0>,
    "sarcastic_response": <float 0.0-1.0>,
    "seeking_validation": <float 0.0-1.0>,
    "committed_retry": <float 0.0-1.0>,
    "off_topic": <float 0.0-1.0>
  }}
}}"""


def _build_clarification_prompt(intent_label: str, question_text: str) -> str:
    if intent_label == "expressing_confusion":
        return f"It sounds like the question may not have been fully clear — would it help to rephrase \"{question_text}\"?"
    return "Could you clarify what you meant by that last response?"


def _detect_failure_mode(
    intent_label: str,
    intent_confidence: float,
    pel: PELOutput,
    gstl: GSTLOutput,
    entropy_value: float,
    max_entropy: float,
    model_available: bool = True,
) -> Tuple[str, Optional[str]]:
    if intent_label == "off_topic" and intent_confidence > 0.4:
        return (
            "topic_drift",
            "The response was classified as off-topic relative to the question asked.",
        )

    if pel.pragmatic_inversion and intent_label != "sarcastic_response":
        return (
            "unresolved_sarcasm_ambiguity",
            "Literal and pragmatic valence diverge but the intent classifier did not converge on sarcasm.",
        )

    if gstl.goal_drift_detected and intent_label == "genuine_answer" and intent_confidence < 0.4:
        return (
            "goal_intent_mismatch",
            "Session-level goal drift was detected while the turn-level intent remains ambiguous.",
        )

    if model_available and max_entropy > 0 and entropy_value > max_entropy * 0.9:
        return (
            "high_ambiguity",
            "The intent distribution is close to uniform across all candidate labels.",
        )

    return "none", None


async def compute_ifl(
    asl: ASLOutput,
    pel: PELOutput,
    gstl: GSTLOutput,
    utterance: str,
    question_text: str,
    job_role: str,
    longitudinal_history: List[InteractionEntry],
) -> IFLOutput:
    with metrics.time_mlim_stage("ifl"):
        return await _compute_ifl_impl(
            asl=asl,
            pel=pel,
            gstl=gstl,
            utterance=utterance,
            question_text=question_text,
            job_role=job_role,
            longitudinal_history=longitudinal_history,
        )


async def _compute_ifl_impl(
    asl: ASLOutput,
    pel: PELOutput,
    gstl: GSTLOutput,
    utterance: str,
    question_text: str,
    job_role: str,
    longitudinal_history: List[InteractionEntry],
) -> IFLOutput:
    feature_vector = build_feature_vector(asl, pel, gstl, longitudinal_history)

    model_available = True
    try:
        prompt = _build_prompt(utterance, question_text, job_role, asl, pel, gstl)
        data = await call_groq_json(prompt, model=FAST_MODEL)
        scores = data.get("intent_distribution")
        if not isinstance(scores, dict) or not any(_safe_float(scores.get(label)) > 0 for label in INTENT_LABELS):
            raise ValueError("IFL returned no usable intent distribution")
        raw_distribution = _normalize_distribution(scores)
    except Exception as e:
        model_available = False
        logger.warning(f"IFL LLM pass failed, falling back to uniform prior: {e}")
        raw_distribution = _uniform_intent_distribution()

    adjusted_distribution = apply_feature_weighted_prior(raw_distribution, feature_vector)
    intent_label, intent_confidence = compute_confidence(adjusted_distribution)
    entropy_value = compute_uncertainty(adjusted_distribution)
    max_entropy = math.log(len(INTENT_LABELS))

    should_solicit_clarification = (
        (model_available and entropy_value > settings.mlim_clarification_entropy_threshold)
        or intent_label == "expressing_confusion"
    )
    clarification_prompt = (
        _build_clarification_prompt(intent_label, question_text)
        if should_solicit_clarification
        else None
    )

    failure_mode_detected, failure_mode_explanation = _detect_failure_mode(
        intent_label, intent_confidence, pel, gstl, entropy_value, max_entropy, model_available
    )

    attributions = feature_attribution(
        feature_vector, adjusted_distribution, intent_label, INTENT_PRIOR_WEIGHTS
    )

    temp_ifl = IFLOutput(
        intent_label=intent_label,
        intent_confidence=intent_confidence,
        intent_distribution=adjusted_distribution,
        raw_intent_distribution=raw_distribution,
        feature_vector=feature_vector,
        entropy=entropy_value,
        should_solicit_clarification=should_solicit_clarification,
        clarification_prompt=clarification_prompt,
        intent_aware_response_modifier=RESPONSE_MODIFIERS.get(intent_label, "proceed_standard"),
        failure_mode_detected=failure_mode_detected,
        failure_mode_explanation=failure_mode_explanation,
        attributions=attributions,
        counterfactual="",
    )

    temp_analysis = MLIMAnalysis(
        session_id="",
        question_text=question_text,
        utterance=utterance,
        asl=asl,
        pel=pel,
        gstl=gstl,
        ifl=temp_ifl,
    )

    counterfactual = await counterfactual_explanation(temp_analysis)

    return IFLOutput(
        intent_label=intent_label,
        intent_confidence=intent_confidence,
        intent_distribution=adjusted_distribution,
        raw_intent_distribution=raw_distribution,
        feature_vector=feature_vector,
        entropy=entropy_value,
        should_solicit_clarification=should_solicit_clarification,
        clarification_prompt=clarification_prompt,
        intent_aware_response_modifier=RESPONSE_MODIFIERS.get(intent_label, "proceed_standard"),
        failure_mode_detected=failure_mode_detected,
        failure_mode_explanation=failure_mode_explanation,
        attributions=attributions,
        counterfactual=counterfactual,
    )
```

## `backend/app/services/mlim/pel.py`

```python
import logging
from typing import List, Optional

from app.config import settings
from app.prompts.safety import USER_TEXT_NOTICE, delimit
from app.services.groq_service import call_groq_json
from app.models.mlim import ASLOutput, PELOutput, SpeechActType, SpeechActRoleScore
from app.core import metrics

logger = logging.getLogger(__name__)

FAST_MODEL = "openai/gpt-oss-20b"

MAXIM_KEYS = ("quantity", "quality", "relation", "manner")
INVERSION_MIN_VALENCE = 0.1
LITERAL_POLARITY = {"positive": 1.0, "negative": -1.0}

_VALID_ACTS = {act.value for act in SpeechActType}


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _build_context_str(context: List[str]) -> str:
    if not context:
        return "No prior context."
    horizon = settings.mlim_context_horizon_k
    return "\n".join([f"Turn {i + 1}: {delimit(u)}" for i, u in enumerate(context[-horizon:])])


def _build_prompt(utterance: str, context: List[str], asl: ASLOutput, question_text: str = "") -> str:
    context_str = _build_context_str(context)

    return f"""You are a computational pragmatics system implementing speech act theory (Austin/Searle) and Gricean pragmatics.

{USER_TEXT_NOTICE}

Interview question being answered: {delimit(question_text) if question_text else "Not provided."}

Candidate's earlier answers in this interview:
{context_str}

Current utterance: {delimit(utterance)}

Upstream affective analysis (Layer 1 - ASL) has already been computed for this utterance:
- Surface sentiment: {asl.sentiment} (confidence: {asl.sentiment_confidence:.2f})
- Valence: {asl.valence:.2f}, Arousal: {asl.arousal:.2f}
- Lexicon sentiment: {asl.lexicon_sentiment}
- Affective masking detected: {asl.affective_masking_detected}

Analyze the illocutionary force and pragmatic features of the utterance. Per Searle's taxonomy, every
illocutionary act belongs to exactly one of five categories: directive, commissive, expressive,
declarative, representative. "Interrogative" is a surface grammatical form, not an illocutionary
category, so classify it separately as a boolean flag.

An utterance may simultaneously perform more than one speech act (e.g. an utterance can be
simultaneously expressive and commissive). List every concurrent speech act you detect with an
independent confidence score, rather than forcing a single label.

Also assess whether the utterance's pragmatically-inferred valence (the emotional stance implied by
context, tone, and implicature) diverges from its literal/lexical valence, and evaluate the utterance
against Grice's four conversational maxims (quantity, quality, relation, manner).

Respond ONLY in this exact JSON format:
{{
  "concurrent_speech_acts": [
    {{"act": "directive|commissive|expressive|declarative|representative", "confidence": <float 0.0-1.0>}}
  ],
  "is_interrogative": <boolean, true if the utterance is grammatically a question>,
  "sarcasm_detected": <boolean>,
  "pragmatic_valence": <float -1.0 to 1.0, the pragmatically-inferred valence, independent of literal sentiment>,
  "illocutionary_force_features": {{
    "is_requesting_challenge": <boolean>,
    "is_expressing_frustration": <boolean>,
    "is_signaling_confusion": <boolean>,
    "is_face_saving": <boolean>,
    "is_seeking_validation": <boolean>,
    "is_committing_to_retry": <boolean>
  }},
  "maxim_violations": {{
    "quantity": <boolean, true if the utterance says too much or too little relative to what is required>,
    "quality": <boolean, true if the utterance asserts something the speaker lacks evidence for or believes false>,
    "relation": <boolean, true if the utterance is not relevant to the current question/context>,
    "manner": <boolean, true if the utterance is obscure, ambiguous, or disorderly>
  }},
  "gricean_implicature": "<what the utterance implies beyond its literal content>",
  "pragmatic_context_label": "<one phrase describing the pragmatic situation>"
}}"""


def _parse_concurrent_speech_acts(raw: List[dict]) -> List[SpeechActRoleScore]:
    parsed: List[SpeechActRoleScore] = []
    if not raw:
        return parsed

    for entry in raw:
        if not isinstance(entry, dict):
            continue
        act = entry.get("act")
        if act not in _VALID_ACTS:
            continue
        confidence = max(0.0, min(1.0, _safe_float(entry.get("confidence", 0.5), 0.5)))
        parsed.append(SpeechActRoleScore(act=SpeechActType(act), confidence=confidence))

    return parsed


def _normalize_maxim_violations(raw: Optional[dict]) -> dict:
    raw = raw or {}
    return {key: bool(raw.get(key, False)) for key in MAXIM_KEYS}


def detect_pragmatic_inversion(asl: ASLOutput, pel_raw: dict) -> bool:
    literal_valence = LITERAL_POLARITY.get(asl.lexicon_sentiment, asl.valence)
    pragmatic_valence = _safe_float(pel_raw.get("pragmatic_valence", 0.0))

    if abs(literal_valence) < INVERSION_MIN_VALENCE or abs(pragmatic_valence) < INVERSION_MIN_VALENCE:
        return False

    return (literal_valence > 0.0) != (pragmatic_valence > 0.0)


async def compute_pel(utterance: str, context: List[str], asl: ASLOutput, question_text: str = "") -> PELOutput:
    with metrics.time_mlim_stage("pel"):
        return await _compute_pel_impl(utterance, context, asl, question_text)


async def _compute_pel_impl(utterance: str, context: List[str], asl: ASLOutput, question_text: str = "") -> PELOutput:
    try:
        prompt = _build_prompt(utterance, context, asl, question_text)
        data = await call_groq_json(prompt, model=FAST_MODEL)

        concurrent_speech_acts = _parse_concurrent_speech_acts(
            data.get("concurrent_speech_acts", [])
        )
        if not concurrent_speech_acts:
            concurrent_speech_acts = [
                SpeechActRoleScore(act=SpeechActType.representative, confidence=0.5)
            ]

        ranked = sorted(concurrent_speech_acts, key=lambda s: s.confidence, reverse=True)
        primary = ranked[0]
        secondary = [s.act.value for s in ranked[1:]]

        ilf = data.get("illocutionary_force_features", {})
        maxim_violations = _normalize_maxim_violations(data.get("maxim_violations"))
        pragmatic_inversion = detect_pragmatic_inversion(asl, data)

        return PELOutput(
            primary_speech_act=primary.act.value,
            speech_act_confidence=primary.confidence,
            secondary_speech_acts=secondary,
            concurrent_speech_acts=concurrent_speech_acts,
            is_interrogative=bool(data.get("is_interrogative", False)),
            sarcasm_detected=bool(data.get("sarcasm_detected", False)),
            pragmatic_inversion=pragmatic_inversion,
            is_requesting_challenge=bool(ilf.get("is_requesting_challenge", False)),
            is_expressing_frustration=bool(ilf.get("is_expressing_frustration", False)),
            is_signaling_confusion=bool(ilf.get("is_signaling_confusion", False)),
            is_face_saving=bool(ilf.get("is_face_saving", False)),
            is_seeking_validation=bool(ilf.get("is_seeking_validation", False)),
            is_committing_to_retry=bool(ilf.get("is_committing_to_retry", False)),
            maxim_violations=maxim_violations,
            gricean_implicature=data.get("gricean_implicature", ""),
            pragmatic_context_label=data.get("pragmatic_context_label", ""),
        )
    except Exception as e:
        logger.warning(f"PEL LLM pass failed, falling back to default result: {e}")
        fallback_act = SpeechActRoleScore(act=SpeechActType.representative, confidence=0.3)
        return PELOutput(
            primary_speech_act=fallback_act.act.value,
            speech_act_confidence=fallback_act.confidence,
            secondary_speech_acts=[],
            concurrent_speech_acts=[fallback_act],
            is_interrogative=False,
            sarcasm_detected=False,
            pragmatic_inversion=False,
            is_requesting_challenge=False,
            is_expressing_frustration=False,
            is_signaling_confusion=False,
            is_face_saving=False,
            is_seeking_validation=False,
            is_committing_to_retry=False,
            maxim_violations=_normalize_maxim_violations(None),
            gricean_implicature="",
            pragmatic_context_label="",
        )
```

## `backend/app/services/mlim_service.py`

```python
from typing import List, Optional, Dict
from app.services.mlim.asl import compute_asl
from app.services.mlim.pel import compute_pel
from app.services.mlim.gstl import compute_gstl
from app.services.mlim.ifl import compute_ifl
from app.models.mlim import (
    ASLOutput, PELOutput, GSTLOutput, IFLOutput, MLIMAnalysis,
    GoalState, InteractionEntry,
)


async def run_asl(
    utterance: str,
    face_snapshot: Optional[dict] = None,
    voice_features: Optional[dict] = None,
) -> ASLOutput:
    return await compute_asl(utterance, face_snapshot, voice_features)


async def run_pel(utterance: str, context: List[str], asl: ASLOutput, question_text: str = "") -> PELOutput:
    return await compute_pel(utterance, context, asl, question_text)


async def run_gstl(
    utterance: str,
    job_role: str,
    question_text: str,
    prior_goal_state: Optional[GoalState],
    interaction_history: List[InteractionEntry],
    asl: ASLOutput,
    pel: PELOutput,
    belief_history: Optional[List[Dict[str, float]]] = None,
) -> GSTLOutput:
    return await compute_gstl(
        utterance=utterance,
        job_role=job_role,
        question_text=question_text,
        prior_goal_state=prior_goal_state,
        interaction_history=interaction_history,
        asl=asl,
        pel=pel,
        belief_history=belief_history,
    )


async def run_ifl(
    asl: ASLOutput,
    pel: PELOutput,
    gstl: GSTLOutput,
    utterance: str,
    question_text: str,
    job_role: str,
    longitudinal_history: List[InteractionEntry],
) -> IFLOutput:
    return await compute_ifl(
        asl=asl,
        pel=pel,
        gstl=gstl,
        utterance=utterance,
        question_text=question_text,
        job_role=job_role,
        longitudinal_history=longitudinal_history,
    )


async def run_mlim_pipeline(
    utterance: str,
    question_text: str,
    job_role: str,
    session_id: str,
    context_utterances: List[str],
    interaction_history: List[InteractionEntry],
    prior_goal_state: Optional[GoalState],
    face_snapshot: Optional[dict] = None,
    voice_features: Optional[dict] = None,
    belief_history: Optional[List[Dict[str, float]]] = None,
) -> MLIMAnalysis:
    asl = await run_asl(utterance, face_snapshot, voice_features)
    pel = await run_pel(utterance, context_utterances, asl, question_text)

    gstl = await run_gstl(
        utterance=utterance,
        job_role=job_role,
        question_text=question_text,
        prior_goal_state=prior_goal_state,
        interaction_history=interaction_history,
        asl=asl,
        pel=pel,
        belief_history=belief_history,
    )

    ifl = await run_ifl(
        asl=asl,
        pel=pel,
        gstl=gstl,
        utterance=utterance,
        question_text=question_text,
        job_role=job_role,
        longitudinal_history=interaction_history,
    )

    return MLIMAnalysis(
        session_id=session_id,
        question_text=question_text,
        utterance=utterance,
        asl=asl,
        pel=pel,
        gstl=gstl,
        ifl=ifl,
        face_snapshot=face_snapshot,
        voice_features=voice_features,
    )
```

## `backend/app/services/report_service.py`

```python
from app.models.session import Session, Feedback
from app.models.report import Report, CategoryScore
from app.services.groq_service import call_groq_json
from app.services.evaluation_service import is_skipped_answer
from collections import Counter
from typing import Optional
import logging

logger = logging.getLogger(__name__)


def _question_status(feedback, answer) -> str:
    if feedback is not None and feedback.correctness == "Skipped":
        return "skipped"
    if feedback is not None and feedback.score is not None:
        return "scored"
    if answer is None or is_skipped_answer(answer.text):
        return "skipped"
    return "not_scored"


def _coverage_score(questions, statuses, feedback_by_qid) -> Optional[float]:
    counted = [q for q in questions if statuses[q.id] != "not_scored"]
    if not counted:
        return None
    total = sum(feedback_by_qid[q.id].score for q in counted if statuses[q.id] == "scored")
    return round(total / len(counted), 1)


async def generate_report(session: Session) -> Report:
    feedback_by_qid = {f.question_id: f for f in session.feedbacks}
    answer_by_qid = {a.question_id: a for a in session.answers}
    statuses = {
        q.id: _question_status(feedback_by_qid.get(q.id), answer_by_qid.get(q.id))
        for q in session.questions
    }
    answered_questions = [q for q in session.questions if statuses[q.id] == "scored"]
    skipped_count = sum(1 for s in statuses.values() if s == "skipped")
    not_scored_count = sum(1 for s in statuses.values() if s == "not_scored")

    overall = _coverage_score(session.questions, statuses, feedback_by_qid)
    tech_score = _coverage_score(
        [q for q in session.questions if q.category.value == "technical"], statuses, feedback_by_qid
    )
    comm_score = _coverage_score(
        [q for q in session.questions if q.category.value in ("behavioral", "scenario")],
        statuses,
        feedback_by_qid,
    )

    question_breakdown = []
    for q in session.questions:
        status = statuses[q.id]
        f = feedback_by_qid.get(q.id)
        a = answer_by_qid.get(q.id)
        scored = status == "scored"
        question_breakdown.append({
            "question": q.text,
            "category": q.category.value,
            "difficulty": q.difficulty.value,
            "answer": a.text if a else "(No answer provided)",
            "score": f.score if scored else (0 if status == "skipped" else None),
            "correctness": f.correctness if scored else ("Skipped" if status == "skipped" else "Not Scored"),
            "sentiment": f.sentiment if scored else "",
            "intent": f.intent if scored else "",
            "answer_tips": f.answer_tips if scored else [],
            "ideal_answer": f.ideal_answer if scored else "",
        })

    report = Report(
        session_id=session.id,
        job_role=session.job_role,
        mode=str(session.mode.value) if hasattr(session.mode, "value") else str(session.mode),
        overall_score=overall,
        category_scores=CategoryScore(technical_knowledge=tech_score, communication=comm_score),
        question_breakdown=question_breakdown,
        total_questions=len(session.questions),
        completed_questions=len(answered_questions) + not_scored_count,
        scored_questions=len(answered_questions),
        skipped_questions=skipped_count,
        not_scored_questions=not_scored_count,
    )

    if not answered_questions:
        return report

    feedbacks = [feedback_by_qid[q.id] for q in answered_questions]

    sentiment_counts = Counter(f.sentiment for f in feedbacks if f.sentiment)
    intent_counts = Counter(f.intent for f in feedbacks if f.intent)
    dominant_sentiment = sentiment_counts.most_common(1)[0][0] if sentiment_counts else "neutral"
    dominant_intent = intent_counts.most_common(1)[0][0] if intent_counts else "not detected"

    topic_lines = []
    for q in answered_questions:
        f = feedback_by_qid[q.id]
        if f.weaknesses:
            topic_lines.append(f"- [{q.category.value}] {q.text[:80]}: {', '.join(f.weaknesses[:2])}")

    prompt = f"""Based on a completed interview session, generate a brutally honest, highly specific performance analysis.

Job Role: {session.job_role}
Overall Score: {overall}/10
Total Questions: {len(session.questions)}
Scored Questions: {len(answered_questions)}
Skipped Questions (counted as zero): {skipped_count}
Questions that could not be scored (ignore these): {not_scored_count}
Dominant emotional sentiment detected across answers: {dominant_sentiment} (distribution: {dict(sentiment_counts)})
Dominant intent detected across answers: {dominant_intent} (distribution: {dict(intent_counts)})
Per-question weaknesses:
{chr(10).join(topic_lines) if topic_lines else 'None identified'}

Return ONLY valid JSON in this exact format:
{{
  "weak_areas": ["Topic Name: specific gap observed", "Another Topic: specific gap observed"],
  "recommended_topics": ["topic1", "topic2", "topic3", "topic4"],
  "suggested_improvements": ["improvement1", "improvement2", "improvement3"],
  "communication_improvement": ["specific tip on verbal/written communication 1", "tip 2", "tip 3"],
  "brutal_assessment": "A short, blunt, no-fluff paragraph (4-6 sentences) telling the candidate exactly where they stand and what will actually happen in a real interview loop if nothing changes. Do not soften this unnecessarily, but stay factual and constructive.",
  "overall_sentiment": "one or two sentences describing the emotional tone of the candidate across the ENTIRE session (e.g. confidence trajectory, visible stress points, moments that looked rehearsed or evasive)",
  "overall_intent": "one or two sentences describing what the candidate's answers, taken together, suggest about their actual intent in this interview (genuinely engaging, coasting, overcompensating, testing the system, etc.)",
  "hiring_recommendation": "Strong Hire|Hire|Maybe|No Hire"
}}

The "weak_areas" list MUST be organized topic by topic (e.g. "System Design: ...", "SQL: ...", "Communication: ..."), not generic statements.

Scoring guide for hiring_recommendation:
- Strong Hire: overall score 8.5 or above, no major weaknesses
- Hire: overall score 7.0 to 8.4, minor gaps only
- Maybe: overall score 5.0 to 6.9, some significant gaps
- No Hire: overall score below 5.0 or critical knowledge gaps for the role"""

    try:
        ai_data = await call_groq_json(prompt, max_tokens=4096)
    except Exception as e:
        logger.warning(f"Narrative analysis failed for session {session.id}, returning scores only: {e}")
        report.overall_sentiment = dominant_sentiment
        report.overall_intent = dominant_intent
        return report

    hiring_rec = ai_data.get("hiring_recommendation", "Maybe")
    valid_recs = {"Strong Hire", "Hire", "Maybe", "No Hire"}
    if hiring_rec not in valid_recs:
        hiring_rec = "Maybe"

    report.weak_areas = ai_data.get("weak_areas", [])
    report.recommended_topics = ai_data.get("recommended_topics", [])
    report.suggested_improvements = ai_data.get("suggested_improvements", [])
    report.communication_improvement = ai_data.get("communication_improvement", [])
    report.brutal_assessment = ai_data.get("brutal_assessment", "")
    report.overall_sentiment = ai_data.get("overall_sentiment", dominant_sentiment)
    report.overall_intent = ai_data.get("overall_intent", dominant_intent)
    report.hiring_recommendation = hiring_rec
    return report
```

## `backend/tests/test_mlim_accuracy.py` (new file)

```python
from unittest.mock import AsyncMock

from app.services.mlim.asl import compute_asl, lexicon_pass
from app.services.mlim.ifl import compute_ifl
from app.services.mlim.pel import compute_pel, detect_pragmatic_inversion
from tests.test_ifl import _make_asl, _make_gstl, _make_pel


def test_negation_does_not_cross_clause_boundary():
    assert lexicon_pass("No, great question")[0] == "positive"


def test_inversion_uses_literal_wording_not_contextual_valence():
    asl = _make_asl().model_copy(update={"lexicon_sentiment": "positive", "valence": -0.7})
    assert detect_pragmatic_inversion(asl, {"pragmatic_valence": -0.6}) is True


async def test_unknown_sentiment_label_is_normalized(monkeypatch):
    monkeypatch.setattr("app.services.mlim.asl.call_groq_json", AsyncMock(return_value={"sentiment": "Mixed"}))
    result = await compute_asl("This went great")
    assert result.sentiment == "positive"


async def test_pel_prompt_includes_the_question(monkeypatch):
    mock = AsyncMock(return_value={})
    monkeypatch.setattr("app.services.mlim.pel.call_groq_json", mock)
    await compute_pel("answer", [], _make_asl(), "Why do you want this role?")
    assert "Why do you want this role?" in mock.await_args.args[0]


async def test_ifl_outage_does_not_ask_for_clarification(monkeypatch):
    failing = AsyncMock(side_effect=RuntimeError("down"))
    monkeypatch.setattr("app.services.mlim.ifl.call_groq_json", failing)
    monkeypatch.setattr("app.services.mlim.explain.call_groq_json", failing)
    result = await compute_ifl(_make_asl(), _make_pel(), _make_gstl(), "answer", "question", "role", [])
    assert result.should_solicit_clarification is False
    assert result.failure_mode_detected == "none"
```

## `frontend/app/practice/page.tsx`

```tsx
"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { saveSession } from "@/lib/storage";
import { useResumableSession } from "@/hooks/useResumableSession";
import { ErrorState } from "@/components/ui/ErrorState";
import { evaluateAnswer, generateReport } from "@/lib/api";
import { Question, Feedback } from "@/types";
import { VideoPanel, FaceDetectionData } from "@/components/interview/VideoPanel";
import { FeedbackCard } from "@/components/interview/FeedbackCard";
import { TimerBar } from "@/components/interview/TimerBar";
import { InterviewerAvatar } from "@/components/interview/InterviewerAvatar";
import { LiveAnalyticsPanel } from "@/components/interview/LiveAnalyticsPanel";
import { VoiceAnswerPanel } from "@/components/interview/VoiceAnswerPanel";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { useToast } from "@/hooks/useToast";
import { useMLIM } from "@/hooks/useMLIM";
import { useCheatingDetection } from "@/hooks/useCheatingDetection";
import { useCountdown } from "@/hooks/useCountdown";
import { useAnswerDraft } from "@/hooks/useAnswerDraft";
import { unlockSpeechSynthesis } from "@/lib/speech";
import type { FinalizeReason } from "@/hooks/useInterviewVoiceInput";
import { ChevronRight, AlertTriangle, Keyboard, Mic, Volume2, VolumeX, SkipForward, Play } from "lucide-react";

type InputMode = "text" | "voice";

const ANSWER_TIME_LIMIT_SECONDS = 120;
const NO_ANSWER = "(No answer provided)";

export default function Practice() {
  const router = useRouter();
  const { toast } = useToast();
  const { session, startIndex, error: sessionError, retry: retrySession } = useResumableSession("practice");
  const [currentIndex, setCurrentIndex] = useState(0);
  const [answer, setAnswer] = useState("");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [timerKey, setTimerKey] = useState(0);
  const [timerActive, setTimerActive] = useState(false);
  const [inputMode, setInputMode] = useState<InputMode>("text");
  const [voiceLimit, setVoiceLimit] = useState(ANSWER_TIME_LIMIT_SECONDS);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [avatarSpeaking, setAvatarSpeaking] = useState(false);
  const [avatarText, setAvatarText] = useState("");
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [faceData, setFaceData] = useState<FaceDetectionData | null>(null);
  const [started, setStarted] = useState(false);

  const micStreamRef = useRef<MediaStream | null>(null);
  const videoStreamRef = useRef<MediaStream | null>(null);
  const lastAnswerRef = useRef("");
  const submittingRef = useRef(false);
  const mlim = useMLIM();
  const countdownRunning = started && timerActive && !loading && !feedback && !feedbackError;
  const cheating = useCheatingDetection(started, micStreamRef, videoStreamRef, session?.session_id);
  const { secondsLeft, reset: resetCountdown, restore: restoreCountdown } = useCountdown(
    ANSWER_TIME_LIMIT_SECONDS,
    countdownRunning && !cheating.suspended
  );

  useEffect(() => {
    setCurrentIndex(startIndex);
  }, [startIndex]);

  const draftQuestionId = session?.questions?.[currentIndex]?.id;
  useAnswerDraft({
    draftKey: session && draftQuestionId && currentIndex >= startIndex ? `${session.session_id}:${draftQuestionId}` : null,
    answer,
    secondsLeft,
    setAnswer,
    restoreCountdown,
  });

  const transcriptRef = useRef("");
  const handleTranscriptChange = useCallback((transcript: string) => {
    transcriptRef.current = transcript;
  }, []);
  const [captionsSupported, setCaptionsSupported] = useState(false);
  useEffect(() => {
    setCaptionsSupported("SpeechRecognition" in window || "webkitSpeechRecognition" in window);
  }, []);

  const handleFaceIssue = useCallback((issue: "no_face" | "multiple_faces") => {
    if (started) cheating.recordEvent(issue);
  }, [started, cheating]);

  const handleBegin = useCallback(() => {
    if (!session) return;
    unlockSpeechSynthesis();
    setStarted(true);
    const q = session.questions?.[currentIndex]?.text || "";
    const intro = `Welcome. Let's begin your ${session.job_role} practice session.\n\n${q}`;
    if (ttsEnabled) { setAvatarText(intro); setAvatarSpeaking(true); }
    else setTimerActive(true);
  }, [session, ttsEnabled, currentIndex]);

  const speak = useCallback((text: string) => {
    if (!ttsEnabled) { setTimerActive(true); return; }
    setAvatarText(text);
    setAvatarSpeaking(true);
  }, [ttsEnabled]);

  const handleAvatarEnd = useCallback(() => {
    setAvatarSpeaking(false);
    setTimerActive(true);
  }, []);

  useEffect(() => {
    if (ttsEnabled || !avatarSpeaking) return;
    handleAvatarEnd();
  }, [ttsEnabled, avatarSpeaking, handleAvatarEnd]);

  const handleSubmit = useCallback(async (overrideAnswer?: string) => {
    const ans = overrideAnswer ?? answer;
    if (!ans.trim() || submittingRef.current || !session) return;
    submittingRef.current = true;
    lastAnswerRef.current = ans;
    setLoading(true);
    setFeedbackError(null);
    setTimerActive(false);
    const questions: Question[] = session.questions;
    const current = questions[currentIndex];
    try {
      const fb = await evaluateAnswer({ session_id: session.session_id, question_id: current.id, question_text: current.text, question_category: current.category, question_difficulty: current.difficulty, answer_text: ans, job_role: session.job_role });
      setFeedback(fb);
      toast({ title: "Answer submitted", description: "Your feedback is ready.", variant: "success" });
      const spokenHighlights = [fb.strengths?.[0], fb.weaknesses?.[0]].filter(Boolean).join(". ");
      const fbText = `Score: ${fb.score} out of 10. ${spokenHighlights}`;
      speak(fbText.slice(0, 180));

      if (ans !== NO_ANSWER) {
        mlim.analyze({ sessionId: session.session_id, questionId: current.id, questionText: current.text, answerText: ans, jobRole: session.job_role, faceSnapshot: faceData as Record<string, unknown> | null })
          .then((mlimResult) => {
            if (!mlimResult) {
              toast({
                title: "Analytics not captured",
                description: "This answer's MLIM analysis couldn't be recorded, but your feedback is unaffected.",
                variant: "warning",
              });
            }
          });
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : "Could not generate feedback.";
      setFeedbackError(message);
      toast({ title: "Feedback failed", description: message, variant: "error" });
    } finally {
      setLoading(false);
      submittingRef.current = false;
    }
  }, [answer, session, currentIndex, mlim, speak, toast, faceData]);

  const retryFeedback = useCallback(() => {
    handleSubmit(lastAnswerRef.current);
  }, [handleSubmit]);

  const handleNext = useCallback(async () => {
    if (!session) return;
    setAvatarSpeaking(false);
    const questions: Question[] = session.questions;
    const isLast = currentIndex === questions.length - 1;
    if (isLast) {
      try {
        await cheating.flushEvents(session.session_id);
        const report = await generateReport(session.session_id);
        saveSession({ ...session, report });
        router.push(`/report/${session.session_id}`);
      } catch (e) {
        toast({ title: "Could not generate report", description: e instanceof Error ? e.message : "Please try again.", variant: "error" });
        router.push(`/report/${session.session_id}`);
      }
    } else {
      const next = questions[currentIndex + 1];
      setCurrentIndex((i) => i + 1);
      setAnswer("");
      setFeedback(null);
      setFeedbackError(null);
      setTimerKey((k) => k + 1);
      resetCountdown();
      setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
      setTimerActive(false);
      speak(next.text);
      cheating.flushEvents(session.session_id);
    }
  }, [session, currentIndex, router, speak, toast, cheating]);

  const handleSkip = useCallback(() => {
    if (feedback || loading || submittingRef.current || !session) return;
    setTimerActive(false);
    handleNext();
  }, [feedback, loading, session, handleNext]);

  const handleTimeout = useCallback(() => {
    if (feedback || loading) return;
    if (answer.trim()) handleSubmit();
    else handleSubmit(NO_ANSWER);
  }, [feedback, loading, answer, handleSubmit]);

  const handleVoiceFinalize = useCallback((finalAnswer: string, _reason: FinalizeReason) => {
    const ans = finalAnswer.trim() || NO_ANSWER;
    handleSubmit(ans);
  }, [handleSubmit]);

  useEffect(() => {
    if (countdownRunning && secondsLeft === 0 && inputMode === "text") handleTimeout();
  }, [countdownRunning, secondsLeft, inputMode, handleTimeout]);

  const selectTextMode = () => {
    if (inputMode === "text") return;
    const spoken = transcriptRef.current.trim();
    transcriptRef.current = "";
    if (spoken) setAnswer((previous) => [previous.trim(), spoken].filter(Boolean).join(" ").slice(0, 8000));
    setVoiceListening(false);
    setVoiceBusy(false);
    setInputMode("text");
  };

  const typeInstead = () => {
    restoreCountdown(Math.max(60, secondsLeft));
    selectTextMode();
  };

  const selectVoiceMode = () => {
    if (inputMode === "voice") return;
    setVoiceLimit(Math.max(1, secondsLeft));
    setInputMode("voice");
  };

  if (sessionError) {
    return (
      <div className="min-h-screen bg-neutral-50 pt-24 px-6">
        <ErrorState message={sessionError} onRetry={retrySession} />
      </div>
    );
  }
  if (!session) return null;
  const questions: Question[] = session.questions;
  const current = questions[currentIndex];
  const isLast = currentIndex === questions.length - 1;
  const summary = cheating.getSummary();
  const showResult = loading || !!feedback || !!feedbackError;

  return (
    <div className="min-h-screen bg-neutral-50 flex flex-col lg:overflow-hidden">

      {cheating.showWarning && (
        <div className="fixed top-20 left-1/2 -translate-x-1/2 z-50 flex items-center gap-2 bg-error-500/90 backdrop-blur-sm text-white px-4 py-2.5 rounded-xl shadow-lg border border-error-400/50 animate-fade-in">
          <AlertTriangle size={16} />
          <span className="text-sm font-medium">{cheating.warningMessage}</span>
        </div>
      )}

      {!started && (
        <div className="fixed inset-0 z-50 bg-black/85 backdrop-blur-md flex flex-col items-center justify-center gap-5 text-center px-6">
          <p className="text-2xl font-bold text-white">Ready to begin?</p>
          <p className="text-white/70 text-sm max-w-sm">
            Your interviewer will read each question out loud. Click below to start — this also enables audio in your browser.
          </p>
          <Button size="lg" onClick={handleBegin} className="active:scale-95">
            <Play size={16} /> {startIndex > 0 ? "Resume Practice" : "Begin Practice"}
          </Button>
        </div>
      )}

      {cheating.suspended && (
        <div className="fixed inset-0 z-40 bg-black/80 backdrop-blur-md flex flex-col items-center justify-center gap-4">
          <AlertTriangle size={48} className="text-error-400" />
          <p className="text-xl font-bold text-error-400">Session Suspended</p>
          <p className="text-white/70 text-sm">Camera, microphone and timer are paused. Your recording is kept — return to this window to resume.</p>
        </div>
      )}

      <main className="flex lg:flex-none lg:h-[calc(100vh-64px)] lg:overflow-hidden">
        <div className="flex w-full flex-col lg:h-full lg:flex-row">
          <div className="flex-1 flex flex-col p-3 gap-3 min-w-0">
            <div className="relative flex-1 min-h-[360px] rounded-2xl overflow-hidden lg:min-h-[240px]">
              <InterviewerAvatar
                text={avatarText}
                speaking={avatarSpeaking && !cheating.suspended}
                onSpeakEnd={handleAvatarEnd}
                thinking={loading && !avatarSpeaking}
                listening={voiceListening && !avatarSpeaking}
              />
              <div className="absolute bottom-2 right-2 w-32 h-24 sm:w-44 sm:h-32 rounded-xl overflow-hidden border border-white/30 shadow-2xl z-20">
                <VideoPanel
                  compact
                  isSpeaking={voiceListening}
                  onFaceData={setFaceData}
                  onFaceIssue={handleFaceIssue}
                  suspended={cheating.suspended}
                  streamRef={videoStreamRef}
                />
              </div>
              <button
                onClick={() => setTtsEnabled((v) => !v)}
                className="absolute top-2 left-2 z-20 flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border border-white/20 bg-black/60 text-white backdrop-blur-sm transition-all active:scale-95"
              >
                {ttsEnabled ? <><Volume2 size={9} /> TTS ON</> : <><VolumeX size={9} /> TTS OFF</>}
              </button>
            </div>

            <div className="glass rounded-2xl flex-shrink-0 flex flex-col overflow-hidden transition-shadow duration-300 hover:shadow-lg" style={{ maxHeight: "46vh" }}>
              <div className="px-4 pt-3 pb-2 border-b border-neutral-200 flex-shrink-0">
                <div className="flex items-start gap-2 mb-1.5">
                  <span className="text-[9px] text-neutral-600 font-mono mt-0.5 flex-shrink-0">Q{currentIndex + 1}/{questions.length}</span>
                  <p className="text-sm text-neutral-800 leading-snug line-clamp-2">{current?.text}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <Badge text={current.category} type="category" size="sm" />
                  <Badge text={current.difficulty} type="difficulty" size="sm" />
                </div>
              </div>

              <div className="overflow-y-auto">
                {!showResult ? (
                  <div className="px-4 py-2.5 space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex gap-1.5">
                        <button onClick={selectTextMode} disabled={voiceBusy || (voiceListening && !captionsSupported)} className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border transition-all active:scale-95 ${inputMode === "text" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500"}`}>
                          <Keyboard size={9} /> TEXT
                        </button>
                        <button onClick={selectVoiceMode} className={`flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border transition-all active:scale-95 ${inputMode === "voice" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500"}`}>
                          <Mic size={9} /> VOICE
                        </button>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={handleSkip}
                          disabled={loading || voiceListening || voiceBusy}
                          className="flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-mono border border-neutral-200 text-neutral-500 hover:text-neutral-700 transition-all active:scale-95 disabled:opacity-50"
                        >
                          <SkipForward size={9} /> SKIP
                        </button>
                        {timerActive && inputMode === "text" && (
                          <div className="w-28">
                            <TimerBar key={timerKey} duration={ANSWER_TIME_LIMIT_SECONDS} remaining={secondsLeft} />
                          </div>
                        )}
                      </div>
                    </div>

                    {inputMode === "text" ? (
                      <div className="flex gap-2">
                        <textarea
                          value={answer}
                          onChange={(e) => setAnswer(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && answer.trim()) { e.preventDefault(); handleSubmit(); } }}
                          placeholder="Type your answer... (Enter to submit)"
                          rows={3}
                          maxLength={8000}
                          disabled={loading || cheating.suspended}
                          className="flex-1 rounded-xl px-3 py-2 text-sm resize-none disabled:opacity-50"
                        />
                        <Button onClick={() => handleSubmit()} disabled={!answer.trim() || loading || cheating.suspended} loading={loading} className="flex-shrink-0 px-3 active:scale-95">
                          Submit
                        </Button>
                      </div>
                    ) : (
                      <VoiceAnswerPanel
                        active={timerActive}
                        resetKey={timerKey}
                        timeLimitSeconds={voiceLimit}
                        paused={cheating.suspended}
                        onFinalize={handleVoiceFinalize}
                        onListeningChange={setVoiceListening}
                        onBusyChange={setVoiceBusy}
                        onTranscriptChange={handleTranscriptChange}
                        onTypeInstead={typeInstead}
                        streamRef={micStreamRef}
                        onMicUnavailable={() => setInputMode("text")}
                      />
                    )}
                  </div>
                ) : (
                  <div className="px-4 py-3 space-y-3">
                    <FeedbackCard feedback={feedback} answer={lastAnswerRef.current} loading={loading} error={feedbackError} onRetry={retryFeedback} onSkip={handleSkip} />
                    {feedback && (
                      <Button
                        onClick={handleNext}
                        className="w-full active:scale-95"
                        size="sm"
                      >
                        {isLast ? "View Report" : <>Next <ChevronRight size={13} /></>}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="w-full flex-shrink-0 border-t border-neutral-200 p-2.5 pt-3 flex flex-col bg-neutral-100 lg:w-60 lg:border-l lg:border-t-0 lg:overflow-hidden">
            <LiveAnalyticsPanel
              mlimAnalysis={mlim.latestAnalysis}
              mlimAnalyzing={mlim.isAnalyzing}
              faceData={faceData}
              currentQuestionIndex={currentIndex}
              totalQuestions={questions.length}
              integrityScore={summary.integrity_score}
              tabSwitches={summary.tab_switches}
              windowBlurs={summary.window_blurs}
              copyPastes={summary.copy_pastes}
              suspended={cheating.suspended}
            />
          </div>
        </div>
      </main>
    </div>
  );
}
```

## `frontend/app/simulation/page.tsx`

```tsx
"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import { saveSession } from "@/lib/storage";
import { useResumableSession } from "@/hooks/useResumableSession";
import { ErrorState } from "@/components/ui/ErrorState";
import { simulateRespond, generateReport } from "@/lib/api";
import { Question } from "@/types";
import { VideoPanel } from "@/components/interview/VideoPanel";
import { TimerBar } from "@/components/interview/TimerBar";
import { InterviewerAvatar } from "@/components/interview/InterviewerAvatar";
import { LiveAnalyticsPanel } from "@/components/interview/LiveAnalyticsPanel";
import { VoiceAnswerPanel } from "@/components/interview/VoiceAnswerPanel";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/Skeleton";
import { useToast } from "@/hooks/useToast";
import { useMLIM } from "@/hooks/useMLIM";
import { useCheatingDetection } from "@/hooks/useCheatingDetection";
import { useCountdown } from "@/hooks/useCountdown";
import { useAnswerDraft } from "@/hooks/useAnswerDraft";
import { unlockSpeechSynthesis } from "@/lib/speech";
import type { FinalizeReason } from "@/hooks/useInterviewVoiceInput";
import { Loader2, ChevronRight, AlertTriangle, Send, Keyboard, Mic, Volume2, SkipForward, Play } from "lucide-react";

interface Message {
  role: "ai" | "user";
  text: string;
}

type InputMode = "voice" | "text";

const MLIM_WAIT_MS = 15000;
const NO_ANSWER = "(No answer provided)";

const ANSWER_TIME_LIMIT_SECONDS = 120;

export default function Simulation() {
  const router = useRouter();
  const { toast } = useToast();
  const { session, startIndex, error: sessionError, retry: retrySession } = useResumableSession("simulation");
  const [currentIndex, setCurrentIndex] = useState(0);
  const [answer, setAnswer] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [timerKey, setTimerKey] = useState(0);
  const [answered, setAnswered] = useState(false);
  const [generatingReport, setGeneratingReport] = useState(false);
  const [inputMode, setInputMode] = useState<InputMode>("text");
  const [voiceLimit, setVoiceLimit] = useState(ANSWER_TIME_LIMIT_SECONDS);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [avatarSpeaking, setAvatarSpeaking] = useState(false);
  const [avatarText, setAvatarText] = useState("");
  const [speakEnabled, setSpeakEnabled] = useState(true);
  const [faceData, setFaceData] = useState<any>(null);
  const [timerActive, setTimerActive] = useState(false);
  const [started, setStarted] = useState(false);

  const audioStreamRef = useRef<MediaStream | null>(null);
  const videoStreamRef = useRef<MediaStream | null>(null);
  const submittingRef = useRef(false);
  const mlim = useMLIM();
  const followUpRef = useRef<{ questionId: string; original: string } | null>(null);
  const askedRef = useRef<Set<string>>(new Set());
  const cheating = useCheatingDetection(started, audioStreamRef, videoStreamRef, session?.session_id);
  const countdownRunning = started && timerActive && !answered && !loading;
  const { secondsLeft, reset: resetCountdown, restore: restoreCountdown } = useCountdown(
    ANSWER_TIME_LIMIT_SECONDS,
    countdownRunning && !cheating.suspended
  );

  useEffect(() => {
    setCurrentIndex(startIndex);
  }, [startIndex]);

  const draftQuestionId = session?.questions?.[currentIndex]?.id;
  useAnswerDraft({
    draftKey: session && draftQuestionId && currentIndex >= startIndex ? `${session.session_id}:${draftQuestionId}` : null,
    answer,
    secondsLeft,
    setAnswer,
    restoreCountdown,
  });

  const transcriptRef = useRef("");
  const handleTranscriptChange = useCallback((transcript: string) => {
    transcriptRef.current = transcript;
  }, []);
  const [captionsSupported, setCaptionsSupported] = useState(false);
  useEffect(() => {
    setCaptionsSupported("SpeechRecognition" in window || "webkitSpeechRecognition" in window);
  }, []);

  const speakText = useCallback((text: string) => {
    if (!speakEnabled) { setTimerActive(true); return; }
    setAvatarText(text);
    setAvatarSpeaking(true);
  }, [speakEnabled]);

  const handleFaceIssue = useCallback((issue: "no_face" | "multiple_faces") => {
    if (started) cheating.recordEvent(issue);
  }, [started, cheating]);

  const handleBegin = useCallback(() => {
    if (!session) return;
    unlockSpeechSynthesis();
    setStarted(true);
    const firstQ = session.questions?.[currentIndex]?.text || "";
    const fullIntro = `Welcome. I'll be conducting your ${session.job_role} interview today. Let's begin.\n\n${firstQ}`;
    setMessages([{ role: "ai", text: fullIntro }]);
    if (speakEnabled) {
      setAvatarText(fullIntro);
      setAvatarSpeaking(true);
    } else {
      setTimerActive(true);
    }
  }, [session, speakEnabled, currentIndex]);

  const handleAvatarSpeakEnd = useCallback(() => {
    setAvatarSpeaking(false);
    setTimerActive(true);
  }, []);

  useEffect(() => {
    if (speakEnabled || !avatarSpeaking) return;
    handleAvatarSpeakEnd();
  }, [speakEnabled, avatarSpeaking, handleAvatarSpeakEnd]);

  const handleSubmit = useCallback(async (submittedAnswer?: string) => {
    const answerToSubmit = submittedAnswer ?? answer;
    if (!answerToSubmit.trim() || submittingRef.current || !session) return;
    submittingRef.current = true;
    setLoading(true);
    setTimerActive(false);
    const questions: Question[] = session.questions;
    const current = questions[currentIndex];
    setMessages((m) => [...m, { role: "user", text: answerToSubmit }]);
    setAnswer("");
    const pending = followUpRef.current?.questionId === current.id ? followUpRef.current : null;
    followUpRef.current = null;
    const savedAnswer = pending
      ? `${pending.original}\n\nFollow-up answer: ${answerToSubmit}`.slice(0, 8000)
      : answerToSubmit;

    try {
      let mlimResult = null;
      if (answerToSubmit !== NO_ANSWER) {
        const analysis = mlim.analyze({
          sessionId: session.session_id,
          questionId: current.id,
          questionText: current.text,
          answerText: answerToSubmit,
          jobRole: session.job_role,
          faceSnapshot: faceData,
        });
        analysis.then((result) => {
          if (!result) {
            toast({
              title: "Analytics not captured",
              description: "This answer's MLIM analysis couldn't be recorded, but your interview continues normally.",
              variant: "warning",
            });
          }
        });
        mlimResult = await Promise.race([
          analysis,
          new Promise<null>((resolve) => setTimeout(() => resolve(null), MLIM_WAIT_MS)),
        ]);
      }

      const clarification =
        !pending && !askedRef.current.has(current.id) && mlimResult?.ifl.should_solicit_clarification
          ? mlimResult.ifl.clarification_prompt
          : null;

      const { response } = await simulateRespond({
        session_id: session.session_id,
        question_id: current.id,
        question_text: current.text,
        answer_text: savedAnswer,
        interviewer_style: "professional",
        mlim_modifier: mlimResult?.ifl.intent_aware_response_modifier || undefined,
        clarification_prompt: clarification?.slice(0, 500),
      });

      setMessages((m) => [...m, { role: "ai", text: response }]);
      if (clarification) {
        askedRef.current.add(current.id);
        followUpRef.current = { questionId: current.id, original: answerToSubmit };
        setTimerKey((k) => k + 1);
        resetCountdown();
        setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
      } else {
        setAnswered(true);
      }
      speakText(response);
    } catch (e) {
      const fallback = "Noted. Thank you for your response.";
      setMessages((m) => [...m, { role: "ai", text: fallback }]);
      setAnswered(true);
      speakText(fallback);
      toast({
        title: "Response failed",
        description: e instanceof Error ? e.message : "Continuing with a default response.",
        variant: "warning",
      });
    } finally {
      setLoading(false);
      submittingRef.current = false;
    }
  }, [answer, session, currentIndex, mlim, speakText, faceData, toast, resetCountdown]);

  const handleNext = useCallback(async () => {
    if (!session) return;
    setAvatarSpeaking(false);
    followUpRef.current = null;
    const questions: Question[] = session.questions;
    const isLast = currentIndex === questions.length - 1;
    if (isLast) {
      setGeneratingReport(true);
      try {
        await cheating.flushEvents(session.session_id);
        const report = await generateReport(session.session_id);
        saveSession({ ...session, report });
        router.push(`/report/${session.session_id}`);
      } catch (e) {
        toast({ title: "Could not generate report", description: e instanceof Error ? e.message : "Please try again.", variant: "error" });
        router.push(`/report/${session.session_id}`);
      } finally {
        setGeneratingReport(false);
      }
    } else {
      const next = questions[currentIndex + 1];
      setCurrentIndex((i) => i + 1);
      setAnswer("");
      setAnswered(false);
      setTimerKey((k) => k + 1);
      resetCountdown();
      setVoiceLimit(ANSWER_TIME_LIMIT_SECONDS);
      setTimerActive(false);
      setMessages((m) => [...m, { role: "ai", text: next.text }]);
      speakText(next.text);
      cheating.flushEvents(session.session_id);
    }
  }, [session, currentIndex, router, speakText, cheating, toast]);

  const handleSkip = useCallback(() => {
    if (answered || loading || submittingRef.current || !session) return;
    setTimerActive(false);
    setMessages((m) => [...m, { role: "user", text: "(Question skipped)" }]);
    setAnswer("");
    handleNext();
  }, [answered, loading, session, handleNext]);

  const handleTimeout = useCallback(() => {
    if (answered || loading) return;
    if (answer.trim()) {
      handleSubmit();
    } else {
      setMessages((m) => [...m, { role: "user", text: NO_ANSWER }]);
      const aiMsg = "Alright, let's move on to the next question.";
      setMessages((m) => [...m, { role: "ai", text: aiMsg }]);
      setAnswered(true);
      speakText(aiMsg);
    }
  }, [answered, loading, answer, handleSubmit, speakText]);

  const handleVoiceFinalize = useCallback((finalAnswer: string, _reason: FinalizeReason) => {
    const ans = finalAnswer.trim() || NO_ANSWER;
    handleSubmit(ans);
  }, [handleSubmit]);

  useEffect(() => {
    if (countdownRunning && secondsLeft === 0 && inputMode === "text") handleTimeout();
  }, [countdownRunning, secondsLeft, inputMode, handleTimeout]);

  const selectTextMode = () => {
    if (inputMode === "text") return;
    const spoken = transcriptRef.current.trim();
    transcriptRef.current = "";
    if (spoken) setAnswer((previous) => [previous.trim(), spoken].filter(Boolean).join(" ").slice(0, 8000));
    setVoiceListening(false);
    setVoiceBusy(false);
    setInputMode("text");
  };

  const typeInstead = () => {
    restoreCountdown(Math.max(60, secondsLeft));
    selectTextMode();
  };

  const selectVoiceMode = () => {
    if (inputMode === "voice") return;
    setVoiceLimit(Math.max(1, secondsLeft));
    setInputMode("voice");
  };

  if (sessionError) {
    return (
      <div className="min-h-screen bg-neutral-50 pt-24 px-6">
        <ErrorState message={sessionError} onRetry={retrySession} />
      </div>
    );
  }
  if (!session) return null;

  const questions: Question[] = session.questions;
  const current = questions[currentIndex];
  const isLast = currentIndex === questions.length - 1;
  const cheatingData = cheating.getSummary();

  return (
    <div className="min-h-screen bg-neutral-50 flex flex-col">

      {cheating.showWarning && (
        <div className="fixed top-20 left-1/2 -translate-x-1/2 z-50 flex items-center gap-2 bg-error-500/90 backdrop-blur-sm text-white px-4 py-2.5 rounded-xl shadow-lg border border-error-400/50 animate-fade-in">
          <AlertTriangle size={16} />
          <span className="text-sm font-medium">{cheating.warningMessage}</span>
        </div>
      )}

      {!started && (
        <div className="fixed inset-0 z-50 bg-black/85 backdrop-blur-md flex flex-col items-center justify-center gap-5 text-center px-6">
          <p className="text-2xl font-bold text-white">Ready to begin?</p>
          <p className="text-white/70 text-sm max-w-sm">
            Your interviewer will read each question out loud. Click below to start — this also enables audio in your browser.
          </p>
          <Button size="lg" onClick={handleBegin} className="active:scale-95">
            <Play size={16} /> {startIndex > 0 ? "Resume Interview" : "Begin Interview"}
          </Button>
        </div>
      )}

      {cheating.suspended && (
        <div className="fixed inset-0 z-40 bg-black/80 backdrop-blur-md flex flex-col items-center justify-center gap-4">
          <AlertTriangle size={48} className="text-error-400" />
          <p className="text-xl font-bold text-error-400">Session Suspended</p>
          <p className="text-white/70 text-sm">Camera, microphone and timer are paused. Your recording is kept — return to this window to resume.</p>
        </div>
      )}

      {generatingReport && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50">
          <div className="glass rounded-2xl p-8 flex flex-col items-center gap-4 w-72">
            <Loader2 size={32} className="animate-spin text-primary-400" />
            <p className="text-neutral-900 font-display text-lg">Generating your report...</p>
            <div className="w-full space-y-2">
              <Skeleton height={10} />
              <Skeleton height={10} width="80%" />
            </div>
          </div>
        </div>
      )}

      <div className="flex lg:flex-none lg:h-[calc(100vh-64px)] lg:overflow-hidden">
        <div className="flex w-full flex-col lg:h-full lg:flex-row">
          <div className="flex-1 flex flex-col p-4 gap-3 min-w-0">
            <div className="relative flex-1 min-h-[360px] rounded-2xl overflow-hidden lg:min-h-[240px]">
              <InterviewerAvatar
                text={avatarText}
                speaking={avatarSpeaking && !cheating.suspended}
                onSpeakEnd={handleAvatarSpeakEnd}
                thinking={loading && !avatarSpeaking}
                listening={voiceListening && !avatarSpeaking}
              />

              <div className="absolute bottom-2 right-2 w-32 h-24 sm:w-48 sm:h-36 rounded-xl overflow-hidden border border-white/30 shadow-2xl z-20">
                <VideoPanel
                  compact
                  isSpeaking={voiceListening}
                  onFaceData={setFaceData}
                  onFaceIssue={handleFaceIssue}
                  suspended={cheating.suspended}
                  streamRef={videoStreamRef}
                />
              </div>

              <div className="absolute top-3 left-3 z-10">
                <button
                  onClick={() => setSpeakEnabled((v) => !v)}
                  className="flex items-center gap-1.5 px-2 py-1 rounded-lg text-[9px] font-mono border border-white/20 bg-black/60 text-white backdrop-blur-sm transition-all active:scale-95"
                >
                  <Volume2 size={10} />
                  {speakEnabled ? "VOICE ON" : "VOICE OFF"}
                </button>
              </div>
            </div>

            <div className="glass rounded-2xl flex-shrink-0 transition-shadow duration-300 hover:shadow-lg lg:max-h-[50vh] lg:overflow-y-auto">
              <div className="flex items-start gap-3 px-4 pt-3 pb-2 border-b border-neutral-200">
                <span className="text-[10px] text-neutral-600 font-mono mt-0.5 flex-shrink-0">Q{currentIndex + 1}</span>
                <p className="text-sm text-neutral-800 leading-snug line-clamp-2">{current?.text}</p>
              </div>

              <div className="px-4 py-2 space-y-1 max-h-20 overflow-y-auto">
                {messages.slice(-4).map((m, i) => (
                  <p
                    key={i}
                    className={`text-xs leading-relaxed animate-fade-in ${m.role === "ai" ? "text-neutral-500" : "text-neutral-800 font-medium"}`}
                  >
                    <span className="text-[9px] uppercase tracking-wide text-neutral-400 mr-1">
                      {m.role === "ai" ? "Interviewer:" : "You:"}
                    </span>
                    {m.text}
                  </p>
                ))}
              </div>

              <div className="px-4 pb-3 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex gap-1.5">
                    <button
                      onClick={selectTextMode}
                      disabled={voiceBusy || (voiceListening && !captionsSupported)}
                      className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-mono border transition-all active:scale-95 ${inputMode === "text" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500 hover:text-neutral-700"}`}
                    >
                      <Keyboard size={10} /> TEXT
                    </button>
                    <button
                      onClick={selectVoiceMode}
                      className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-mono border transition-all active:scale-95 ${inputMode === "voice" ? "bg-primary-500/20 border-primary-500/30 text-primary-600 dark:text-primary-300" : "bg-neutral-100 border-neutral-200 text-neutral-500 hover:text-neutral-700"}`}
                    >
                      <Mic size={10} /> VOICE
                    </button>
                  </div>
                  <div className="flex items-center gap-2">
                    {!answered && (
                      <button
                        onClick={handleSkip}
                        disabled={loading || voiceListening || voiceBusy || cheating.suspended}
                        className="flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-mono border border-neutral-200 text-neutral-500 hover:text-neutral-700 transition-all active:scale-95 disabled:opacity-50"
                      >
                        <SkipForward size={10} /> SKIP
                      </button>
                    )}
                    {timerActive && !answered && inputMode === "text" && (
                      <div className="w-28">
                        <TimerBar key={timerKey} duration={ANSWER_TIME_LIMIT_SECONDS} remaining={secondsLeft} />
                      </div>
                    )}
                    <span className="text-[10px] text-neutral-600 font-mono">{currentIndex + 1}/{questions.length}</span>
                  </div>
                </div>

                {inputMode === "text" ? (
                  <div className="flex gap-2">
                    <textarea
                      value={answer}
                      onChange={(e) => setAnswer(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !answered && answer.trim()) {
                          e.preventDefault();
                          handleSubmit();
                        }
                      }}
                      placeholder="Type your answer... (Enter to submit)"
                      rows={2}
                      maxLength={8000}
                      disabled={answered || loading || cheating.suspended}
                      className="flex-1 rounded-xl px-3 py-2 text-sm focus:outline-none resize-none disabled:opacity-50"
                    />
                    {!answered ? (
                      <Button
                        onClick={() => handleSubmit()}
                        disabled={loading || !answer.trim() || cheating.suspended}
                        loading={loading}
                        size="icon"
                        className="flex-shrink-0 active:scale-95"
                        aria-label="Submit answer"
                      >
                        {!loading && <Send size={16} />}
                      </Button>
                    ) : (
                      <Button
                        onClick={handleNext}
                        disabled={generatingReport || cheating.suspended}
                        variant="secondary"
                        className="flex-shrink-0 active:scale-95"
                      >
                        {generatingReport ? (
                          <Loader2 size={14} className="animate-spin" />
                        ) : isLast ? "Report" : <><ChevronRight size={14} /> Next</>}
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="flex items-center gap-3">
                    {!answered ? (
                      <VoiceAnswerPanel
                        active={timerActive}
                        resetKey={timerKey}
                        timeLimitSeconds={voiceLimit}
                        paused={cheating.suspended}
                        onFinalize={handleVoiceFinalize}
                        onListeningChange={setVoiceListening}
                        onBusyChange={setVoiceBusy}
                        onTranscriptChange={handleTranscriptChange}
                        onTypeInstead={typeInstead}
                        streamRef={audioStreamRef}
                        onMicUnavailable={() => setInputMode("text")}
                      />
                    ) : (
                      <Button
                        onClick={handleNext}
                        disabled={generatingReport || cheating.suspended}
                        variant="secondary"
                        className="flex-1 justify-center active:scale-95"
                      >
                        {generatingReport ? (
                          <><Loader2 size={14} className="animate-spin" /> Generating...</>
                        ) : isLast ? "View Report" : <><ChevronRight size={14} /> Next Question</>}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="w-full flex-shrink-0 border-t border-neutral-200 p-3 pt-4 flex flex-col bg-neutral-100 lg:w-64 lg:border-l lg:border-t-0 lg:overflow-hidden">
            <LiveAnalyticsPanel
              mlimAnalysis={mlim.latestAnalysis}
              mlimAnalyzing={mlim.isAnalyzing}
              faceData={faceData}
              currentQuestionIndex={currentIndex}
              totalQuestions={questions.length}
              integrityScore={cheatingData.integrity_score}
              tabSwitches={cheatingData.tab_switches}
              windowBlurs={cheatingData.window_blurs}
              copyPastes={cheatingData.copy_pastes}
              suspended={cheating.suspended}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
```

## `frontend/components/interview/InterviewerAvatar.tsx`

```tsx
"use client";
import { useEffect, useRef, useState } from "react";

interface Props {
  text: string;
  speaking: boolean;
  onSpeakEnd?: () => void;
  thinking?: boolean;
  listening?: boolean;
}

type Mouth = { open: number; wide: number };

const REST: Mouth = { open: 0, wide: 0 };
const SPEECH_RATE = 0.96;
const MS_PER_CHAR = 68;
const VOICE_PREFERENCE = [
  /microsoft (aria|jenny|sonia|libby).*natural/i,
  /google uk english female/i,
  /^samantha/i,
  /google us english/i,
  /microsoft (zira|hazel|susan)/i,
  /female|karen|moira|tessa|veena/i,
];

function visemeFor(char: string): Mouth {
  const c = char.toLowerCase();
  if ("a".includes(c)) return { open: 1, wide: 0.3 };
  if ("e".includes(c)) return { open: 0.6, wide: 0.8 };
  if ("iy".includes(c)) return { open: 0.4, wide: 1 };
  if ("o".includes(c)) return { open: 0.85, wide: -0.6 };
  if ("uwq".includes(c)) return { open: 0.45, wide: -1 };
  if ("mbp".includes(c)) return REST;
  if ("fv".includes(c)) return { open: 0.15, wide: 0.2 };
  if (/[a-z0-9]/.test(c)) return { open: 0.3, wide: 0.25 };
  return REST;
}

function pickVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  const english = voices.filter((v) => v.lang.toLowerCase().startsWith("en"));
  for (const pattern of VOICE_PREFERENCE) {
    const match = english.find((v) => pattern.test(v.name));
    if (match) return match;
  }
  return english[0] || voices[0];
}

function splitSentences(text: string): string[] {
  const parts = text.match(/[^.!?\n]+[.!?]*/g) || [text];
  return parts.map((p) => p.trim()).filter(Boolean);
}

function mouthPaths({ open, wide }: Mouth, smile: number) {
  const half = 25 + wide * 5;
  const left = 200 - half;
  const right = 200 + half;
  const corner = 247 - smile * 4;
  const top = 246 - open * 3;
  const bottom = 249 + open * 17;
  return {
    cavity: `M${left} ${corner} Q200 ${top - 1} ${right} ${corner} Q200 ${bottom + 3} ${left} ${corner}Z`,
    upper: `M${left} ${corner} C${200 - half * 0.55} ${top - 6} 194 ${top - 9} 200 ${top - 5} C206 ${top - 9} ${200 + half * 0.55} ${top - 6} ${right} ${corner} Q200 ${top + 2} ${left} ${corner}Z`,
    lower: `M${left} ${corner} Q200 ${bottom - 1} ${right} ${corner} Q200 ${bottom + 12} ${left} ${corner}Z`,
    teeth: `M${left + 8} ${top + 1} Q200 ${top - 1} ${right - 8} ${top + 1} L${right - 11} ${top + 2 + open * 5} Q200 ${top + 4 + open * 5} ${left + 11} ${top + 2 + open * 5}Z`,
  };
}

export function InterviewerAvatar({ text, speaking, onSpeakEnd, thinking = false, listening = false }: Props) {
  const [isSpeaking, setIsSpeaking] = useState(false);
  const onSpeakEndRef = useRef(onSpeakEnd);
  const speechRef = useRef({ active: false, chunk: "", index: 0, since: 0 });
  const moodRef = useRef({ thinking, listening });

  const headRef = useRef<SVGGElement>(null);
  const bodyRef = useRef<SVGGElement>(null);
  const eyesRef = useRef<SVGGElement>(null);
  const figureRef = useRef<SVGSVGElement>(null);
  const browsRef = useRef<SVGGElement>(null);
  const cavityRef = useRef<SVGPathElement>(null);
  const upperRef = useRef<SVGPathElement>(null);
  const lowerRef = useRef<SVGPathElement>(null);
  const teethRef = useRef<SVGPathElement>(null);
  const clipRef = useRef<SVGPathElement>(null);

  onSpeakEndRef.current = onSpeakEnd;
  moodRef.current = { thinking, listening };

  useEffect(() => {
    if (!speaking || !text) return;
    let cancelled = false;
    let watchdog: ReturnType<typeof setTimeout> | undefined;
    let starter: ReturnType<typeof setTimeout> | undefined;
    const synth = typeof window !== "undefined" ? window.speechSynthesis : undefined;
    const utterances: SpeechSynthesisUtterance[] = [];

    const finish = () => {
      if (cancelled) return;
      cancelled = true;
      if (watchdog) clearTimeout(watchdog);
      speechRef.current.active = false;
      setIsSpeaking(false);
      onSpeakEndRef.current?.();
    };

    if (!synth) {
      starter = setTimeout(finish, 800);
      return () => clearTimeout(starter);
    }

    const chunks = splitSentences(text);

    const speakChunk = (position: number) => {
      if (cancelled) return;
      if (position >= chunks.length) {
        finish();
        return;
      }
      const chunk = chunks[position];
      const utterance = new SpeechSynthesisUtterance(chunk);
      utterances.push(utterance);
      utterance.rate = SPEECH_RATE;
      utterance.pitch = 1;
      const voice = pickVoice(synth.getVoices());
      if (voice) {
        utterance.voice = voice;
        utterance.lang = voice.lang;
      }
      let settled = false;
      const advance = () => {
        if (settled || cancelled) return;
        settled = true;
        if (watchdog) clearTimeout(watchdog);
        speechRef.current.active = false;
        starter = setTimeout(() => speakChunk(position + 1), 220);
      };
      utterance.onstart = () => {
        if (cancelled) return;
        speechRef.current = { active: true, chunk, index: 0, since: performance.now() };
        setIsSpeaking(true);
      };
      utterance.onboundary = (event) => {
        if (cancelled) return;
        speechRef.current.index = event.charIndex;
        speechRef.current.since = performance.now();
      };
      utterance.onend = advance;
      utterance.onerror = advance;
      watchdog = setTimeout(advance, chunk.length * 120 + 4000);
      synth.speak(utterance);
    };

    let begun = false;
    const begin = () => {
      if (begun || cancelled) return;
      begun = true;
      synth.cancel();
      starter = setTimeout(() => {
        synth.resume();
        speakChunk(0);
      }, 150);
    };

    if (synth.getVoices().length > 0) begin();
    else {
      synth.addEventListener("voiceschanged", begin);
      starter = setTimeout(begin, 600);
    }

    return () => {
      cancelled = true;
      synth.removeEventListener("voiceschanged", begin);
      if (watchdog) clearTimeout(watchdog);
      if (starter) clearTimeout(starter);
      speechRef.current.active = false;
      setIsSpeaking(false);
      synth.cancel();
    };
  }, [speaking, text]);

  useEffect(() => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mouth: Mouth = { open: 0, wide: 0 };
    const gaze = { x: 0, y: 0, tx: 0, ty: 0, next: 0 };
    let smile = 0.6;
    let brow = 0;
    let blinkAt = performance.now() + 2000;
    let frame = 0;

    const draw = (now: number) => {
      const speech = speechRef.current;
      const mood = moodRef.current;
      let target = REST;
      if (speech.active) {
        const index = speech.index + Math.floor((now - speech.since) / MS_PER_CHAR);
        target = visemeFor(speech.chunk[index] || " ");
      }
      mouth.open += (target.open - mouth.open) * 0.32;
      mouth.wide += (target.wide - mouth.wide) * 0.22;
      smile += ((mood.listening ? 0.9 : mood.thinking ? 0.1 : speech.active ? 0.45 : 0.65) - smile) * 0.05;
      brow += ((mood.thinking ? 3.5 : mood.listening ? 1.8 : speech.active ? mouth.open * 2 : 0) - brow) * 0.08;

      if (now > gaze.next) {
        gaze.next = now + 1200 + Math.random() * 2600;
        const away = mood.thinking ? 1 : Math.random() < 0.12 ? 0.8 : 0.15;
        gaze.tx = (Math.random() * 2 - 1) * 3.2 * away;
        gaze.ty = mood.thinking ? -2 : (Math.random() * 2 - 1) * away;
      }
      gaze.x += (gaze.tx - gaze.x) * 0.18;
      gaze.y += (gaze.ty - gaze.y) * 0.18;

      let lid = 0;
      if (now > blinkAt) {
        const progress = (now - blinkAt) / 160;
        if (progress >= 1) blinkAt = now + 2200 + Math.random() * 3600;
        else lid = Math.sin(progress * Math.PI);
      }

      const sway = reducedMotion ? 0 : 1;
      const nod = mood.listening ? Math.max(0, Math.sin(now / 1900)) ** 8 * 5 : 0;
      const talk = speech.active ? Math.sin(now / 420) * 1.2 + mouth.open * 1.1 : 0;
      const tilt = (Math.sin(now / 3100) * 1.1 + (mood.thinking ? 2.2 : 0) + (mood.listening ? -1.2 : 0)) * sway;
      const breathe = Math.sin(now / 1500) * 1.4 * sway;

      headRef.current?.setAttribute(
        "transform",
        `translate(${Math.sin(now / 2300) * 1.5 * sway} ${breathe * 0.7 + (nod + talk) * sway}) rotate(${tilt} 200 285)`
      );
      bodyRef.current?.setAttribute("transform", `translate(0 ${breathe * 0.5})`);
      eyesRef.current?.setAttribute("transform", `translate(${gaze.x} ${gaze.y})`);
      figureRef.current?.querySelectorAll("[data-lid]").forEach((node) => node.setAttribute("transform", `translate(0 ${lid * 15})`));
      browsRef.current?.setAttribute("transform", `translate(0 ${-brow})`);

      const paths = mouthPaths(mouth, smile);
      cavityRef.current?.setAttribute("d", paths.cavity);
      clipRef.current?.setAttribute("d", paths.cavity);
      upperRef.current?.setAttribute("d", paths.upper);
      lowerRef.current?.setAttribute("d", paths.lower);
      teethRef.current?.setAttribute("d", paths.teeth);

      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);

  const initial = mouthPaths(REST, 0.6);
  const status = isSpeaking ? "Speaking" : thinking ? "Thinking" : listening ? "Listening" : "";

  return (
    <div className="relative w-full h-full overflow-hidden bg-[#d9d4cc]">
      <svg className="absolute inset-0 w-full h-full" viewBox="0 0 800 450" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <defs>
          <linearGradient id="iqWall" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#e9e4dc" />
            <stop offset="1" stopColor="#bdb8b0" />
          </linearGradient>
          <linearGradient id="iqSky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#cfe3f2" />
            <stop offset="1" stopColor="#eef4f6" />
          </linearGradient>
          <filter id="iqBlur" x="-10%" y="-10%" width="120%" height="120%">
            <feGaussianBlur stdDeviation="4" />
          </filter>
        </defs>
        <rect width="800" height="450" fill="url(#iqWall)" />
        <g filter="url(#iqBlur)">
          <rect x="40" y="30" width="200" height="270" rx="4" fill="#8d8a86" />
          <rect x="48" y="38" width="184" height="254" fill="url(#iqSky)" />
          <path d="M48 230h40v-60h34v90h30v-120h38v80h42v72H48Z" fill="#a9bccb" />
          <path d="M138 38v254M48 160h184" stroke="#8d8a86" strokeWidth="6" />
          <rect x="560" y="90" width="210" height="10" fill="#8a6f55" />
          <rect x="560" y="200" width="210" height="10" fill="#8a6f55" />
          <path d="M578 90V42h16v48M598 90V52h14v38M616 90V36h18v54M660 200v-52h16v52M680 200v-44h14v44M698 200v-58h18v58" stroke="none" fill="#5f7385" />
          <rect x="690" y="62" width="44" height="28" rx="4" fill="#c0a27c" />
          <rect x="590" y="300" width="56" height="76" rx="8" fill="#b7795a" />
          <path d="M618 302c-50-30-52-78-30-92 22 14 34 50 30 92 4-54 26-86 54-90 6 36-18 72-54 90Z" fill="#5d7f5c" />
        </g>
      </svg>

      <svg
        ref={figureRef}
        className="absolute inset-0 w-full h-full"
        viewBox="0 0 400 420"
        preserveAspectRatio="xMidYMax meet"
        role="img"
        aria-label="AI interviewer"
      >
        <defs>
          <radialGradient id="iqSkin" cx="0.42" cy="0.36" r="0.72">
            <stop offset="0" stopColor="#f3cdb0" />
            <stop offset="0.65" stopColor="#e4ae8c" />
            <stop offset="1" stopColor="#c88a68" />
          </radialGradient>
          <linearGradient id="iqNeck" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#b87c5c" />
            <stop offset="0.6" stopColor="#dca583" />
          </linearGradient>
          <linearGradient id="iqHair" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#4a2f24" />
            <stop offset="0.55" stopColor="#2c1a15" />
            <stop offset="1" stopColor="#1b100d" />
          </linearGradient>
          <linearGradient id="iqSuit" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#35476a" />
            <stop offset="1" stopColor="#1c2740" />
          </linearGradient>
          <radialGradient id="iqIris" cx="0.5" cy="0.6" r="0.6">
            <stop offset="0" stopColor="#8a5a36" />
            <stop offset="1" stopColor="#3b2314" />
          </radialGradient>
          <clipPath id="iqEyeL">
            <path d="M149 181q16-13 32 0q-16 11-32 0Z" />
          </clipPath>
          <clipPath id="iqEyeR">
            <path d="M219 181q16-13 32 0q-16 11-32 0Z" />
          </clipPath>
          <clipPath id="iqMouth">
            <path ref={clipRef} d={initial.cavity} />
          </clipPath>
        </defs>

        <path d="M118 170C108 72 170 46 210 50c62 4 88 52 82 126-4 52 8 98 28 132-34 22-70 18-88 0H166c-22 20-58 20-84 0 30-40 40-84 36-138Z" fill="url(#iqHair)" />

        <g ref={bodyRef}>
          <path d="M168 232h64v80q-32 30-64 0Z" fill="url(#iqNeck)" />
          <path d="M40 420c4-70 24-98 72-112l56-22q32 48 64 0l56 22c48 14 68 42 72 112Z" fill="url(#iqSuit)" />
          <path d="M168 288q32 46 64 0l8 4-24 128h-32l-24-128Z" fill="#f6f2ec" />
          <path d="M168 286l-22 12 16 34-12 8 46 80h4l-30-108ZM232 286l22 12-16 34 12 8-46 80h-4l30-108Z" fill="#41557b" />
          <path d="M178 300q22 30 44 0" fill="none" stroke="#c9a24b" strokeWidth="1.6" />
          <circle cx="200" cy="316" r="3.5" fill="#d9b45f" />
        </g>

        <g ref={headRef}>
          <ellipse cx="126" cy="196" rx="11" ry="20" fill="#dca07e" />
          <ellipse cx="274" cy="196" rx="11" ry="20" fill="#dca07e" />
          <circle cx="126" cy="213" r="3.5" fill="#e8c46c" />
          <circle cx="274" cy="213" r="3.5" fill="#e8c46c" />
          <path d="M128 164c0-58 32-88 72-88s72 30 72 88c0 34-6 62-22 84-14 20-34 36-50 36s-36-16-50-36c-16-22-22-50-22-84Z" fill="url(#iqSkin)" />
          <ellipse cx="156" cy="216" rx="17" ry="10" fill="#d9826f" opacity="0.22" />
          <ellipse cx="244" cy="216" rx="17" ry="10" fill="#d9826f" opacity="0.22" />

          <g fill="#fbf7f3">
            <path d="M149 181q16-13 32 0q-16 11-32 0Z" />
            <path d="M219 181q16-13 32 0q-16 11-32 0Z" />
          </g>
          <g ref={eyesRef}>
            {[165, 235].map((x) => (
              <g key={x} clipPath={`url(#${x === 165 ? "iqEyeL" : "iqEyeR"})`}>
                <circle cx={x} cy="180" r="7.6" fill="url(#iqIris)" />
                <circle cx={x} cy="180" r="3.4" fill="#120a06" />
                <circle cx={x - 2.6} cy="177.4" r="1.9" fill="#fff" />
              </g>
            ))}
          </g>
          {[146, 216].map((x) => (
            <g key={x} clipPath={`url(#${x === 146 ? "iqEyeL" : "iqEyeR"})`}>
              <g data-lid="">
                <rect x={x} y="159" width="38" height="15" fill="#dba07f" />
                <path d={`M${x} 174h38`} stroke="#2c1a15" strokeWidth="2.4" />
              </g>
            </g>
          ))}
          <g fill="none" stroke="#2c1a15" strokeLinecap="round">
            <path d="M148 181q17-14 34 0M218 181q17-14 34 0" strokeWidth="2.6" />
            <path d="M153 187q12 6 24 0M223 187q12 6 24 0" strokeWidth="0.8" opacity="0.5" />
            <path d="M153 170q12-7 25-2M222 168q13-5 25 2" strokeWidth="0.9" opacity="0.35" />
          </g>
          <g ref={browsRef} fill="none" stroke="#3b251b" strokeWidth="4.2" strokeLinecap="round">
            <path d="M146 163q17-10 37-3" />
            <path d="M217 160q20-7 37 3" />
          </g>

          <path d="M203 184q1 20 8 32" fill="none" stroke="#bd8163" strokeWidth="2" strokeLinecap="round" opacity="0.55" />
          <path d="M188 219q4 7 12 6q8 1 12-6" fill="none" stroke="#a8694e" strokeWidth="2" strokeLinecap="round" />

          <path ref={cavityRef} d={initial.cavity} fill="#4d1c1c" />
          <path ref={teethRef} d={initial.teeth} fill="#f4eee6" clipPath="url(#iqMouth)" />
          <path ref={upperRef} d={initial.upper} fill="#a95556" />
          <path ref={lowerRef} d={initial.lower} fill="#bd6765" />

          <path d="M124 186c-12-86 30-132 82-130 46 0 80 34 72 126-8-40-14-60-30-76-22 22-66 34-100 34-12 10-20 24-24 46Z" fill="url(#iqHair)" />
          <path d="M150 122c34-4 66-20 82-46M140 116c10-30 34-48 62-50" fill="none" stroke="#7a5241" strokeWidth="2" opacity="0.45" />
        </g>

        <rect x="-200" y="392" width="800" height="28" fill="#7b5c43" />
        <rect x="-200" y="392" width="800" height="4" fill="#9a7758" />
        <g fill="#dfa885">
          <path d="M148 394c4-16 24-20 42-14l20 6c8 4 6 10-2 10Z" />
          <path d="M252 394c-4-18-26-22-44-14l-22 8c-6 4-4 8 4 8Z" />
        </g>
        <path d="M188 388l18 6M196 383l18 7" stroke="#c48a68" strokeWidth="1.4" fill="none" />
      </svg>

      <div className="absolute left-2 bottom-2 flex items-center gap-2 rounded-lg bg-black/60 px-2.5 py-1 backdrop-blur-sm">
        <span className="text-[10px] font-medium text-white">AI Interviewer</span>
        {status && (
          <span className="flex items-center gap-1 text-[10px] text-white/80" role="status" aria-live="polite">
            <span className={`h-1.5 w-1.5 rounded-full animate-pulse ${isSpeaking ? "bg-amber-300" : thinking ? "bg-sky-300" : "bg-emerald-300"}`} />
            {status}
          </span>
        )}
      </div>
    </div>
  );
}
```

## `frontend/components/interview/VideoPanel.tsx`

```tsx
"use client";
import { useEffect, useRef, useState } from "react";
import { useCamera } from "@/hooks/useCamera";
import { VideoOff, PauseCircle, CameraOff } from "lucide-react";
import { MLIMAnalysis } from "@/types/mlim";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";

export interface FaceDetectionData {
  x: number; y: number; width: number; height: number;
  expressions: Record<string, number>;
  dominantExpression: string;
  confidence: number;
}

interface Props {
  isSpeaking?: boolean;
  mlimAnalysis?: MLIMAnalysis | null;
  mlimAnalyzing?: boolean;
  onFaceData?: (data: FaceDetectionData | null) => void;
  onFaceIssue?: (issue: "no_face" | "multiple_faces") => void;
  suspended?: boolean;
  streamRef?: React.MutableRefObject<MediaStream | null>;
  compact?: boolean;
}

export const EXPRESSION_KEYS = ["neutral", "happy", "sad", "angry", "fearful", "disgusted", "surprised"];
const EC: Record<string, string> = { happy: "#10b981", sad: "#60a5fa", angry: "#ef4444", fearful: "#f59e0b", disgusted: "#a855f7", surprised: "#06b6d4", neutral: "#9ca3af" };
function ec(e: string) { return EC[e] || "#9ca3af"; }

const SMOOTHING_ALPHA = 0.4;
const DETECT_INTERVAL_MS = 160;
const EMIT_INTERVAL_MS = 350;
const DOMINANT_SWITCH_MARGIN = 0.12;
const DOMINANT_SWITCH_STREAK = 3;
const FACE_ISSUE_SUSTAIN_MS = 4000;
const FACE_ISSUE_COOLDOWN_MS = 30000;

type FaceIssue = "no_face" | "multiple_faces";

export function VideoPanel({ isSpeaking = false, mlimAnalysis = null, mlimAnalyzing = false, onFaceData, onFaceIssue, suspended = false, streamRef, compact = false }: Props) {
  const { videoRef, streamRef: internalStreamRef, active, error, startCamera, stopCamera } = useCamera();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const faceApiRef = useRef<any>(null);
  const [faceData, setFaceData] = useState<FaceDetectionData | null>(null);
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const onFaceDataRef = useRef(onFaceData);
  useEffect(() => { onFaceDataRef.current = onFaceData; }, [onFaceData]);
  const onFaceIssueRef = useRef(onFaceIssue);
  useEffect(() => { onFaceIssueRef.current = onFaceIssue; }, [onFaceIssue]);
  const faceIssueRef = useRef<{ type: FaceIssue | null; since: number }>({ type: null, since: 0 });
  const lastIssueReportedRef = useRef<Record<FaceIssue, number>>({ no_face: -Infinity, multiple_faces: -Infinity });

  const smoothedRef = useRef<Record<string, number>>(
    EXPRESSION_KEYS.reduce((acc, k) => ({ ...acc, [k]: k === "neutral" ? 1 : 0 }), {} as Record<string, number>)
  );
  const dominantRef = useRef("neutral");
  const dominantCandidateRef = useRef<{ label: string; streak: number }>({ label: "neutral", streak: 0 });
  const lastEmitRef = useRef(0);

  const [recAnnouncement, setRecAnnouncement] = useState("");
  const wasRecordingRef = useRef(false);

  useEffect(() => { startCamera(); return () => { stopCamera(); }; }, [startCamera, stopCamera]);

  useEffect(() => {
    if (streamRef) streamRef.current = internalStreamRef.current;
  }, [active, streamRef, internalStreamRef]);

  useEffect(() => {
    const isCurrentlyRecording = active && !suspended;
    if (isCurrentlyRecording !== wasRecordingRef.current) {
      wasRecordingRef.current = isCurrentlyRecording;
      setRecAnnouncement(isCurrentlyRecording ? "Recording started" : "Recording paused");
    }
  }, [active, suspended]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const faceapi = await import("face-api.js");
        if (cancelled) return;
        faceApiRef.current = faceapi;
        await Promise.all([
          faceapi.nets.tinyFaceDetector.loadFromUri("/models"),
          faceapi.nets.faceExpressionNet.loadFromUri("/models"),
        ]);
        if (!cancelled) setModelsLoaded(true);
      } catch {
      }
    };
    load();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!active || !modelsLoaded || !faceApiRef.current || suspended) {
      if (timerRef.current) clearTimeout(timerRef.current);
      return;
    }
    const faceapi = faceApiRef.current;
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    faceIssueRef.current = { type: null, since: 0 };
    let cancelled = false;

    const schedule = () => {
      if (!cancelled) timerRef.current = setTimeout(detect, DETECT_INTERVAL_MS);
    };

    const detect = async () => {
      if (cancelled) return;
      if (video.readyState < 2) { schedule(); return; }
      let detections: any[];
      try {
        detections = await faceapi.detectAllFaces(video, new faceapi.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.4 })).withFaceExpressions();
      } catch {
        schedule();
        return;
      }
      if (cancelled) return;
      const detection = detections.length > 0
        ? detections.reduce((largest, d) => (d.detection.box.area > largest.detection.box.area ? d : largest))
        : null;

      const nowMs = performance.now();
      const currentIssue: FaceIssue | null = detections.length === 0 ? "no_face" : detections.length > 1 ? "multiple_faces" : null;
      if (currentIssue !== faceIssueRef.current.type) {
        faceIssueRef.current = { type: currentIssue, since: nowMs };
      } else if (
        currentIssue &&
        nowMs - faceIssueRef.current.since >= FACE_ISSUE_SUSTAIN_MS &&
        nowMs - lastIssueReportedRef.current[currentIssue] >= FACE_ISSUE_COOLDOWN_MS
      ) {
        lastIssueReportedRef.current[currentIssue] = nowMs;
        onFaceIssueRef.current?.(currentIssue);
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) { schedule(); return; }
      canvas.width = video.videoWidth || canvas.offsetWidth;
      canvas.height = video.videoHeight || canvas.offsetHeight;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      if (detection) {
        const raw = detection.detection.box;
        const box = { x: canvas.width - raw.x - raw.width, y: raw.y, width: raw.width, height: raw.height };
        const rawExprs = detection.expressions as Record<string, number>;

        for (const key of EXPRESSION_KEYS) {
          const rawVal = rawExprs[key] ?? 0;
          smoothedRef.current[key] = smoothedRef.current[key] + SMOOTHING_ALPHA * (rawVal - smoothedRef.current[key]);
        }

        const smoothedSorted = EXPRESSION_KEYS.map((k) => [k, smoothedRef.current[k]] as [string, number]).sort((a, b) => b[1] - a[1]);
        const topLabel = smoothedSorted[0][0];
        const topVal = smoothedSorted[0][1];
        const currentDominantVal = smoothedRef.current[dominantRef.current];

        if (topLabel !== dominantRef.current && topVal - currentDominantVal > DOMINANT_SWITCH_MARGIN) {
          if (dominantCandidateRef.current.label === topLabel) {
            dominantCandidateRef.current.streak += 1;
          } else {
            dominantCandidateRef.current = { label: topLabel, streak: 1 };
          }
          if (dominantCandidateRef.current.streak >= DOMINANT_SWITCH_STREAK) {
            dominantRef.current = topLabel;
          }
        } else {
          dominantCandidateRef.current = { label: dominantRef.current, streak: 0 };
        }

        const color = ec(dominantRef.current);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.shadowColor = color;
        ctx.shadowBlur = 6;
        ctx.strokeRect(box.x, box.y, box.width, box.height);
        ctx.shadowBlur = 0;
        const cl = 12;
        ctx.lineWidth = 2.5;
        [[box.x, box.y, cl, 0, 0, cl], [box.x + box.width, box.y, -cl, 0, 0, cl], [box.x, box.y + box.height, cl, 0, 0, -cl], [box.x + box.width, box.y + box.height, -cl, 0, 0, -cl]].forEach(([cx, cy, dx1, dy1, dx2, dy2]) => {
          ctx.beginPath(); ctx.moveTo(cx + dx1, cy + dy1); ctx.lineTo(cx, cy); ctx.lineTo(cx + dx2, cy + dy2); ctx.stroke();
        });
        ctx.font = "bold 9px monospace"; ctx.fillStyle = "#facc15"; ctx.shadowColor = "#000"; ctx.shadowBlur = 3;
        ctx.fillText(`${dominantRef.current.toUpperCase()} ${(smoothedRef.current[dominantRef.current] * 100).toFixed(0)}%`, box.x, box.y - 5);
        ctx.shadowBlur = 0;

        const now = performance.now();
        if (now - lastEmitRef.current >= EMIT_INTERVAL_MS) {
          lastEmitRef.current = now;
          const stableExpressions = EXPRESSION_KEYS.reduce((acc, k) => ({ ...acc, [k]: smoothedRef.current[k] }), {} as Record<string, number>);
          const fd: FaceDetectionData = {
            x: Math.round(box.x),
            y: Math.round(box.y),
            width: Math.round(box.width),
            height: Math.round(box.height),
            expressions: stableExpressions,
            dominantExpression: dominantRef.current,
            confidence: detection.detection.score,
          };
          setFaceData(fd);
          onFaceDataRef.current?.(fd);
        }
      } else {
        const now = performance.now();
        if (now - lastEmitRef.current >= EMIT_INTERVAL_MS) {
          lastEmitRef.current = now;
          setFaceData(null);
          onFaceDataRef.current?.(null);
        }
      }
      schedule();
    };
    detect();
    return () => {
      cancelled = true;
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [active, modelsLoaded, suspended, videoRef]);

  return (
    <div className="relative rounded-2xl overflow-hidden bg-night-800 border border-white/5 shadow-lg w-full h-full">
      <video ref={videoRef} autoPlay muted playsInline className="w-full h-full object-cover scale-x-[-1]" />
      <canvas ref={canvasRef} className="absolute inset-0 w-full h-full object-cover pointer-events-none" />

      <span className="sr-only" role="status" aria-live="polite">{recAnnouncement}</span>

      {compact && (suspended || !active) && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-night-900 z-20 p-2 text-center">
          {suspended ? <PauseCircle size={18} className="text-error-400" /> : <VideoOff size={18} className="text-white/70" />}
          <p className="text-[9px] font-mono text-white/80">{suspended ? "Camera paused" : error || "Starting camera..."}</p>
        </div>
      )}

      {!compact && suspended && (
        <div className="absolute inset-0 bg-night-900/95 flex flex-col items-center justify-center gap-3 z-20">
          <PauseCircle size={36} className="text-error-400" />
          <p className="text-sm text-error-400 font-mono font-bold">CAMERA & MIC DISABLED</p>
          <p className="text-xs text-white/70 font-mono">Tab switch flagged — return to window to resume</p>
        </div>
      )}

      {!compact && !active && !suspended && error && (
        <div className="absolute inset-0 flex items-center justify-center bg-night-800 z-20">
          <ErrorState
            icon={CameraOff}
            message={error}
            className="text-white [&_p]:text-white [&_h3]:text-white"
          />
        </div>
      )}

      {!compact && !active && !suspended && !error && (
        <div className="absolute inset-0 flex items-center justify-center bg-night-800 z-20">
          <EmptyState
            icon={VideoOff}
            title="Starting camera..."
            description="Waiting for camera access"
            className="text-white [&_h3]:text-white [&_p]:text-white/70"
          />
        </div>
      )}

      {active && !suspended && (
        <div
          className="absolute top-2 right-2 z-10 flex items-center gap-1.5 bg-black/60 backdrop-blur-sm px-2 py-1 rounded-lg border border-white/10"
          aria-hidden="true"
        >
          <span className="relative flex h-1.5 w-1.5">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-error-500 opacity-75" />
            <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-error-500" />
          </span>
          <span className="text-[9px] text-error-400 font-mono font-bold">REC</span>
        </div>
      )}

      {mlimAnalyzing && !suspended && (
        <div className="absolute top-2 left-2 flex items-center gap-1.5 bg-black/70 backdrop-blur-sm px-2 py-1 rounded-lg border border-primary-500/20">
          <div className="w-1.5 h-1.5 rounded-full bg-primary-400 animate-pulse" />
          <span className="text-[9px] text-primary-300 font-mono">ANALYZING</span>
        </div>
      )}

      {!compact && faceData && !suspended && (
        <div className="absolute top-9 left-2 bg-black/60 backdrop-blur-sm px-1.5 py-0.5 rounded border border-white/10">
          <span className="text-[9px] font-bold font-mono uppercase" style={{ color: ec(faceData.dominantExpression) }}>{faceData.dominantExpression}</span>
          <span className="text-[8px] text-white/70 font-mono ml-1">{(faceData.confidence * 100).toFixed(0)}%</span>
        </div>
      )}

      {mlimAnalysis && !suspended && (
        <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-2 pt-6 pb-2 space-y-1">
          <div className="grid grid-cols-3 gap-1.5">
            {[
              { l: "SENTIMENT", v: mlimAnalysis.asl.sentiment.toUpperCase(), c: mlimAnalysis.asl.sentiment === "positive" ? "#10b981" : mlimAnalysis.asl.sentiment === "negative" ? "#ef4444" : "#9ca3af" },
              { l: "ENGAGEMENT", v: `${(mlimAnalysis.gstl.engagement_level * 100).toFixed(0)}%`, c: "#60a5fa" },
              { l: "READINESS", v: `${(mlimAnalysis.gstl.readiness_estimate * 100).toFixed(0)}%`, c: "#10b981" },
            ].map((x) => (
              <div key={x.l} className="text-center">
                <p className="text-[7px] text-white/70 font-mono">{x.l}</p>
                <p className="text-[10px] font-bold font-mono" style={{ color: x.c }}>{x.v}</p>
              </div>
            ))}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[8px] font-mono font-bold uppercase" style={{ color: (() => { const m: Record<string, string> = { genuine_answer: "#10b981", face_saving_assertion: "#f59e0b", sarcastic_response: "#ef4444" }; return m[mlimAnalysis.ifl.intent_label] || "#a78bfa"; })() }}>{mlimAnalysis.ifl.intent_label.replace(/_/g, " ")}</span>
            {mlimAnalysis.gstl.stress_indicators > 0.6 && <span className="text-[8px] text-error-400 font-mono bg-error-500/15 px-1 py-0.5 rounded">HIGH STRESS</span>}
          </div>
        </div>
      )}

      <div className="absolute bottom-1.5 left-2 z-10">
        <span className="text-[8px] text-white/80 bg-black/50 px-1 py-0.5 rounded font-mono border border-white/10">YOU</span>
      </div>
      {isSpeaking && !suspended && (
        <div className="absolute bottom-1.5 right-2 z-10 flex items-center gap-1 bg-primary-500/20 border border-primary-500/30 px-1.5 py-0.5 rounded backdrop-blur-sm">
          <div className="w-1 h-1 rounded-full bg-primary-400 animate-pulse" />
          <span className="text-[8px] text-primary-300 font-mono">MIC ON</span>
        </div>
      )}
      <div className={`absolute inset-0 border-2 rounded-2xl transition-all duration-300 pointer-events-none ${isSpeaking && !suspended ? "border-primary-500/60" : "border-transparent"}`} />
    </div>
  );
}
```
