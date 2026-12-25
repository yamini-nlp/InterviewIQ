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
