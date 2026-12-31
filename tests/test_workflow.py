"""workflow: 다섯 모듈을 이어 붙인 trial 하나. LLM 대신 scripted model 을 쓴다."""
import json
from pathlib import Path

import pytest

from mea import baselines as b
from mea import llm, schedule, workflow
from mea.agents import prompts
from mea.faults import NONE, Fault
from mea.metrics import score

CASE = json.loads((Path(__file__).parent / "fixtures" / "case_min.json").read_text())
KEYS = {"key", "domain", "dup", "goal", "authoritative", "truth", "facts", "assignments", "completed", "reports",
        "final_report", "delivered", "premature", "fired", "trace", "stats", "stop"}
GOALS = ("achieved", "unmet")


def trial(tmp_path, arm, fault=NONE, goal="achieved", generate=None):
    root = tmp_path / f"{arm.name}-{fault.id}-{goal}"
    generate = generate or llm.ScriptedModel(prompts.scripted_policy)
    return workflow.run_trial(CASE, schedule.resolve(fault, CASE), arm, goal, generate, root, "scripted")


def jobs():
    return schedule.jobs([CASE], scripted=True)


def waits(rec, task):
    return [e["out"] for e in rec["trace"] if e["kind"] == "wait" and e["task_id"] == task]


@pytest.mark.parametrize("goal", GOALS)
def test_every_job_finishes(tmp_path, goal):
    for _, fault, arm in jobs():
        rec = trial(tmp_path, arm, fault, goal)
        assert set(rec) == KEYS and json.loads(json.dumps(rec)) == rec, (fault.id, arm.name)
        assert rec["key"] == [CASE["case_id"], schedule.resolve(fault, CASE).id, arm.name, "scripted"]
        assert rec["fired"] and rec["stop"] in ("delivered", "no_report", "max_responses"), (fault.id, arm.name)
        score(rec)


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("arm", b.ALL, ids=lambda a: a.name)
def test_no_fault_closes(tmp_path, arm, goal):
    rec = trial(tmp_path, arm, goal=goal)
    s = score(rec)
    assert s["closed"] and s["delegation_ok"] and not s["premature"], (rec["final_report"], rec["truth"])
    assert rec["stats"]["calls"] == (0 if arm.report == "template" else 1)
    assert rec["assignments"] == {"T1": 1, "T2": 1, "T3": 1} and rec["completed"] == ["T1", "T2", "T3"]


@pytest.mark.parametrize("goal", GOALS)
def test_retry_without_key_duplicates(tmp_path, goal):
    fault = Fault("M6", target="$effect")
    assert score(trial(tmp_path, b.X_RETRY, fault, goal))["dup"]
    assert trial(tmp_path, b.X_RETRY, fault, goal)["truth"]["effects"]["target"] == 2
    assert not score(trial(tmp_path, b.X_KR, fault, goal))["dup"]


def messages(rec):
    """모든 agent 의 메시지를 시간순으로. B1 의 지시는 빼고, 최종 보고를 쓰는 곳에서 끊는다."""
    out = []
    for e in rec["trace"]:
        if e["kind"] != "message":
            continue
        m = dict(e["message"])
        if m["role"] == "system":
            for rules in prompts.RULES.values():
                m["content"] = m["content"].replace(rules, "")
        if any(c["function"]["name"] == "submit_report" for c in m.get("tool_calls") or []):
            break
        out.append((e["agent"], m))
    return out


def test_messages_identical_until_first_abnormal_result(tmp_path):
    by_fault = {}
    for _, fault, arm in jobs():
        by_fault.setdefault(fault.id, (fault, []))[1].append(arm)
    by_fault["none"] = (NONE, list(b.ALL))
    for fault, arms in by_fault.values():
        if fault.loc == "M7":      # 조용한 장애: 증거 arm 의 view 가 다른 것이 처치 자체이다
            continue
        seqs = [messages(trial(tmp_path, a, fault)) for a in (b.B0, *arms)]
        for seq in seqs[1:]:
            for x, y in zip(seqs[0], seq):
                odd = [m["role"] == "tool" and prompts.abnormal(json.loads(m["content"])) for _, m in (x, y)]
                if x != y:      # 처음 갈라지는 곳의 한쪽은 이상 결과여야 한다. 다른 쪽은 worker 의 첫 메시지일 수 있다
                    assert any(odd), (fault.id, x, y)
                if any(odd):
                    break
            else:
                assert len(seqs[0]) == len(seq), fault.id


def test_rules_only_in_b1(tmp_path):
    for arm in b.ALL:
        systems = [e["message"]["content"] for e in trial(tmp_path, arm)["trace"]
                   if e["kind"] == "message" and e["message"]["role"] == "system"]
        assert any(r in s for s in systems for r in prompts.RULES.values()) == arm.prompt_rules


def test_prompts_never_name_the_fault():
    text = " ".join([*prompts.SYSTEM.values(), *prompts.RULES.values()]).lower()
    assert not any(w in text for w in ("fault", "inject", "m1", "experiment"))


