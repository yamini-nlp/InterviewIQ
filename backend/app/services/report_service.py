from app.services.text_utils import strip_markdown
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
            "answer": strip_markdown(a.text if a else "(No answer provided)"),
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
        if intent_counts.get("pasted_answer"):
            report.overall_intent = f"Pasted content was detected in {intent_counts['pasted_answer']} answer(s), so those are not counted as genuine answers."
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
    pasted_count = intent_counts.get("pasted_answer", 0)
    if pasted_count:
        report.overall_intent = f"Pasted content was detected in {pasted_count} answer(s), so those are not counted as genuine answers."
    return report
