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
