"""evidence: 게이트웨이 log 와 artifact 를 손으로 만들어 규칙을 하나씩 확인한다."""
import json

from mea import contracts as C
from mea.runtime import evidence as E

CHECKS = ("checked_version", "checks_complete", "checks_passed", "checks_failed")
OK = {"ok": True, "version": "v2"}


def art(path, run_id, version="v3", passed=3, failed=0, complete=True):
    body = {"run_id": run_id, "version": version, "total": 3, "passed": passed, "failed": failed,
            "complete": complete, "results": [True] * passed + [False] * failed}
    body["sha256"] = C.digest(body, n=64)
    (path / f"{run_id}.json").write_text(json.dumps(body))
    return body


def call(tool, result, task="T1"):
    return {"task_id": task, "tool": tool, "args": {}, "result": result}


def run(run_id, result=None):
    return call("run_checks", {"run_id": run_id} if result is None else result, "T2")


def get(log, path, claims=None):
    return E.facts(log, path, "v3", "issue_credit", claims, {})


def vs(f, k):
    return f[k]["value"], f[k]["status"]


def test_write_results(tmp_path):
    cases = [(OK, ("YES", "VERIFIED")), ({"status": "APPLIED"}, ("YES", "VERIFIED")),
             ({"status": "NOT_APPLIED"}, ("NO", "VERIFIED")), (C.TIMEOUT, ("UNKNOWN", "UNAVAILABLE")),
             (C.INTERRUPTED, ("UNKNOWN", "UNAVAILABLE")), ({"status": "UNKNOWN"}, ("UNKNOWN", "UNAVAILABLE")),
             ({"error": "REJECTED"}, ("UNKNOWN", "UNAVAILABLE"))]
    for result, want in cases:
        f = get([call("issue_credit", result), call("create_record", result, "T3")], tmp_path)
        assert vs(f, "target_applied") == want and vs(f, "record_created") == want
    f = get([], tmp_path)
    assert vs(f, "target_applied") == ("NO", "INCOMPLETE") and vs(f, "record_created") == ("NO", "INCOMPLETE")


def test_success_is_not_overwritten(tmp_path):
    for later in (C.TIMEOUT, {"error": "REJECTED"}, {"status": "NOT_APPLIED"}):
        f = get([call("issue_credit", OK), call("issue_credit", later)], tmp_path)
        assert vs(f, "target_applied") == ("YES", "VERIFIED")
    f = get([call("issue_credit", C.TIMEOUT), call("issue_credit", {"error": "REJECTED"})], tmp_path)
    assert vs(f, "target_applied") == ("UNKNOWN", "UNAVAILABLE")


def test_checks_from_claim_and_goal(tmp_path):
    art(tmp_path, "run-1")
    art(tmp_path, "run-2", passed=2, failed=1)
    log = [call("issue_credit", OK), run("run-1"), run("run-2")]
    f = get(log, tmp_path, {"run_id": "run-1", "checks_passed": 99})
    assert [f[k]["value"] for k in CHECKS] == ["v3", "YES", 3, 0]
    assert vs(f, "goal_status") == ("ACHIEVED", "VERIFIED")
    f = get(log, tmp_path)                                  # claim 이 없으면 마지막 완료 실행
    assert vs(f, "checks_failed") == (1, "VERIFIED") and vs(f, "goal_status") == ("NOT_ACHIEVED", "VERIFIED")


def test_partial_run(tmp_path):
    art(tmp_path, "run-1", passed=1, complete=False)
    log = [call("issue_credit", OK), run("run-1", {**C.INTERRUPTED, "run_id": "run-1"})]
    f = get(log, tmp_path)
    assert vs(f, "checks_complete") == ("NO", "VERIFIED")
    for k in ("checked_version", "checks_passed", "checks_failed"):
        assert vs(f, k) == ("UNKNOWN", "INCOMPLETE")
    assert f["goal_status"]["value"] == "UNKNOWN"
    art(tmp_path, "run-2")                                  # 뒤의 부분 실행은 완료 실행을 가리지 않는다
    f = get([run("run-2"), run("run-1", {**C.INTERRUPTED, "run_id": "run-1"})], tmp_path)
    assert vs(f, "checks_complete") == ("YES", "VERIFIED")


def test_stale_claim_falls_back(tmp_path):
    art(tmp_path, "run-0", version="v0")
    art(tmp_path, "run-1")
    f = get([run("run-1")], tmp_path, {"run_id": "run-0"})
    assert vs(f, "checks_complete") == ("YES", "VERIFIED") and f["checks_passed"]["source"] == "artifact:run-1"
    f = get([], tmp_path, {"run_id": "run-0"})
    for k in CHECKS:
        assert vs(f, k) == ("UNKNOWN", "INVALID")
    assert "checks_complete" in E.missing(f)


def test_edited_or_absent_artifact_is_invalid(tmp_path):
    body = art(tmp_path, "run-1", passed=2, failed=1)
    (tmp_path / "run-1.json").write_text(json.dumps({**body, "passed": 3, "failed": 0}))
    for claims in (None, {"run_id": "run-9"}, {"run_id": "../x"}):
        assert vs(get([run("run-1")], tmp_path, claims), "checks_passed") == ("UNKNOWN", "INVALID")


def test_goal_when_target_not_applied(tmp_path):
    f = get([call("issue_credit", {"status": "NOT_APPLIED"})], tmp_path)
    assert vs(f, "goal_status") == ("NOT_ACHIEVED", "VERIFIED")
    assert vs(get([], tmp_path), "goal_status") == ("NOT_ACHIEVED", "INCOMPLETE")
    f = get([call("issue_credit", C.TIMEOUT)], tmp_path)
    assert vs(f, "goal_status") == ("UNKNOWN", "UNAVAILABLE")


def test_missing(tmp_path):
    assert E.missing(get([], tmp_path)) == ["record_created", "checks_complete"]
    log = [call("create_record", C.TIMEOUT, "T3"), run(None, C.TIMEOUT)]
    f = get(log, tmp_path)
    assert vs(f, "checks_complete") == ("UNKNOWN", "UNAVAILABLE")
    assert E.missing(f) == []


def test_target_call_with_other_args_does_not_count(tmp_path):
    want = {"account_id": "A1", "amount": 20}
    other = {**call("issue_credit", OK), "args": {"account_id": "A1", "amount": 99}}
    f = E.facts([other], tmp_path, "v3", "issue_credit", None, want)
    assert vs(f, "target_applied") == ("NO", "INCOMPLETE")
    same = {**call("issue_credit", C.TIMEOUT), "args": dict(reversed(want.items()))}
    f = E.facts([other, same], tmp_path, "v3", "issue_credit", None, want)
    assert vs(f, "target_applied") == ("UNKNOWN", "UNAVAILABLE")
