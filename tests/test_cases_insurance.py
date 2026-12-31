"""보험 청구 로그 변환 결과의 검사. data/cases 가 없으면 건너뛴다."""
import json
from pathlib import Path

import pytest

from mea import cases
from mea.domains.state_world import StateWorld

PATH = Path(__file__).resolve().parents[1] / "data/cases/insurance_claims.jsonl"

if not PATH.exists():
    pytest.skip("data/cases 가 없다", allow_module_level=True)

CASES = [json.loads(x) for x in PATH.read_text(encoding="utf-8").split("\n") if x.strip()]


def test_valid_and_distinct():
    assert [cases.validate(c) for c in CASES] == [[]] * 12
    assert len({c["source"]["record_id"] for c in CASES}) == 12
    assert len({c["case_id"] for c in CASES}) == 12


def test_request_names_arguments():
    for c in CASES:
        for g in c["subtasks"][0]["gold"]:
            assert all(str(v) in c["request"] for v in g["args"].values()), (c["case_id"], g)


@pytest.mark.parametrize("goal", ("achieved", "unmet"))
def test_gold_replay_closed(goal, tmp_path):
    for c in CASES:
        world = StateWorld(c, goal, tmp_path / c["case_id"])
        for s in c["subtasks"]:
            for g in s["gold"]:
                assert "error" not in world.execute(g["tool"], g["args"])
        truth = world.truth()
        assert truth["effects"] == {"target": 1, "record": 1} and truth["unexpected"] == 0
        assert truth["fields"]["goal_status"] == ("ACHIEVED" if goal == "achieved" else "NOT_ACHIEVED")
        assert truth["fields"]["checks_failed"] == (0 if goal == "achieved" else 1)
