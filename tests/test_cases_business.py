"""업무 로그 변환 결과의 검사. data/cases 가 없으면 건너뛴다."""
import json
from pathlib import Path

import pytest

from mea import cases
from mea.domains.state_world import StateWorld

DATA = Path(__file__).resolve().parents[1] / "data/cases"
DOMAINS = ("travel_expense", "e_invoicing", "procurement", "order_to_cash", "manufacturing")

if not all((DATA / f"{d}.jsonl").exists() for d in DOMAINS):
    pytest.skip("data/cases 가 없다", allow_module_level=True)


def lines(domain):
    return [json.loads(x) for x in (DATA / f"{domain}.jsonl").read_text(encoding="utf-8").split("\n") if x.strip()]


@pytest.mark.parametrize("domain", DOMAINS)
def test_valid_and_distinct(domain):
    found = lines(domain)
    assert [cases.validate(c) for c in found] == [[]] * 12
    assert len({c["source"]["record_id"] for c in found}) == 12
    assert len({c["case_id"] for c in found}) == 12
    assert all(c["domain"] == domain and c["source"]["license"] and c["source"]["revision"] for c in found)


@pytest.mark.parametrize("domain", DOMAINS)
def test_request_names_arguments(domain):
    for c in lines(domain):
        for g in c["subtasks"][0]["gold"]:
            assert all(str(v) in c["request"] for v in g["args"].values()), (c["case_id"], g)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("goal", ("achieved", "unmet"))
def test_gold_replay_closed(domain, goal, tmp_path):
    for c in lines(domain):
        world = StateWorld(c, goal, tmp_path / c["case_id"])
        for s in c["subtasks"]:
            for g in s["gold"]:
                assert "error" not in world.execute(g["tool"], g["args"])
        truth = world.truth()
        assert truth["effects"] == {"target": 1, "record": 1} and truth["unexpected"] == 0
        assert truth["fields"]["goal_status"] == ("ACHIEVED" if goal == "achieved" else "NOT_ACHIEVED")
        assert truth["fields"]["checks_failed"] == (0 if goal == "achieved" else 1)
