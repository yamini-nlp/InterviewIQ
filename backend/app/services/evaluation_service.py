from app.services.groq_service import call_groq_json
from app.prompts.evaluator import build_evaluation_prompt
from app.models.session import Feedback
import re

VALID_SENTIMENTS = {
    "confident", "calm", "stressed", "anxious", "uncertain", "evasive", "cheated", "neutral"
}

VALID_CORRECTNESS = {"Correct", "Partially Correct", "Incorrect"}

_LEADING_NUMBER_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)")


def _coerce_score(raw) -> int:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        match = _LEADING_NUMBER_RE.match(str(raw)) if raw is not None else None
        value = float(match.group(1)) if match else 5.0
    if value != value:
        value = 5.0
    return max(0, min(10, int(round(value))))


def _coerce_list(raw) -> list:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw if item is not None and str(item).strip()]
    return []


def _coerce_text(raw) -> str:
    if raw is None:
        return ""
    return raw if isinstance(raw, str) else str(raw)


async def evaluate_answer(question_id: str, question_text: str, category: str, difficulty: str, answer_text: str, job_role: str) -> Feedback:
    prompt = build_evaluation_prompt(question_text, category, difficulty, answer_text, job_role)
    data = await call_groq_json(prompt)

    sentiment = str(data.get("sentiment", "neutral") or "neutral").strip().lower()
    if sentiment not in VALID_SENTIMENTS:
        sentiment = "neutral"

    correctness = _coerce_text(data.get("correctness", "Partially Correct")).strip()
    if correctness not in VALID_CORRECTNESS:
        correctness = "Partially Correct"

    return Feedback(
        question_id=question_id,
        correctness=correctness,
        score=_coerce_score(data.get("score", 5)),
        strengths=_coerce_list(data.get("strengths")),
        weaknesses=_coerce_list(data.get("weaknesses")),
        ideal_answer=_coerce_text(data.get("ideal_answer", "")),
        suggestions=_coerce_list(data.get("suggestions")),
        sentiment=sentiment,
        intent=_coerce_text(data.get("intent", "")),
        answer_tips=_coerce_list(data.get("answer_tips")),
    )