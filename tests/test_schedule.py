import importlib.util
import json
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from mea import design, llm, schedule
from mea.faults import Fault

ROOT = Path(__file__).resolve().parents[1]


def make(domain, n):
    return [{"case_id": f"{domain}-{i}", "domain": domain, "target_tool": f"{domain}_write", "tools": [{"name": f"{domain}_write", "dup": "reapplying"}]} for i in range(n)]


CASES = make("bank", 10) + make("shop", 7) + make("air", 3)


def ids(cs):
    return [c["case_id"] for c in cs]


def test_split_disjoint_stable_and_sized():
    s = schedule.split(CASES)
    assert s == schedule.split(list(reversed(CASES)))
    all_ids = ids(s["dev"]) + ids(s["eval"]) + ids(s["holdout"])
    assert sorted(all_ids) == sorted(ids(CASES))
    assert Counter(c["domain"] for c in s["dev"]) == {"bank": 1, "shop": 1, "air": 1}
    assert Counter(c["domain"] for c in s["holdout"]) == {"bank": 3, "shop": 2, "air": 1}


def test_adding_domain_changes_nothing_else():
    more = CASES + make("zoo", 8)
    for name, part in schedule.split(CASES).items():
        assert ids(part) == [c["case_id"] for c in schedule.split(more)[name] if c["domain"] != "zoo"]
    assert [schedule.goal_of(c, CASES) for c in CASES] == [schedule.goal_of(c, more) for c in CASES]


def test_goals_alternate_within_domain():
    for d in ("bank", "shop", "air"):
        goals = [schedule.goal_of(c, CASES) for c in schedule.ordered(CASES) if c["domain"] == d]
        assert all(a != b for a, b in zip(goals, goals[1:]))
    assert schedule.goal_of(CASES[0]) in ("achieved", "unmet")


def test_first_cases_are_not_all_the_same_goal():
    cs = [c for i in range(20) for c in make(f"d{i}", 2)]
    first = [schedule.goal_of(c, cs) for c in schedule.pick(cs, 20)]
    assert 5 <= first.count("achieved") <= 15


def test_duplicate_contrasts_run_only_where_repeating_adds_an_effect():
    case = {**CASES[0], "tools": [{"name": CASES[0]["target_tool"], "dup": "rejecting"}]}
    got = {(f.id, a.name) for _, f, a in schedule.jobs([case], scripted=True)}
    assert ("M6-$effect-network-t", "X-RETRY") not in got and ("M6-$effect-network-t", "B2") not in got
    assert ("M6-$effect-network-t", "X-KEY") in got


@pytest.mark.parametrize("n", range(1, 21))
def test_pick_balanced(n):
    got = schedule.pick(CASES, n)
    assert len(got) == n and len(set(ids(got))) == n
    counts = Counter(c["domain"] for c in got)
    full = Counter(c["domain"] for c in CASES)
    open_ = [counts[d] for d in full if counts[d] < full[d]]      # 사례가 남은 분야끼리는 차이 1 이하
    assert not open_ or max(counts.values()) - min(open_) <= 1


def test_resolve():
    case = CASES[0]
    assert schedule.resolve(Fault("M4", target="$effect"), case).target == "bank_write"
    f = Fault("M1", target="T1")
    assert schedule.resolve(f, case) == f


def test_jobs_unique_and_match_cells():
    cs = CASES[:2]
    jobs = schedule.jobs(cs, scripted=False)
    keys = [(c["case_id"], f.id, a.name) for c, f, a in jobs]
    assert len(keys) == len(set(keys))
    for c in cs:
        assert {(f, a) for i, f, a in keys if i == c["case_id"]} == design.cells()
    scripted = {(c["case_id"], f.id, a.name) for c, f, a in schedule.jobs(cs, scripted=True)}
    assert set(keys) <= scripted
    every = {(f.id, a.name) for x in design.CONTRASTS for f in x.faults for a in (x.base, x.treat)}
    assert {k[1:] for k in scripted} == every


def fake_trial(seen):
    def trial(case, fault, arm):
        assert fault.target != "$effect"
        seen.append((case["case_id"], fault.id, arm.name))
        return {"key": [case["case_id"], fault.id, arm.name, "m"], "note": "가"}
    return trial


def test_run_writes_unresolved_fault_id(tmp_path):
    jobs = schedule.jobs(CASES[:1], scripted=False)
    out = tmp_path / "d" / "m.jsonl"
    assert schedule.run(jobs, fake_trial([]), out) == len(jobs)
    keys = [json.loads(x)["key"] for x in out.read_text().splitlines()]
    assert [k[1] for k in keys] == [f.id for _, f, _ in jobs]
    assert any("$effect" in k[1] for k in keys) and all(k[3] == "m" for k in keys)


@pytest.mark.parametrize("keep", [0, 3])
def test_resume_after_torn_line(tmp_path, keep):
    jobs = schedule.jobs(CASES[:1], scripted=False)
    full, torn = tmp_path / "full.jsonl", tmp_path / "torn.jsonl"
    schedule.run(jobs, fake_trial([]), full)
    lines = full.read_bytes().split(b"\n")
    torn.write_bytes(b"".join(x + b"\n" for x in lines[:keep]) + lines[keep][:-4])    # 한글 중간에서 끊겨도 된다
    seen = []
    assert schedule.run(jobs, fake_trial(seen), torn) == len(jobs) - keep
    assert len(seen) == len(jobs) - keep
    assert torn.read_bytes() == full.read_bytes()
    assert schedule.run(jobs, fake_trial(seen), torn) == 0


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True)


def test_eval_guard(tmp_path):
    with pytest.raises(SystemExit):              # 파일 없음
        schedule.plan_commit(tmp_path)
    plan = tmp_path / "docs" / "PLAN_P1.md"
    plan.parent.mkdir()
    plan.write_text("a")
    with pytest.raises(SystemExit):              # git 저장소 아님
        schedule.plan_commit(tmp_path)
    git(tmp_path, "init", "-q")
    with pytest.raises(SystemExit):              # 추적 전
        schedule.plan_commit(tmp_path)
    git(tmp_path, "add", "docs/PLAN_P1.md")
    with pytest.raises(SystemExit):              # commit 전
        schedule.plan_commit(tmp_path)
    git(tmp_path, "commit", "-qm", "plan")
    assert len(schedule.plan_commit(tmp_path)) == 40
    plan.write_text("b")
    with pytest.raises(SystemExit):              # 수정 후 미반영
        schedule.plan_commit(tmp_path)


def cli():
    spec = importlib.util.spec_from_file_location("run_p1", ROOT / "scripts" / "run_p1.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_refusals(tmp_path, monkeypatch):
    m = cli()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    for argv in (["--model", llm.MODELS[0], "--split", "eval", "--out", str(tmp_path / "o")],      # 계획 없음
                 ["--model", "scripted", "--out", str(tmp_path / "results" / "pilot" / "x")],
                 ["--model", "scripted", "--split", "holdout", "--out", str(tmp_path / "o")]):
        with pytest.raises(SystemExit) as e:
            m.main(argv)
        assert e.value.code not in (0, None)
    assert not list(tmp_path.iterdir())
