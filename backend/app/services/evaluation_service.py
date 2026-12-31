from app.services.groq_service import call_groq_json
from app.prompts.evaluator import build_evaluation_prompt
from app.models.session import Feedback
import re
from app.services.text_utils import strip_markdown
from typing import Optional

VALID_SENTIMENTS = {
    "confident", "calm", "stressed", "anxious", "uncertain", "evasive", "cheated", "neutral"
}

VALID_CORRECTNESS = {"Correct", "Partially Correct", "Incorrect"}

SKIPPED_ANSWERS = {"", "(no answer provided)", "(question skipped)"}

_LEADING_NUMBER_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)")


def _coerce_score(raw) -> Optional[int]:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        match = _LEADING_NUMBER_RE.match(str(raw)) if raw is not None else None
        if not match:
            return None
        value = float(match.group(1))
    if value != value:
        return None
    return max(0, min(10, int(round(value))))


def is_skipped_answer(answer_text: str) -> bool:
    return answer_text.strip().lower() in SKIPPED_ANSWERS


def skipped_feedback(question_id: str) -> Feedback:
    return Feedback(question_id=question_id, correctness="Skipped", score=0, sentiment="")


def unscored_feedback(question_id: str) -> Feedback:
    return Feedback(question_id=question_id, correctness="Not Scored", score=None, sentiment="")


def _coerce_list(raw) -> list:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [strip_markdown(raw)] if raw.strip() else []
    if isinstance(raw, (list, tuple)):
        return [strip_markdown(item) for item in raw if item is not None and str(item).strip()]
    return []


def _coerce_text(raw) -> str:
    if raw is None:
        return ""
    return raw if isinstance(raw, str) else str(raw)


async def evaluate_answer(question_id: str, question_text: str, category: str, difficulty: str, answer_text: str, job_role: str, pasted: bool = False) -> Feedback:
    prompt = build_evaluation_prompt(question_text, category, difficulty, answer_text, job_role)
    data = await call_groq_json(prompt)

    sentiment = str(data.get("sentiment", "neutral") or "neutral").strip().lower()
    if sentiment not in VALID_SENTIMENTS:
        sentiment = "neutral"

    correctness = _coerce_text(data.get("correctness", "Partially Correct")).strip()
    if correctness not in VALID_CORRECTNESS:
        correctness = "Partially Correct"

    score = _coerce_score(data.get("score"))
    if score is None:
        raise ValueError("Evaluation returned no usable score")

    return Feedback(
        question_id=question_id,
        correctness=correctness,
        score=score,
        strengths=_coerce_list(data.get("strengths")),
        weaknesses=_coerce_list(data.get("weaknesses")),
        ideal_answer=strip_markdown(_coerce_text(data.get("ideal_answer", ""))),
        suggestions=_coerce_list(data.get("suggestions")),
        sentiment="cheated" if pasted else sentiment,
        intent="pasted_answer" if pasted else _coerce_text(data.get("intent", "")),
        answer_tips=_coerce_list(data.get("answer_tips")),
    )
