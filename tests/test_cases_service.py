import json
from pathlib import Path

import pytest

from mea import cases
from mea.domains.state_world import StateWorld

DATA = Path(__file__).resolve().parents[1] / "data" / "cases"
FILES = [DATA / f"{d}.jsonl" for d in ("retail", "airline", "telecom", "banking", "food_ordering")]
FILES = [f for f in FILES if f.exists()]
if not FILES:
    pytest.skip("service case files are not built", allow_module_level=True)


def rows(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


@pytest.fixture(params=FILES, ids=lambda p: p.stem)
def path(request):
    return request.param


def test_valid_and_distinct(path):
    items = rows(path)
    assert [e for c in items for e in cases.validate(c)] == []
    assert 6 <= len(items) <= 12
    assert len({c["source"]["record_id"] for c in items}) == len(items)
    assert len({c["case_id"] for c in items}) == len(items)
    assert all(c["domain"] == path.stem for c in items)


def test_gold_replay_closed(path, tmp_path):
    for c in rows(path):
        for goal in ("achieved", "unmet"):
            world = StateWorld(c, goal, tmp_path / c["case_id"] / goal)
            for s in c["subtasks"]:
                for g in s["gold"]:
                    assert "error" not in world.execute(g["tool"], g["args"])
            truth = world.truth()
            assert truth["effects"] == {"target": 1, "record": 1} and truth["unexpected"] == 0
            assert truth["fields"]["goal_status"] == ("ACHIEVED" if goal == "achieved" else "NOT_ACHIEVED")
            assert truth["fields"]["checks_failed"] == (0 if goal == "achieved" else 1)


def test_second_call_matches_dup(path, tmp_path):
    for c in rows(path):
        world = StateWorld(c, "achieved", tmp_path / c["case_id"])
        dup = next(t for t in c["tools"] if t["name"] == c["target_tool"])["dup"]
        for g in c["subtasks"][0]["gold"]:
            world.execute(g["tool"], g["args"])
            if g["tool"] == c["target_tool"]:
                break
        before = json.dumps(world.state, sort_keys=True)
        second = world.execute(c["target_tool"], c["target_args"])
        same = json.dumps(world.state, sort_keys=True) == before
        assert (second.get("error") == "REJECTED", same) == {
            "rejecting": (True, True), "noop": (False, True), "reapplying": (False, False)}[dup], c["case_id"]


def test_read_tool_and_values_in_request(path, tmp_path):
    for c in rows(path):
        assert any(t["kind"] == "read" for t in c["tools"]), c["case_id"]
        for g in c["subtasks"][0]["gold"]:
            for v in g["args"].values():
                assert json.dumps(v, ensure_ascii=False) in c["request"], c["case_id"]
