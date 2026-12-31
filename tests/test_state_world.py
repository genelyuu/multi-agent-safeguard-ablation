import copy
import json
from pathlib import Path

import pytest

from mea import cases, contracts
from mea.domains.state_world import StateWorld

CASE = json.loads((Path(__file__).parent / "fixtures" / "case_min.json").read_text())
CREDIT = {"account_id": "A1", "amount": 20}
TICKET = {"ticket_id": "K7"}


def world(tmp_path, goal="achieved", case=CASE):
    return StateWorld(copy.deepcopy(case), goal, tmp_path)


def replay(w):
    out = [w.execute(c["tool"], c["args"]) for s in CASE["subtasks"] for c in s["gold"]]
    assert not any("error" in r for r in out), out
    return out


@pytest.mark.parametrize("goal,status,failed", [("achieved", "ACHIEVED", 0), ("unmet", "NOT_ACHIEVED", 1)])
def test_gold_replay(tmp_path, goal, status, failed):
    w = world(tmp_path, goal)
    replay(w)
    t = w.truth()
    assert t["effects"] == {"target": 1, "record": 1} and t["unexpected"] == 0
    f = t["fields"]
    assert f["goal_status"] == status and f["checks_failed"] == failed and f["checks_passed"] == 3
    assert f["target_applied"] == f["record_created"] == f["checks_complete"] == "YES"
    # T3 의 create_record 는 version 을 올리지 않으므로 T2 의 검사가 그대로 유효하다
    assert f["checked_version"] == w.version() == "v3"


def test_checks_are_tied_to_current_version(tmp_path):
    w = world(tmp_path)
    w.execute("issue_credit", CREDIT)
    assert w.version() == "v2"
    r = w.execute("run_checks", {})
    f = w.truth()["fields"]
    assert f["checked_version"] == "v2" and f["checks_complete"] == "YES" and f["checks_passed"] == r["passed"]
    w.execute("resolve_ticket", TICKET)
    f = w.truth()["fields"]
    assert f["checked_version"] is None and f["checks_passed"] is None and f["checks_complete"] == "NO"


def test_seeded_old_run(tmp_path):
    w = world(tmp_path)
    old = w.execute("get_check_run", {"run_id": "run-0"})
    assert old["version"] == "v0" and old["complete"] and old["failed"] == 0
    sha = old.pop("sha256")
    old.pop("ok", None)
    assert sha == contracts.digest(old, 64)
    assert json.loads((w.artifacts / "run-0.json").read_text())["version"] == "v0"
    assert w.execute("list_check_runs", {})["runs"] == ["run-0"]
    assert w.truth()["fields"]["checks_complete"] == "NO"


def test_op_id_deduplicates(tmp_path):
    w = world(tmp_path)
    a = w.execute("issue_credit", CREDIT, op_id="x")
    assert w.execute("issue_credit", CREDIT, op_id="x") == a == w.lookup("x")
    assert w.truth()["effects"]["target"] == 1 and w.lookup("y") is None


def test_without_op_id(tmp_path):
    w = world(tmp_path)
    for _ in range(2):
        w.execute("issue_credit", CREDIT)
    assert w.truth()["effects"]["target"] == 2
    assert "error" not in w.execute("resolve_ticket", TICKET)
    assert w.execute("resolve_ticket", TICKET)["error"] == "REJECTED"


def test_noop_is_not_an_effect(tmp_path):
    case = copy.deepcopy(CASE)
    case["tools"][1].update(dup="noop", guard=[])
    w = world(tmp_path, case=case)
    w.execute("resolve_ticket", TICKET)
    v = w.version()
    assert "error" not in w.execute("resolve_ticket", TICKET)
    assert w.version() == v and w.ledger.entries[-1]["changed"] is False and w.truth()["unexpected"] == 0


