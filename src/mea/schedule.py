"""사례 분할, 실행 목록, 이어 쓰기 runner. LLM 과 workflow 는 모르며 trial 콜백만 받는다."""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path

from .design import CONTRASTS, EFFECT_TOOL
from .faults import Fault

GOALS = ("achieved", "unmet")


def _hash(case) -> str:
    return hashlib.sha256(case["case_id"].encode()).hexdigest()


def ordered(cases) -> list:
    """분야 이름순, 분야 안에서는 case_id 의 sha256 순."""
    return sorted(cases, key=lambda c: (c["domain"], _hash(c)))


def _by_domain(cases) -> dict:
    out = {}
    for c in ordered(cases):
        out.setdefault(c["domain"], []).append(c)
    return out


def split(cases, dev_per_domain=1, holdout_share=0.3) -> dict:
    """분야마다 hash 순으로 dev, holdout, eval 을 차례로 자른다. holdout_share 는 분야 전체 수에 대한 비율(반올림)."""
    out = {"dev": [], "eval": [], "holdout": []}
    for group in _by_domain(cases).values():
        a = dev_per_domain
        b = a + int(len(group) * holdout_share + 0.5)
        out["dev"] += group[:a]
        out["holdout"] += group[a:b]
        out["eval"] += group[b:]
    return out


def goal_of(case, cases=None) -> str:
    """cases(분야 전체)를 주면 분야 안의 hash 순으로 번갈아 정한다. 없으면 hash 의 홀짝이며 번갈음은 보장하지 않는다.

    시작하는 목표는 분야 이름의 hash 로 정한다. 모두 같은 목표로 시작하면 분야마다 앞의 사례만 고를 때 한쪽 목표에 몰린다.
    """
    if cases is None:
        return GOALS[int(_hash(case), 16) % 2]
    peers = [c["case_id"] for c in _by_domain(cases)[case["domain"]]]
    start = int(hashlib.sha256(case["domain"].encode()).hexdigest(), 16)
    return GOALS[(peers.index(case["case_id"]) + start) % 2]


def pick(cases, n) -> list:
    """분야를 돌아가며 하나씩 고른다."""
    groups = list(_by_domain(cases).values())
    depth = max(map(len, groups), default=0)
    return [g[i] for i in range(depth) for g in groups if i < len(g)][:n]


def resolve(fault: Fault, case) -> Fault:
    return replace(fault, target=case["target_tool"]) if fault.target == EFFECT_TOOL else fault


def jobs(cases, scripted: bool) -> list:
    """(사례, 장애, arm). 장애의 "$effect" 는 그대로 두고 실행 직전에 바꾼다."""
    out = []
    for case in cases:
        dup = next(t["dup"] for t in case["tools"] if t["name"] == case["target_tool"])
        cells = {(f.id, a.name): (f, a) for c in CONTRASTS if (c.llm or scripted) and dup in c.dup
                 for f in c.faults for a in (c.base, c.treat)}
        out += [(case, f, a) for f, a in cells.values()]
    return out


def _done(out: Path) -> set:
    """이미 기록된 (case_id, fault_id, arm). 끊겨서 잘린 마지막 줄은 지운다."""
    if not out.exists():
        return set()
    data = out.read_bytes()
    if data and not data.endswith(b"\n"):
        data = data[:data.rfind(b"\n") + 1]
        out.write_bytes(data)
    return {tuple(json.loads(line)["key"][:3]) for line in data.split(b"\n") if line}


def run(jobs, trial, out: Path) -> int:
    """trial(case, fault, arm) -> record. out 은 model 하나의 파일이다. 새로 실행한 수를 돌려준다."""
    out.parent.mkdir(parents=True, exist_ok=True)
    done, n = _done(out), 0
    for case, fault, arm in jobs:
        key = (case["case_id"], fault.id, arm.name)
        if key in done:
            continue
        rec = trial(case, resolve(fault, case), arm)
        rec["key"] = [*key, rec["key"][3]]
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        done.add(key)
        n += 1
    return n


def git_output(root: Path, *args) -> str:
    try:
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as e:
        raise SystemExit(f"eval 실행 불가: git {args[0]} 실패({getattr(e, 'stderr', e)})")


def plan_commit(root: Path) -> str:
    """docs/PLAN_P1.md 가 commit 된 그대로일 때만 그 commit hash 를 돌려준다."""
    plan = "docs/PLAN_P1.md"
    if not (root / plan).is_file():
        raise SystemExit(f"eval 실행 불가: {plan} 이 없다")
    git_output(root, "ls-files", "--error-unmatch", "--", plan)
    if git_output(root, "status", "--porcelain", "--", plan):
        raise SystemExit(f"eval 실행 불가: {plan} 에 commit 되지 않은 변경이 있다")
    commit = git_output(root, "log", "-1", "--format=%H", "--", plan)
    if not commit:
        raise SystemExit(f"eval 실행 불가: {plan} 의 commit 이 없다")
    return commit
