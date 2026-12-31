"""보고서 생성기. 아래 값은 모두 만든 값이며 실제 결과를 복사하지 않았다."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import make_report  # noqa: E402
from mea import design, eval_p1, llm  # noqa: E402

MODELS = list(llm.MODELS)


def contrast(c, **over):
    r = {"rq": c.rq, "base": c.base.name, "treat": c.treat.name, "outcome": c.outcome, "llm_result": c.llm,
         "value": 0.4321, "ci95": [0.3111, 0.5222], "p": 0.0123, "p_holm": 0.0456 if c.llm else None,
         "n": 77, "cases": 7, "domains": 5, "planned": 90 if c.llm else None, "all_equal": None,
         "verdict": "판단 불가(정밀도 부족)", "delivered": {c.base.name: 0.8771, c.treat.name: 0.6541},
         "by_model": {m: {"value": 0.1234, "n": 19} for m in MODELS},
         "by_provenance": {"field": {"value": 0.2349, "n": 11}},
         "by_fault": {}, "by_goal": {}, "by_domain": {}, "by_dup": {}, "leave_one_domain_out": {},
         "unpaired": 0, "unpaired_list": [], "excluded": 0, "excluded_list": []}
    return r | over


def output(models=None, **over):
    return {"cases": 7, "domains": ["d1"], "models": models or [*MODELS, "scripted"], "trials": 999,
            "contrasts": {c.id: contrast(c, **over.get(c.id, {})) for c in design.CONTRASTS}}


def build(tmp_path, out, folder="verdict"):
    src = tmp_path / folder
    src.mkdir()
    (src / "p1.json").write_text(json.dumps(out, ensure_ascii=False))
    dest = tmp_path / "report" / "index.html"
    make_report.main([str(src), "--out", str(dest)])
    return dest.read_text()


def test_numbers_come_from_input(tmp_path):
    page = build(tmp_path, output(H1={"value": 0.0917, "ci95": [0.0133, 0.1777], "p_holm": 0.0271}))
    for s in ("+9.2", "+1.3", "+17.8", "0.0271", "87.7%", "65.4%", "+12.3", "+23.5"):
        assert s in page, s
    assert "<svg" in page and "<script" not in page and "http://" not in page.replace("http://www.w3.org", "")


def test_changed_input_changes_page(tmp_path):
    assert "+66.6" not in build(tmp_path, output(), "a")
    assert "+66.6" in build(tmp_path, output(H4={"value": 0.6662}), "b")


def test_registered_output_has_no_banner(tmp_path):
    assert make_report.BANNER not in build(tmp_path, output())


@pytest.mark.parametrize("folder", ["p1_dev2", "DEV"])
def test_banner_for_dev_folder(tmp_path, folder):
    assert make_report.BANNER in build(tmp_path, output(), folder)


def test_banner_without_plan(tmp_path):
    over = {c.id: {"planned": None} for c in design.CONTRASTS}
    assert make_report.BANNER in build(tmp_path, output(**over))


def test_banner_when_a_model_is_missing(tmp_path):
    assert make_report.BANNER in build(tmp_path, output(models=MODELS[:3]))


def test_scripted_rows_are_kept_apart(tmp_path):
    excluded = [["case-l", "F", MODELS[0]], ["case-s", "F", "scripted"]]
    by_model = {MODELS[0]: {"value": 0.1, "n": 3}, "scripted": {"value": 0.7777, "n": 3}}
    out = output(H7={"excluded": 2, "excluded_list": excluded, "by_model": by_model, "n": 80, "planned": 90})
    page = build(tmp_path, out)
    assert "+77.8" not in page                      # LLM 별 표에 scripted 를 넣지 않는다
    llm_part, scripted_part = page.split('id="scripted"')
    assert "case-l" in llm_part and "case-s" not in llm_part and "case-s" in scripted_part
    row = llm_part.split('<tr id="v-H7">')[1].split("</tr>")[0]
    assert "<td>1</td><td>9</td>" in row            # 제외 1(LLM), 결손 90 − 80 − 1
    assert "H5" in scripted_part


def test_values_without_llm_rows_are_not_shown(tmp_path):
    page = build(tmp_path, output(H1={"llm_result": False, "value": 0.8888, "by_provenance": {}}))
    assert "+88.8" not in page and make_report.BANNER in page


def test_zero_width_interval_is_labelled(tmp_path):
    assert "구간 폭 0" in build(tmp_path, output(H2={"all_equal": 1, "value": 1.0, "ci95": [1.0, 1.0]}))


def test_input_text_is_escaped(tmp_path):
    page = build(tmp_path, output(H1={"verdict": "<b>x</b>"}))
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


def test_accepts_real_eval_output_format(tmp_path):
    rec = {"domain": "airline", "dup": "noop", "goal": "achieved", "delivered": True, "premature": False,
           "assignments": {"T1": 1, "T2": 1, "T3": 1}, "final_report": None, "facts": {},
           "truth": {"fields": {"goal_status": "ACHIEVED", "checks_complete": "YES"},
                     "effects": {"target": 1, "record": 1}, "unexpected": 0}}
    records = [rec | {"key": ["c1", "M1-T1-network-t", arm, MODELS[0]]} for arm in ("B0", "B2")]
    page = build(tmp_path, eval_p1.evaluate(records))
    assert "자료 없음" in page and make_report.BANNER in page
