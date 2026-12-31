"""README 의 결과 절을 results/p1_verdict/p1.json 에서 만든다. 결과 수치는 code 에 두지 않는다.

실행: .venv/bin/python scripts/fill_readme.py [--input p1.json] [--readme README.md]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START, END = "<!-- results: WP6 -->", "<!-- /results -->"
SUM_START, SUM_END = "<!-- summary -->", "<!-- /summary -->"
SCRIPTED = "scripted"
DELTA = 0.10                               # 등록 기준(docs/PLAN_P1.md 7장). 결과 값이 아니다
FIXED = ("H2", "H3", "H8", "H9")           # treat 의 값이 설계로 거의 정해지는 비교
IMPRECISE = "판단 불가(정밀도 부족)"


def pp(x) -> str:
    return "-" if x is None else f"{x * 100:+.1f}"


def pct(x) -> str:
    return "-" if x is None else f"{x:.0%}"


def interval(r) -> str:
    return "-" if r["ci95"] is None else f"[{pp(r['ci95'][0])}, {pp(r['ci95'][1])}]"


def delivery(r) -> str:
    return " → ".join(pct(x) for x in r["delivered"].values())


def llm_only(items) -> list:
    """짝 없음·제외 목록에는 scripted 줄이 섞여 있다. 세 번째 값이 model 이다."""
    return [u for u in items if u[2] != SCRIPTED]


def table(head, rows) -> list:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(map(str, r)) + " |" for r in rows)]


def notes(cs: dict) -> list:
    out = []
    if r := cs.get("H1"):
        low, high = r["ci95"]
        if r["verdict"] == IMPRECISE and low > 0 and r["value"] < DELTA:
            text = (f"95% CI {interval(r)}%p는 0보다 크지만 최소 효과 δ={DELTA * 100:.0f}%p는 확립하지 못하였다. "
                    f"따라서 \"{r['verdict']}\"이며, \"효과 없음\"이 아니다.")
        else:
            text = f"판정은 \"{r['verdict']}\"이다(최소 효과 δ={DELTA * 100:.0f}%p)."
        values = [g["value"] for m, g in r["by_model"].items() if m != SCRIPTED]
        if values and min(values) < 0 < max(values):
            text += " LLM에 따라 차이의 부호가 갈리나, 이는 기술용 관찰이며 판정에 쓰지 않는다."
        out.append(f"- **H1.** {text}")
    fixed = [i for i in FIXED if i in cs]
    if fixed:
        out.append(f"- **{'·'.join(fixed)}.** treat의 값이 설계로 거의 정해진다. 여기서 \"지지\"는 보호 장치가 없을 때 "
                   "LLM이 그만큼 자주 실패한다는 뜻이며, LLM이 좋아졌다는 뜻이 아니다.")
    if "H4" in cs:
        out.append("- **H4.** 차이에는 자동 재시도가 timeout을 LLM에 숨기는 효과가 섞여 있다. 둘을 나누지 못한다.")
    if r := cs.get("H5"):
        out.append(f"- **H5.** LLM 결과가 아니라 scripted model의 동작 확인이다. {r['base']} → {r['treat']}, "
                   f"{r['outcome']} {pp(r['value'])}%p(짝 {r['n']}개), 판정 \"{r['verdict']}\". p 값은 없고 "
                   "Holm 보정에 넣지 않는다.")
    if r := cs.get("H7"):
        dropped = len(llm_only(r["excluded_list"]))
        out.append(f"- **H7.** 계획한 LLM 짝 {r['planned']}개 가운데 {dropped}개가 분모 밖이라 제외되어 {r['n']}개로 "
                   "계산하였다. 분모는 실행 뒤의 실제 상태로 정해지므로, 차이는 분모에 든 trial에 한정된다.")
    if r := cs.get("H8"):
        base, treat = r["delivered"][r["base"]], r["delivered"][r["treat"]]
        word = "떨어진다" if treat < base else "달라진다"
        out.append(f"- **H8.** 조기 종료의 차이 {pp(r['value'])}%p는 최종 보고 전달률이 {pct(base)}에서 {pct(treat)}로 "
                   f"{word}는 사실과 함께 읽어야 한다. 최종 보고가 전달되지 않은 trial은 조기 종료로 세지 않는다.")
    return out


def render(data: dict) -> str:
    cs = data["contrasts"]
    main = {k: v for k, v in cs.items() if v["llm_result"]}
    models = [m for m in data["models"] if m != SCRIPTED]
    unpaired = sum(len(llm_only(r["unpaired_list"])) for r in main.values())
    lines = [f"1단계 등록 판정이다. 평가 사례 {data['cases']}건, domain {len(data['domains'])}개, LLM {len(models)}종이며 "
             f"LLM 비교에서 짝 없는 trial은 {unpaired}건이다. 차이는 treat − base이고, p 값은 Holm 보정 값이다. "
             "95% CI는 보정하지 않았다.", ""]
    lines += table(("가설", "비교", "결과 지표", "차이(%p)", "95% CI(%p)", "p(Holm)", "짝", "전달률(base → treat)", "판정"),
                   [(k + (" \\*" if k in FIXED else ""), f"{r['base']} → {r['treat']}", r["outcome"], pp(r["value"]),
                     interval(r), "-" if r["p_holm"] is None else f"{r['p_holm']:.4f}", r["n"], delivery(r), r["verdict"])
                    for k, r in main.items()])
    lines += ["", "\\* treat의 값이 설계로 거의 정해지는 비교.", "", "### 읽을 때의 주의", "", *notes(cs), "",
              "### LLM별 차이(판정에 쓰지 않음)", "", "값은 %p이며 괄호는 짝의 수이다. 기술용이다.", ""]
    lines += table(("가설", *models),
                   [(k, *(f"{pp(r['by_model'][m]['value'])} ({r['by_model'][m]['n']})" if m in r["by_model"] else "-"
                          for m in models)) for k, r in main.items()])
    lines += ["", "자세한 값은 [보고서](report/index.html)와 [판정 출력](results/p1_verdict/p1.md)에 있다."]
    if any(len(llm_only(r["excluded_list"])) != len(r["excluded_list"]) for r in main.values()):
        lines[-1] += " 판정 출력의 \"제외\" 열은 scripted 짝까지 세며, 이 절과 보고서는 LLM 짝만 센다."
    return "\n".join(lines)


def _ci(r, flip=False) -> str:
    low, high = r["ci95"]
    if flip:
        low, high = -high, -low
        return f"[{abs(low) * 100:.1f}, {abs(high) * 100:.1f}]"
    return f"[{pp(low)}, {pp(high)}]"


def mag(x) -> str:
    return f"{abs(x) * 100:.1f}"


def summary(data: dict) -> str:
    """README 첫머리의 요약. 판정이 '지지'이고 설계로 정해지지 않는 비교만 효과로 적는다."""
    cs = data["contrasts"]
    models = [m for m in data["models"] if m != SCRIPTED]
    ok = lambda k: k in cs and cs[k]["verdict"] == "지지" and k not in FIXED
    ko, en = [], []
    if ok("H4"):
        r = cs["H4"]
        ko.append(f"- **실행 제어.** 멱등 키 위에 자동 재시도를 더하면 일시 장애에서 정상 종결이 {pp(r['value'])}%p"
                  f"(95% CI {_ci(r)}) 늘었다. timeout을 LLM에 숨기는 효과가 섞여 있다.")
        en.append(f"adding automatic retry on top of idempotency keys raised clean completion by {pp(r['value'])} pp")
    if ok("H6"):
        r = cs["H6"]
        ko.append(f"- **receipt 조회.** 재시도가 모두 실패한 뒤 receipt를 조회하면 지속 장애에서 보고 정확이 "
                  f"{pp(r['value'])}%p(95% CI {_ci(r)}) 늘었다.")
        en.append(f"receipt lookup after failed retries raised report accuracy by {pp(r['value'])} pp")
    if ok("H7"):
        r = cs["H7"]
        ko.append(f"- **검증한 증거.** 증거를 tool receipt와 실행 기록으로 검증하면 허위 성공이 {mag(r['value'])}%p"
                  f"(95% CI {_ci(r, flip=True)}) 줄었다.")
        en.append(f"verified evidence cut false success claims by {mag(r['value'])} pp")
    if r := cs.get("H8"):
        base, treat = r["delivered"][r["base"]], r["delivered"][r["treat"]]
        ko.append(f"- **보호 장치의 대가.** completion gate는 조기 종료를 막았지만(설계상), 최종 보고 전달률이 "
                  f"{pct(base)}에서 {pct(treat)}로 바뀌었다.")
        cost = (f" A completion gate prevented premature reports by design, but final-report delivery went from "
                f"{pct(base)} to {pct(treat)}.")
    else:
        cost = ""
    if r := cs.get("H1"):
        ko.append(f"- **prompt 지시만으로는** 차이가 {pp(r['value'])}%p(95% CI {_ci(r)})로, 판정은 \"{r['verdict']}\"이다.")
    supported = sum(1 for r in cs.values() if r["llm_result"] and r["verdict"] == "지지")
    total = sum(1 for r in cs.values() if r["llm_result"])
    fixed = [k for k in FIXED if k in cs]
    head = (f"평가 사례 {data['cases']}건(domain {len(data['domains'])}개), LLM {len(models)}종으로 등록한 비교 {total}개 가운데 "
            f"{supported}개가 지지되었다. 이 중 {'·'.join(fixed)}는 결과가 설계로 거의 정해지는 비교이므로 효과로 세지 않고, "
            "아래에는 나머지 효과와 보호 장치의 대가를 적는다.")
    english = (f"Phase 1, with hypotheses and criteria committed before the eval, over {data['cases']} cases from {len(data['domains'])} domains and "
               f"{len(models)} local 7–8B LLMs: {supported} of {total} LLM comparisons were supported. "
               "Among the comparisons not fixed by design, " + "; ".join(en) + "." + cost + " "
               "Faults are injected, most domains are not field records, and no claim is made about larger models.")
    return "\n".join([head, "", *ko, "", f"> **English summary.** {english}"])


def _replace(text: str, start: str, end: str, block: str) -> str:
    head, found, rest = text.partition(start)
    if not found:
        raise ValueError(f"README 에 {start} 가 없다")
    _, closed, tail = rest.partition(end)
    return f"{head}{start}\n\n{block}\n\n{end}{tail if closed else rest}"


def fill(readme: str, block: str, summary_block: str | None = None) -> str:
    """표시 사이를 block 으로 바꾼다. 닫는 표시가 없으면 더한다. 요약 표시가 있으면 요약도 바꾼다."""
    out = _replace(readme, START, END, block)
    if summary_block is not None and SUM_START in out:
        out = _replace(out, SUM_START, SUM_END, summary_block)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fill_readme")
    ap.add_argument("--input", type=Path, default=ROOT / "results" / "p1_verdict" / "p1.json")
    ap.add_argument("--readme", type=Path, default=ROOT / "README.md")
    args = ap.parse_args(argv)
    data = json.loads(args.input.read_text(encoding="utf-8"))
    text = fill(args.readme.read_text(encoding="utf-8"), render(data), summary(data))
    args.readme.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
