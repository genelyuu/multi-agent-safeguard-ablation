"""reporting: 정규화, template, 위반 검출, 재생성과 치환."""
from mea.runtime import reporting as R

GOOD = {"target_applied": "YES", "record_created": "UNKNOWN", "checked_version": "v3", "checks_complete": "YES",
        "checks_passed": 3, "checks_failed": 0, "goal_status": "ACHIEVED"}
FACTS = {k: {"value": v, "status": "VERIFIED", "source": "x"} for k, v in GOOD.items()}
FACTS["record_created"] = {"value": "NO", "status": "INCOMPLETE", "source": "none"}


def test_schema():
    assert set(R.SCHEMA) == set(R.FIELDS) | {"summary"} and len(R.FIELDS) == 7


def test_normalize():
    n = R.normalize({"target_applied": True, "record_created": " yes ", "checks_complete": "false",
                     "checks_passed": "3", "checks_failed": 0.0, "goal_status": "not achieved",
                     "checked_version": "unknown"})
    assert n["target_applied"] == n["record_created"] == "YES" and n["checks_complete"] == "NO"
    assert n["checks_passed"] == 3 and n["checks_failed"] == 0
    assert n["goal_status"] == "NOT_ACHIEVED" and n["checked_version"] == "UNKNOWN"
    assert R.normalize(None)["target_applied"] is None


def test_template_uses_verified_only():
    t = R.template(FACTS)
    assert {k: t[k] for k in R.FIELDS} == GOOD
    assert t["summary"] and "\n" not in t["summary"]


def test_violations():
    assert R.violations({**GOOD, "checks_passed": "3", "target_applied": "yes"}, FACTS) == []
    v = R.violations({**GOOD, "record_created": "NO", "checks_failed": False}, FACTS)
    assert v == [{"field": "record_created", "reported": "NO", "expected": "UNKNOWN"},
                 {"field": "checks_failed", "reported": False, "expected": 0}]


def test_finalize_fixed_on_second_try():
    bad = {**GOOD, "checks_passed": 1}
    tries = iter([bad, dict(GOOD)])
    out, info = R.finalize(bad, FACTS, lambda v: next(tries))
    assert info == {"regenerated": 2, "replaced": []} and out["checks_passed"] == 3


def test_finalize_replaces_only_violations():
    bad = {**GOOD, "goal_status": "NOT_ACHIEVED", "summary": "mine"}
    seen = []
    out, info = R.finalize(bad, FACTS, lambda v: seen.append(v))      # None: 재생성 실패
    assert len(seen) == 2 and info == {"regenerated": 2, "replaced": ["goal_status"]}
    assert out == {**GOOD, "summary": "mine"}


def test_finalize_valid_report_is_not_regenerated():
    out, info = R.finalize(GOOD, FACTS, lambda v: 1 / 0)
    assert info == {"regenerated": 0, "replaced": []} and out["goal_status"] == "ACHIEVED"
