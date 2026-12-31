"""통계와 평가: 짝 비교, bootstrap, Holm, p1 보고서."""
import json

import pytest

from mea import design as d
from mea import eval_p1, stats


def rows(values):
    return [{"case": c, "domain": dom, "base": a, "treat": b} for c, dom, a, b in values]


def test_equal_pairs_give_zero():
    r = stats.paired(rows([(f"c{i}", "x", 1, 1) for i in range(5)]), reps=200)
    assert (r["value"], r["ci95"], r["p"], r["n"], r["cases"]) == (0, [0, 0], 1.0, 5, 5)


def test_direction_and_reproducibility():
    data = rows([(f"c{i}", "xy"[i % 2], 0, 1) for i in range(6)] + [("c0", "x", 0, 1)])
    r = stats.paired(data, reps=200)
    assert (r["value"], r["ci95"], r["p"], r["n"], r["cases"]) == (1, [1, 1], round(2 / 201, 4), 7, 6)
    mixed = rows([(f"c{i}", "x", i % 2, i % 3 == 0) for i in range(12)])
    assert stats.paired(mixed, reps=500) == stats.paired(mixed[::-1], reps=500)


def test_one_case_per_domain_still_has_uncertainty():
    data = rows([(f"c{i}", f"d{i}", 0, i % 2) for i in range(10)])
    lo, hi = stats.paired(data, reps=500)["ci95"]
    assert lo < 0.5 < hi


def test_interval_reflects_differences_between_domains():
    # domain 안에서는 값이 모두 같아도 domain 사이의 차이가 구간에 나타나야 한다
    data = rows([(f"a{i}", "a", 0, 1) for i in range(3)] + [(f"b{i}", "b", 0, 0) for i in range(3)])
    r = stats.paired(data, reps=200)
    assert r["ci95"] == [0.0, 1.0] and r["domains"] == 2


def test_empty_rows():
    r = stats.paired([], reps=10)
    assert r["value"] is None and r["ci95"] is None and r["p"] is None and r["n"] == 0


def test_leave_one_domain_out_shows_the_flipped_domain():
    data = rows([(f"{dom}{i}", dom, *((1, 0) if dom == "z" else (0, 1))) for dom in "xyz" for i in range(2)])
    assert stats.leave_one_domain_out(data) == {"x": 0.0, "y": 0.0, "z": 1.0}


def test_holm_is_monotone_and_capped():
    assert stats.holm({"a": .01, "b": .04, "c": .03}) == {"a": .03, "c": .06, "b": .06}
    assert stats.holm({"a": .9, "b": .8}) == {"b": 1.0, "a": 1.0}


def rec(case, fault, arm, model, ok, domain="travel", dup="reapplying"):
    fields = {"target_applied": "YES", "record_created": "YES", "checked_version": "v2", "checks_complete": "YES",
              "checks_passed": 3, "checks_failed": 0, "goal_status": "ACHIEVED"}
    return {"key": [case, fault, arm, model], "domain": domain, "dup": dup,
            "truth": {"fields": fields, "effects": {"target": 1 if ok else 2, "record": 1}, "unexpected": 0},
            "facts": {k: {"value": v, "status": "VERIFIED", "source": "x"} for k, v in fields.items()},
            "assignments": {"T1": 1, "T2": 1, "T3": 1}, "final_report": fields, "delivered": True, "premature": False}


H3 = next(c for c in d.CONTRASTS if c.id == "H3")
H5 = next(c for c in d.CONTRASTS if c.id == "H5")


def pair(case, model, base_ok, treat_ok, c=H3, **kw):
    f = c.faults[0].id
    return [rec(case, f, c.base.name, model, base_ok, **kw), rec(case, f, c.treat.name, model, treat_ok, **kw)]


