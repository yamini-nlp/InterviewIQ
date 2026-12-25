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
