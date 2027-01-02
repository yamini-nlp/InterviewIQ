from app.routers.reports import CHEATING_EVENT_TYPES, INTEGRITY_WEIGHTS, compute_integrity_score


def events(*types):
    return [{"event_type": t} for t in types]


def test_every_event_type_has_a_weight():
    assert set(INTEGRITY_WEIGHTS) == CHEATING_EVENT_TYPES


def test_weights_are_applied():
    assert compute_integrity_score(events("right_click", "mic_muted")) == 100
    assert compute_integrity_score(events("copy_paste", "tab_switch", "inactivity")) == 81


def test_score_does_not_go_below_zero():
    assert compute_integrity_score(events(*["copy_paste"] * 20)) == 0
