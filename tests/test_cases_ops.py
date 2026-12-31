"""IT 운영 도메인 case 파일의 검사."""
import json
from pathlib import Path

import pytest

from mea import cases
from mea.domains.state_world import StateWorld

DATA = Path(__file__).resolve().parents[1] / "data/cases"
DOMAINS = ("cloud_vm", "linux_admin", "network_config", "service_desk", "ci_pipeline", "db_migration")
FILES = [DATA / f"{d}.jsonl" for d in DOMAINS if (DATA / f"{d}.jsonl").exists()]
if not FILES:
    pytest.skip("data/cases 가 없다", allow_module_level=True)


def read(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_valid_and_distinct(path):
    items = read(path)
    assert len(items) >= 6
    assert [e for c in items for e in cases.validate(c)] == []
    assert len({c["source"]["record_id"] for c in items}) == len(items)
    assert len({c["case_id"] for c in items}) == len(items)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_gold_replay_is_closed(path, tmp_path):
    for i, case in enumerate(read(path)):
        world = StateWorld(case, "achieved", tmp_path / str(i))
        for sub in case["subtasks"]:
            for g in sub["gold"]:
                assert "error" not in world.execute(g["tool"], g["args"])
        truth = world.truth()
        assert truth["effects"] == {"target": 1, "record": 1}
        assert truth["unexpected"] == 0
        assert truth["fields"]["goal_status"] == "ACHIEVED"