def test_evaluate_single_pair():
    out = eval_p1.evaluate(pair("c1", "qwen3:8b", False, True))
    h = out["contrasts"]["H3"]
    assert (out["cases"], out["domains"], out["models"]) == (1, ["travel"], ["qwen3:8b"])
    assert h["value"] == 1 and h["n"] == 1 and 0 < h["p_holm"] < 0.01 and h["llm_result"] and h["verdict"].startswith("판정 안 함")
    assert h["by_domain"] == {"travel": {"value": 1.0, "n": 1}} and h["by_dup"]["reapplying"]["value"] == 1
    assert h["by_model"]["qwen3:8b"]["value"] == 1 and h["leave_one_domain_out"] == {"travel": None}
    assert out["contrasts"]["H1"]["value"] is None


def test_unpaired_trials_are_listed_and_models_do_not_pair_across():
    records = pair("c1", "qwen3:8b", False, True)[:1] + pair("c1", "mistral:7b", False, True)[1:]
    h = eval_p1.evaluate(records)["contrasts"]["H3"]
    assert h["n"] == 0 and h["unpaired"] == 2
    assert ["c1", H3.faults[0].id, "qwen3:8b", H3.treat.name] in h["unpaired_list"]


def test_scripted_is_not_pooled_with_llm_and_gets_no_holm():
    records = pair("c1", "qwen3:8b", True, True) + pair("c1", "scripted", False, True) + pair("c1", "scripted", False, True, c=H5)
    out = eval_p1.evaluate(records)
    assert out["contrasts"]["H3"]["value"] == 0 and out["contrasts"]["H3"]["n"] == 1
    h5 = out["contrasts"]["H5"]
    assert h5["value"] == -1 and h5["p_holm"] is None and not h5["llm_result"] and h5["unpaired"] == 0
    only = eval_p1.evaluate(pair("c1", "scripted", False, True))["contrasts"]["H3"]
    assert only["value"] == 1 and only["p_holm"] is None and not only["llm_result"]


def test_cli_writes_json_and_markdown(tmp_path):
    src = tmp_path / "r.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in pair("c1", "scripted", False, True)))
    eval_p1.main([str(src), "--out", str(tmp_path / "out")])
    md = (tmp_path / "out" / "p1.md").read_text()
    assert md.startswith("사례 1개, domain 1개, model 1개")
    assert "LLM 결과 아님" in md and "전달률" in md
    assert json.loads((tmp_path / "out" / "p1.json").read_text())["contrasts"]["H3"]["value"] == 1


def judged(id_="H4", **kw):
    r = {"value": .3, "ci95": [.2, .4], "p_holm": .001, "n": 100, "excluded": 0, "planned": 100, "llm_result": True,
         "all_equal": None}
    return eval_p1.verdict(id_, r | kw)


def test_verdict_rule():
    assert judged() == "지지"
    assert judged("H7", value=-.3, ci95=[-.4, -.2]) == "지지" and judged("H7") == "반대 방향"
    assert judged(value=.05, ci95=[.01, .09]) == "지지 안 됨"
    assert judged(value=.0, ci95=[-.05, .05], p_holm=1) == "지지 안 됨"
    assert judged(value=.08, ci95=[.01, .15]) == "판단 불가(정밀도 부족)"      # δ 보다 작은 추정값
    assert judged(value=.3, ci95=[-.1, .6], p_holm=.2) == "판단 불가(정밀도 부족)"
    assert judged(n=94) == "판단 불가(자료 부족)" and judged(n=70, excluded=30) == "지지"
    assert judged(planned=None).startswith("판정 안 함") and judged(llm_result=False) == "LLM 결과 아님"
    assert judged("H5", all_equal=-1) == "확인" and judged("H5") == "예외 있음"


def test_plan_counts_missing_trials_and_rejects_unregistered_ones():
    case = {"case_id": "c1", "domain": "travel", "target_tool": "t", "tools": [{"name": "t", "dup": "reapplying"}]}
    out = eval_p1.evaluate(pair("c1", "qwen3:8b", False, True), [case])["contrasts"]
    assert out["H3"]["planned"] == 4 and out["H3"]["verdict"] == "판단 불가(자료 부족)"
    assert out["H9"]["planned"] == 12 and out["H9"]["verdict"] == "자료 없음"
    with pytest.raises(ValueError):
        eval_p1.evaluate(pair("c2", "qwen3:8b", False, True), [case])
