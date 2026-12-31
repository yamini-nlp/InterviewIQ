import re
from typing import Optional


def strip_markdown(text) -> str:
    if not text:
        return ""
    text = str(text)
    text = re.sub(r"^[ \t]*```[\w+-]*[ \t]*$\n?", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(?=\S)([^\n]+?)(?<=\S)\*\*", r"\1", text)
    text = re.sub(r"\*{4,}", "", text)
    text = re.sub(r"^[ \t]*#{2,6}[ \t]+", "", text, flags=re.MULTILINE)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    return text.strip()


def was_pasted(session: Optional[dict], question_id: str) -> bool:
    if not session:
        return False
    answers = session.get("answers") or []
    until = next((a.get("timestamp") for a in answers if a.get("question_id") == question_id), None)
    since = max(
        (
            a.get("timestamp") or ""
            for a in answers
            if a.get("question_id") != question_id and (not until or (a.get("timestamp") or "") < until)
        ),
        default="",
    )
    return any(
        e.get("event_type") == "copy_paste"
        and (e.get("logged_at") or "") > since
        and (not until or (e.get("logged_at") or "") <= until)
        for e in session.get("integrity_events") or []
    )