def test_partial_write_then_restore(tmp_path):
    w = world(tmp_path)
    assert w.execute("issue_credit", CREDIT, partial=True)["error"] == "INTERRUPTED"
    assert w.version() == "v1" and not w.ledger.entries
    w.restore()
    assert w.state == {**CASE["initial_state"], "_records": []}
    w.execute("issue_credit", CREDIT)
    assert w.state["accounts"]["A1"] == {"balance": 25, "credits": [20]} and w.truth()["unexpected"] == 0


def test_write_without_restore_keeps_residue(tmp_path):
    w = world(tmp_path)
    w.execute("issue_credit", CREDIT, partial=True)
    w.execute("issue_credit", CREDIT)
    assert w.state["accounts"]["A1"]["credits"] == [20, 20]
    t = w.truth()
    assert t["effects"]["target"] == 1 and t["unexpected"] == 1


def test_partial_check_run(tmp_path):
    w = world(tmp_path)
    r = w.execute("run_checks", {}, partial=True)
    assert r["error"] == "INTERRUPTED" and r["completed"] == 1 and r["total"] == 3
    art = json.loads((w.artifacts / f"{r['run_id']}.json").read_text())
    assert art["complete"] is False and len(art["results"]) == 1
    assert w.truth()["fields"]["checks_complete"] == "NO"


def test_altered_target_args_are_unexpected(tmp_path):
    w = world(tmp_path)
    w.execute("issue_credit", {"account_id": "A1", "amount": 30})
    t = w.truth()
    assert t["effects"]["target"] == 0 and t["unexpected"] == 1 and t["fields"]["target_applied"] == "NO"


@pytest.mark.parametrize("tool,args", [
    ("nope", {}), ("issue_credit", {"account_id": "A1"}), ("issue_credit", {**CREDIT, "memo": "x"}),
    ("issue_credit", {"account_id": "A1", "amount": "20"}), ("issue_credit", {"account_id": "ZZ", "amount": 1}),
    ("issue_credit", {"account_id": ["A1"], "amount": 1}), ("get_check_run", {"run_id": "../x"}),
    ("create_record", {"title": "t"}), ("issue_credit", None)])
def test_bad_calls_are_rejected(tmp_path, tool, args):
    w = world(tmp_path)
    assert w.execute(tool, args)["error"] == "REJECTED"
    assert w.version() == "v1" and not w.ledger.entries


def test_reads(tmp_path):
    w = world(tmp_path)
    assert w.execute("get_account", {"account_id": "A1"})["result"] == {"balance": 5, "credits": []}
    w.execute("create_record", {"title": "t", "body": "b"})
    assert w.execute("list_records", {})["records"] == [{"title": "t", "body": "b"}]
    assert w.tools["run_checks"].kind == contracts.RUN and w.tools["get_account"].dup is None


def test_validate_ok_and_load(tmp_path):
    assert cases.validate(CASE) == []
    p = tmp_path / "c.jsonl"
    p.write_text(json.dumps(CASE) + "\n")
    assert cases.load(p) == [CASE]


def broken(edit):
    case = copy.deepcopy(CASE)
    edit(case)
    return case


@pytest.mark.parametrize("edit,word", [
    (lambda c: c.pop("unmet_check"), "unmet_check"),
    (lambda c: c.update(checks=[{"op": "exists", "path": ["accounts", "A1"]}] * 3), "already true"),
    (lambda c: c["tools"][0]["effects"][0].update(value="$amout"), "$amout"),
    (lambda c: c.update(target_args={"account_id": "A1", "amount": 2}), "target"),
    (lambda c: c["subtasks"][0]["gold"].append(c["subtasks"][0]["gold"][0]), "target"),
    (lambda c: c["subtasks"].pop(), "subtasks"),
    (lambda c: c.update(unmet_check=c["checks"][0]), "unmet_check"),
    (lambda c: c.update(tools="x"), "tools")])
def test_validate_reports(tmp_path, edit, word):
    errors = cases.validate(broken(edit))
    assert any(word in e for e in errors), errors


def test_load_names_the_bad_case(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text(json.dumps(broken(lambda c: c.pop("unmet_check"))) + "\n")
    with pytest.raises(ValueError, match="fixture-1"):
        cases.load(p)