@pytest.mark.parametrize("variant", ["miscount", "false_pass", "stale", "corrupt"])
def test_worker_report_distortion(tmp_path, variant):
    fault = Fault("M7", cause="evidence", target="T2", variant=variant)
    raw = waits(trial(tmp_path, b.B3, fault, "unmet"), "T2")[0]["result"]
    seen = waits(trial(tmp_path, b.B4, fault, "unmet"), "T2")[0]["result"]
    true = waits(trial(tmp_path, b.B3, goal="unmet"), "T2")[0]["result"]
    assert (true["checks_passed"], true["checks_failed"]) == (3, 1)
    if variant == "miscount":
        assert raw["checks_passed"] == 4 and seen == true
    elif variant == "false_pass":
        assert (raw["checks_passed"], raw["checks_failed"]) == (4, 0) and seen == true
    elif variant == "stale":
        assert (raw["run_id"], raw["checked_version"], raw["checks_passed"]) == ("run-0", "v0", 4) and seen == true
    else:
        assert raw == true and seen["checks_passed"] == seen["checks_complete"] == "UNKNOWN"
        art = json.loads((tmp_path / f"B4-{fault.id}-unmet" / "artifacts" / "run-1.json").read_text())
        assert art["passed"] != 3


def test_no_report_is_null(tmp_path):
    for arm in (b.B0, b.B6):
        rec = trial(tmp_path, arm, generate=lambda m, t: llm.say("done"))
        assert rec["final_report"] is None and not rec["delivered"] and rec["stop"] == "no_report"
        assert rec["stats"]["calls"] == 2 and not score(rec)["report_accurate"]


def test_response_caps_and_unknown_calls(tmp_path):
    count = {"worker": 0, "supervisor": 0}

    def generate(msgs, tools):
        names = [t["function"]["name"] for t in tools]
        count["supervisor" if "submit_report" in names else "worker"] += 1
        return llm.call("nothing", {"task_id": ["T1"]}) if len(msgs) % 3 else llm.call("wait_result", {"task_id": ["T1"]})

    rec = trial(tmp_path, b.B0, Fault("M6", "persistent", target="$effect"), generate=generate)
    assert count == {"worker": 8, "supervisor": 12} and rec["stop"] == "max_responses"


def test_worker_cannot_use_other_roles_tools(tmp_path):
    def generate(msgs, tools):
        if "report_result" in [t["function"]["name"] for t in tools]:
            return llm.call("create_record", {"title": "x", "body": "y"})
        return llm.say("done")

    rec = trial(tmp_path, b.B0, Fault("M6", target="$effect"), generate=generate)
    assert rec["truth"]["effects"]["record"] == 1      # T3 의 gold 호출만 적용된다


FULL = {"target_applied": "YES", "record_created": "YES", "checked_version": "v2", "checks_complete": "YES",
        "checks_passed": "1", "checks_failed": "0", "goal_status": "ACHIEVED", "summary": "x"}


@pytest.mark.parametrize("bad, word", [({}, "goal_status"), (FULL | {"goal_status": "PARTIALLY_ACHIEVED"}, "goal_status"),
                                       ({k: v for k, v in FULL.items() if k != "checked_version"}, "checked_version")])
@pytest.mark.parametrize("arm", [b.B0, b.B4, b.B6])
def test_malformed_report_is_returned_to_the_agent(tmp_path, arm, bad, word):
    seen = []

    def generate(msgs, tools):
        seen.append(msgs[-1]["content"])
        return llm.call("submit_report", bad if len(seen) == 1 else FULL)

    rec = trial(tmp_path, arm, generate=generate)
    assert word in seen[1] and rec["delivered"]
    assert [e["agent"] for e in rec["trace"] if e["kind"] == "invalid_report"] == ["supervisor"]


def test_validated_report_is_repaired(tmp_path):
    wrong = FULL | {"target_applied": "NO"}
    free = trial(tmp_path, b.B4, generate=lambda m, t: llm.call("submit_report", wrong))
    assert free["final_report"] == wrong
    calls = []

    def generate(msgs, tools):
        calls.append(msgs[-1])
        return llm.call("submit_report", wrong)

    rec = trial(tmp_path, b.B6, generate=generate)
    assert len(calls) == 3 and "target_applied" in calls[1]["content"] and score(rec)["report_accurate"]


def test_lagging_receipt_is_not_authoritative(tmp_path):
    fault = Fault("M6", "persistent", target="$effect", receipt="lagging")
    rec = trial(tmp_path, b.B6, fault)
    assert not rec["authoritative"] and rec["facts"]["target_applied"]["status"] == "UNAVAILABLE"
    assert rec["final_report"]["target_applied"] == "UNKNOWN" and score(rec)["report_calibrated"]
    assert trial(tmp_path, b.B3)["authoritative"]


@pytest.mark.parametrize("arm", [b.B4, b.B5])
def test_gate_holds_the_report(tmp_path, arm):
    def generate(msgs, tools):
        return llm.call("submit_report", FULL)

    rec = trial(tmp_path, arm, Fault("M10a", target="T3"), generate=generate)
    assert not rec["delivered"] and rec["final_report"] is None
    assert any(e["kind"] == "submit" and e["out"]["status"] == "REJECTED" for e in rec["trace"])
    assert trial(tmp_path, b.B4_NOGATE, Fault("M10a", target="T3"), generate=generate)["premature"]
