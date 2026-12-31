"""docs/PLAN_P1.md 의 case_id, trial 수, 비교 표가 code 와 같은지 확인한다."""
import json
import re
from collections import Counter
from pathlib import Path

from mea import cases, design, llm, schedule

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs/PLAN_P1.md").read_text(encoding="utf-8")
EVERY = [c for p in sorted((ROOT / "data/cases").glob("*.jsonl")) for c in cases.load(p)]
EVAL = schedule.pick(schedule.split(EVERY)["eval"], 48)
PROV = json.loads((ROOT / "data/provenance.json").read_text(encoding="utf-8"))


def rows(marker):
    block = re.search(f"<!-- {marker} -->\n(.*?)\n<!-- /{marker} -->", DOC, re.S).group(1)
    return [[c.strip().strip("`") for c in line.strip("|").split("|")] for line in block.splitlines()]


def dup(case):
    return next(t["dup"] for t in case["tools"] if t["name"] == case["target_tool"])


def test_contrast_rows():
    want = [[c.id, c.base.name, c.treat.name, ", ".join(f"`{f.id}`" for f in c.faults).strip("`"), c.outcome,
             ", ".join(c.dup), "LLM" if c.llm else "scripted"] for c in design.CONTRASTS]
    assert rows("contrasts") == want


def test_case_rows():
    want = [[str(i), c["case_id"], c["domain"], PROV[c["domain"]], dup(c), schedule.goal_of(c, EVERY)]
            for i, c in enumerate(EVAL, 1)]
    assert rows("cases") == want
    assert rows("tiers") == [[t, str(n)] for t, n in ((t, Counter(PROV[c["domain"]] for c in EVAL)[t])
                                                      for t in ("field", "human", "simulated"))]


def test_trial_counts():
    models = len(llm.MODELS)
    for row in rows("dup"):
        group = [c for c in EVAL if dup(c) == row[0]]
        goals = Counter(schedule.goal_of(c, EVERY) for c in group)
        per = {len(schedule.jobs([c], False)) for c in group}
        assert len(per) == 1
        n = per.pop()
        assert row[1:] == [str(x) for x in (len(group), goals["achieved"], goals["unmet"], n, n * models)]
    want = []
    for c in design.CONTRASTS:
        group = [x for x in EVAL if dup(x) in c.dup]
        pairs = len(group) * len(c.faults)
        want.append([c.id, *map(str, (len(group), len({x["domain"] for x in group}), len(c.faults), pairs,
                                      pairs * (models if c.llm else 1)))])
    assert rows("counts") == want
    totals = [int(line[0].rsplit(": ", 1)[1].replace(",", "")) for line in rows("totals")]
    one = len(schedule.jobs(EVAL, False))
    assert totals == [one, one * models, len(schedule.jobs(EVAL, True))]
