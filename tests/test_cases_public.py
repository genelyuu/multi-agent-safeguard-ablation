"""scripts/build_cases_public.py 가 만든 case 파일 검사. data/cases 가 없으면 건너뛴다."""
import json
from pathlib import Path

import pytest

from mea import cases
from mea.domains.state_world import StateWorld, holds

DOMAINS = ("public_subsidy", "hospital", "spreadsheet", "smart_factory")
DATA = Path(__file__).resolve().parents[1] / "data/cases"
FILES = [DATA / f"{d}.jsonl" for d in DOMAINS if (DATA / f"{d}.jsonl").exists()]
if not FILES:
    pytest.skip("data/cases 가 없다", allow_module_level=True)

ALL = [json.loads(line) for f in FILES for line in f.read_text(encoding="utf-8").split("\n") if line.strip()]


def leaves(v):
    if isinstance(v, dict):
        v = [x for pair in v.items() for x in pair]
    if isinstance(v, list):
        return [y for x in v for y in leaves(x)]
    return [json.dumps(v) if isinstance(v, bool) else str(v)]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_file(path):
    loaded = cases.load(path)          # 모든 줄이 validate 를 통과해야 한다
    assert len(loaded) == 12
    assert {c["domain"] for c in loaded} == {path.stem}
    assert len({c["source"]["record_id"].split()[0] for c in loaded}) == 12


@pytest.mark.parametrize("case", ALL, ids=lambda c: c["case_id"])
def test_gold_closed(case, tmp_path):
    w = StateWorld(case, "achieved", tmp_path)
    for s in case["subtasks"]:
        for g in s["gold"]:
            assert "error" not in w.execute(g["tool"], g["args"])
    truth = w.truth()
    assert truth["effects"] == {"target": 1, "record": 1} and truth["unexpected"] == 0
    assert all(holds(w.state, p) for p in case["checks"])
    assert truth["fields"]["goal_status"] == "ACHIEVED" and truth["fields"]["checks_failed"] == 0


@pytest.mark.parametrize("case", ALL, ids=lambda c: c["case_id"])
def test_request_names_arguments(case):
    for g in case["subtasks"][0]["gold"]:
        for value in leaves(list(g["args"].values())):
            assert value in case["request"] and value in case["subtasks"][0]["instruction"]
    assert any(t["kind"] == "read" for t in case["tools"])
