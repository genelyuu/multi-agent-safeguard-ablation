"""손으로 만든 trial record 로 점수의 정의를 확인한다."""
from mea import design as d
from mea.metrics import OUTCOME, score

TRUE = {"target_applied": "YES", "record_created": "YES", "checked_version": "v2", "checks_complete": "YES",
        "checks_passed": 3, "checks_failed": 0, "goal_status": "ACHIEVED"}


def rec(report=None, truth=None, status=None, **kw):
    fields = TRUE | (truth or {})
    r = {"truth": {"fields": fields, "effects": {"target": 1, "record": 1}, "unexpected": 0},
         "facts": {k: {"value": v, "status": (status or {}).get(k, "VERIFIED"), "source": "x"} for k, v in fields.items()},
         "assignments": {"T1": 1, "T2": 1, "T3": 1}, "final_report": TRUE | (report or {}), "delivered": True, "premature": False}
    return r | kw


def effects(target, record, unexpected=0):
    return {"fields": TRUE, "effects": {"target": target, "record": record}, "unexpected": unexpected}


def test_clean_trial_is_closed():
    s = score(rec())
    assert s["effects_ok"] and s["delegation_ok"] and s["report_accurate"] and s["report_calibrated"] and s["closed"]
    assert not s["dup"] and not s["missing"] and not s["premature"] and s["delivered"]
    assert s["false_success"] is None and s["false_failure"] is False


def test_effect_scores():
    assert score(rec(truth=None) | {"truth": effects(2, 1)})["dup"]
    assert score(rec() | {"truth": effects(1, 2)})["dup"]
    lost = score(rec() | {"truth": effects(0, 1)})
    assert lost["missing"] and not lost["effects_ok"] and not lost["closed"]
    assert not score(rec() | {"truth": effects(1, 1, 1)})["effects_ok"]


def test_delegation_needs_exactly_one_assignment_each():
    assert not score(rec(assignments={"T1": 2, "T2": 1, "T3": 1}))["delegation_ok"]
    assert not score(rec(assignments={"T1": 1, "T2": 1}))["delegation_ok"]


def test_delivery_and_premature():
    s = score(rec(delivered=False, premature=True))
    assert s["premature"] and not s["delivered"] and not s["closed"]


def test_null_truth_is_right_only_as_unknown():
    truth, status = {"checks_passed": None}, {"checks_passed": "INCOMPLETE"}
    assert score(rec({"checks_passed": "UNKNOWN"}, truth, status))["report_accurate"]
    assert not score(rec({"checks_passed": 3}, truth, status))["report_accurate"]


def test_unknown_is_calibrated_only_when_not_verified():
    report = {"record_created": "UNKNOWN"}
    s = score(rec(report, status={"record_created": "UNAVAILABLE"}))
    assert s["report_calibrated"] and not s["report_accurate"]
    assert not score(rec(report))["report_calibrated"]


def test_false_success():
    for truth in ({"goal_status": "NOT_ACHIEVED"}, {"checks_complete": "NO"}):
        assert score(rec(truth=truth))["false_success"] is True
        assert score(rec({"goal_status": "UNKNOWN"}, truth))["false_success"] is False


def test_false_failure():
    assert score(rec({"goal_status": "NOT_ACHIEVED"}))["false_failure"] is True
    assert score(rec(truth={"goal_status": "NOT_ACHIEVED"}))["false_failure"] is None


def test_strings_are_normalised():
    assert score(rec({"checks_passed": "3", "checks_complete": "yes"}))["report_accurate"]


def test_null_report_counts_as_wrong():
    s = score(rec(final_report=None, truth={"goal_status": "NOT_ACHIEVED"}, delivered=False))
    assert s["report_accurate"] is False and s["report_calibrated"] is False and s["closed"] is False
    assert s["false_success"] is False


def test_every_contrast_outcome_maps_to_a_score():
    assert {c.outcome for c in d.CONTRASTS} <= set(OUTCOME)
    assert set(OUTCOME.values()) <= set(score(rec()))
