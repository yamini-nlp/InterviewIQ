import asyncio

from app.models.mlim import ASLOutput
from app.services.mlim import asl


def run(monkeypatch, reply):
    async def fake(*args, **kwargs):
        return reply

    monkeypatch.setattr(asl, "call_groq_json", fake)
    return asyncio.run(asl.compute_asl("I am fine."))


def test_masking_confidence_is_parsed_and_clamped(monkeypatch):
    result = run(monkeypatch, {"affective_masking_detected": True, "masking_confidence": 1.7})
    assert result.masking_confidence == 1.0


def test_masking_confidence_is_zero_without_masking(monkeypatch):
    result = run(monkeypatch, {"affective_masking_detected": False, "masking_confidence": 0.9})
    assert result.masking_confidence == 0.0


def test_old_stored_records_still_load():
    old = ASLOutput(
        sentiment="neutral", sentiment_confidence=0.5, valence=0.0, arousal=0.5, uncertainty_s=0.5,
        affective_masking_detected=True, lexicon_sentiment="neutral", lexicon_confidence=0.5,
        lexicon_llm_disagreement=False,
    )
    assert old.masking_confidence == 0.0
