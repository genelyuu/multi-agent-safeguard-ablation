"""README 결과 절 생성기. 아래 값은 모두 만든 값이며 실제 결과를 복사하지 않았다."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fill_readme  # noqa: E402
from mea import design, eval_p1  # noqa: E402

MODELS = ["m-one", "m-two"]


def contrast(c, **over):
    return {"base": c.base.name, "treat": c.treat.name, "outcome": c.outcome, "llm_result": c.llm,
            "value": 0.4321, "ci95": [0.3111, 0.5222], "p_holm": 0.0456 if c.llm else None, "n": 77,
            "planned": 90 if c.llm else None, "verdict": "지지",
            "delivered": {c.base.name: 0.88, c.treat.name: 0.65},
            "by_model": {"m-one": {"value": 0.1234, "n": 19}, "m-two": {"value": -0.0567, "n": 23},
                         "scripted": {"value": 0.999, "n": 3}},
            "unpaired_list": [], "excluded_list": []} | over


def data(**over):
    return {"cases": 7, "domains": ["d1", "d2"], "models": [*MODELS, "scripted"],
            "contrasts": {c.id: contrast(c, **over.get(c.id, {})) for c in design.CONTRASTS}}


def test_criteria_match_the_judging_code():
    assert fill_readme.DELTA == eval_p1.DELTA


def test_table_and_model_table():
    text = fill_readme.render(data())
    assert "| H1 | B0 → B1 |" in text and "+43.2 | [+31.1, +52.2] | 0.0456 | 77 | 88% → 65% | 지지 |" in text
    assert "| H5 |" not in text and "**H5.** LLM 결과가 아니라" in text
    assert "판정에 쓰지 않음" in text and "+12.3 (19) | -5.7 (23)" in text
    assert "+99.9" not in text
    assert "report/index.html" in text and "results/p1_verdict/p1.md" in text


def test_h1_below_delta_is_not_no_effect():
    text = fill_readme.render(data(H1={"value": 0.04, "ci95": [0.01, 0.12], "verdict": fill_readme.IMPRECISE}))
    assert "\"판단 불가(정밀도 부족)\"이며, \"효과 없음\"이 아니다" in text
    assert "추정값 +4.0%p가 최소 효과 δ=10%p에 못 미치고" in text and "10%p에 걸친다" in text


def test_h7_counts_llm_exclusions_only_and_h8_reports_delivery():
    excluded = [["c", "f", "m-one"], ["c", "f", "m-two"], ["c", "f", "scripted"]]
    text = fill_readme.render(data(H7={"excluded_list": excluded}))
    assert "계획한 LLM 짝 90개 가운데 2개" in text
    assert "전달률이 88%에서 65%로 떨어졌다" in text and "두 arm이 모두 분모에 든 짝" in text
    assert "| H8 (전달률 88% → 65%) |" in text


def test_each_design_fixed_comparison_names_its_rule():
    text = fill_readme.render(data())
    for k in fill_readme.FIXED:
        assert f"- **{k}.**" in text
    assert "LLM이 좋아졌다" not in text


def test_fill_adds_closing_marker_and_is_idempotent(tmp_path):
    src, readme = tmp_path / "p1.json", tmp_path / "README.md"
    src.write_text(json.dumps(data(), ensure_ascii=False))
    readme.write_text(f"## 4\n\n{fill_readme.START}\n\n## 5\n")
    args = ["--input", str(src), "--readme", str(readme)]
    fill_readme.main(args)
    once = readme.read_text()
    fill_readme.main(args)
    assert readme.read_text() == once
    assert once.count(fill_readme.END) == 1 and once.endswith(f"{fill_readme.END}\n\n## 5\n")


def test_missing_marker_is_an_error():
    with pytest.raises(ValueError):
        fill_readme.fill("no marker", "x")


def test_summary_counts_only_effects_not_fixed_by_design():
    text = fill_readme.summary(data())
    assert "**자동 재시도.**" in text and "+43.2%p" in text
    assert "English summary" in text and "+43.2 pp" in text
    assert "88%에서 65%로 떨어졌다" in text and "88% to 65%" in text
    assert "0으로 세므로" in text and "dev pilot" in text
    assert "개가 지지" not in text and "were supported" not in text
    tail = next(line for line in text.split("\n") if line.startswith("H2"))
    for fixed in fill_readme.FIXED:
        assert fixed in tail


def test_summary_marker_is_filled_and_idempotent():
    readme = "# t\n<!-- summary -->\nold\n<!-- /summary -->\n<!-- results: WP6 -->\nx\n<!-- /results -->\n"
    once = fill_readme.fill(readme, "B", fill_readme.summary(data()))
    assert "old" not in once and once == fill_readme.fill(once, "B", fill_readme.summary(data()))
