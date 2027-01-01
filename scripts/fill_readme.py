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


def _h8_delivery(r) -> tuple:
    return r["delivered"][r["base"]], r["delivered"][r["treat"]]


# 설계가 treat 의 값을 거의 정하는 비교마다, 어떤 실행·채점 규칙이 결과에 개입하는지
DESIGN = {
    "H2": "registry는 같은 작업을 한 번만 배정하고, 위임과 결과 전달의 일시 장애를 LLM에 보이기 전에 다시 보낸다. "
          "위임 정확은 이 규칙으로 거의 정해진다.",
    "H3": "멱등 키가 있으면 이미 적용된 같은 요청을 다시 보내도 tool이 저장된 결과를 돌려주고 다시 적용하지 않는다. "
          "효과 정확히 한 번은 이 규칙으로 거의 정해진다.",
    "H9": "B6은 증거와 어긋난 필드를 다시 쓰게 하고(안내에 기대 값이 들어 있다), 남은 위반은 검증한 값으로 바꾼다. "
          "보고 적절은 이 규칙으로 거의 정해지며, LLM이 스스로 고친 것과 받아쓴 것을 나눌 수 없다.",
}


def notes(cs: dict) -> list:
    out = []
    if r := cs.get("H1"):
        low, high = r["ci95"]
        if r["verdict"] == IMPRECISE and r["value"] < DELTA <= high:
            text = (f"추정값 {pp(r['value'])}%p가 최소 효과 δ={DELTA * 100:.0f}%p에 못 미치고, 95% CI {interval(r)}%p가 "
                    f"{DELTA * 100:.0f}%p에 걸친다. 최소 효과를 확립하지 못하였으므로 \"{r['verdict']}\"이며, "
                    "\"효과 없음\"이 아니다.")
        else:
            text = f"판정은 \"{r['verdict']}\"이다(최소 효과 δ={DELTA * 100:.0f}%p)."
        values = [g["value"] for m, g in r["by_model"].items() if m != SCRIPTED]
        if values and min(values) < 0 < max(values):
            text += " LLM에 따라 차이의 부호가 갈리나, 이는 기술용 관찰이며 판정에 쓰지 않는다."
        out.append(f"- **H1.** {text}")
    for k in ("H2", "H3"):
        if k in cs:
            out.append(f"- **{k}.** {DESIGN[k]}")
    if "H4" in cs:
        out.append("- **H4.** 차이에는 자동 재시도가 timeout을 LLM에 숨기는 효과가 섞여 있다. 둘을 나누지 못한다.")
    if r := cs.get("H5"):
        out.append(f"- **H5.** LLM 결과가 아니라 scripted model의 동작 확인이다. {r['base']} → {r['treat']}, "
                   f"{r['outcome']} {pp(r['value'])}%p(짝 {r['n']}개), 판정 \"{r['verdict']}\". p 값은 없고 "
                   "Holm 보정에 넣지 않는다.")
    if r := cs.get("H7"):
        dropped = len(llm_only(r["excluded_list"]))
        out.append(f"- **H7.** 계획한 LLM 짝 {r['planned']}개 가운데 {dropped}개가 분모 밖이라 제외되어 {r['n']}개로 "
                   "계산하였다. 분모는 실행 뒤의 실제 상태로 정해지며, 차이는 두 arm이 모두 분모에 든 짝에만 적용된다.")
    if r := cs.get("H8"):
        base, treat = _h8_delivery(r)
        word = "떨어졌다" if treat < base else "달라졌다"
        out.append(f"- **H8.** completion gate는 점검·기록의 시도 흔적이 없으면 최종 보고를 거절한다. 조기 종료는 "
                   f"전달되지 않은 보고를 0으로 센다. 조기 종료의 차이 {pp(r['value'])}%p는 최종 보고 전달률이 "
                   f"{pct(base)}에서 {pct(treat)}로 {word}는 사실과 함께 읽어야 한다.")
    if "H9" in cs:
        out.append(f"- **H9.** {DESIGN['H9']}")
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
    lines += ["", "\\* treat의 값이 보호 장치의 규칙으로 거의 정해지는 비교. 어떤 규칙인지는 아래에 적었다.", "", "### 읽을 때의 주의", "", *notes(cs), "",
              "### LLM별 차이(판정에 쓰지 않음)", "", "값은 %p이며 괄호는 짝의 수이다. 기술용이다.", ""]
    lines += table(("가설", *models),
                   [(k + (f" (전달률 {delivery(r)})" if k == "H8" else ""),
                     *(f"{pp(r['by_model'][m]['value'])} ({r['by_model'][m]['n']})" if m in r["by_model"] else "-"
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
    """README 첫머리의 요약. 설계로 정해지지 않고 '지지'된 비교의 관찰값을 먼저 적는다. 지지된 비교의 개수는 세지 않는다."""
    cs = data["contrasts"]
    models = [m for m in data["models"] if m != SCRIPTED]
    ok = lambda k: k in cs and cs[k]["verdict"] == "지지" and k not in FIXED
    ko, en = [], []
    if ok("H4"):
        r = cs["H4"]
        ko.append(f"- **자동 재시도.** 멱등 키 위에 자동 재시도를 더하면 일시 장애에서 정상 종결이 {pp(r['value'])}%p"
                  f"(95% CI {_ci(r)}) 늘었다. timeout을 LLM에 숨기는 효과가 섞여 있어 둘을 나누지 못한다.")
        en.append(f"adding automatic retry on top of idempotency keys raised clean completion by {pp(r['value'])} pp "
                  "(this includes hiding timeouts from the LLM)")
    if ok("H6"):
        r = cs["H6"]
        ko.append(f"- **receipt 조회.** 재시도가 모두 실패한 뒤 receipt를 조회하면 지속 장애에서 보고 정확이 "
                  f"{pp(r['value'])}%p(95% CI {_ci(r)}) 늘었다.")
        en.append(f"receipt lookup after failed retries raised report accuracy by {pp(r['value'])} pp")
    if ok("H7"):
        r = cs["H7"]
        ko.append(f"- **검증한 증거.** 증거를 tool receipt와 실행 기록으로 검증하면 허위 성공이 {mag(r['value'])}%p"
                  f"(95% CI {_ci(r, flip=True)}) 줄었다. 두 arm이 모두 허위 성공의 분모에 든 짝에만 적용되는 값이다.")
        en.append(f"verified evidence cut false success claims by {mag(r['value'])} pp, in pairs where both arms "
                  "fell in the false-success denominator")
    cost = ""
    if r := cs.get("H8"):
        base, treat = r["delivered"][r["base"]], r["delivered"][r["treat"]]
        ko.append(f"- **completion gate의 대가.** gate는 점검·기록의 시도 흔적이 없으면 최종 보고를 거절한다. 조기 종료는 "
                  f"{mag(r['value'])}%p 줄었지만, 최종 보고 전달률이 {pct(base)}에서 {pct(treat)}로 떨어졌다. "
                  "조기 종료는 전달되지 않은 보고를 0으로 세므로, 이 감소에는 보고가 나가지 않은 trial이 들어 있다.")
        cost = (f" A completion gate can refuse early final reports; premature completion fell, but final-report "
                f"delivery fell from {pct(base)} to {pct(treat)}, and undelivered reports count as zero for premature "
                "completion.")
    if r := cs.get("H1"):
        ko.append(f"- **prompt 지시만으로는** 차이가 {pp(r['value'])}%p(95% CI {_ci(r)})로, 최소 효과 "
                  f"{DELTA * 100:.0f}%p를 확립하지 못하여 \"{r['verdict']}\"이다.")
    fixed = [k for k in FIXED if k in cs]
    head = (f"평가 사례 {data['cases']}건(domain {len(data['domains'])}개)에서 7–8B LLM {len(models)}종을 실행하였다. "
            "정상 경로는 정답 행동을 재생하고, LLM은 장애를 처음 본 뒤의 대응과 최종 보고를 맡는다. "
            "판정 기준은 dev pilot을 본 뒤 평가 전에 commit하였다. 아래는 설계로 정해지지 않는 비교의 관찰값이다.")
    tail = (f"{'·'.join(fixed)}는 보호 장치의 규칙이 treat의 값을 거의 정하는 비교이다. 각 비교에 어떤 규칙이 개입하는지는 "
            "[읽을 때의 주의](#읽을-때의-주의)에 적었다.")
    english = (f"Phase 1 over {data['cases']} cases from {len(data['domains'])} domains with {len(models)} local 7–8B LLMs. "
               "The normal path replays reference calls; the LLMs handle faults after they first appear and write the "
               "final report. Criteria were set after a dev pilot and committed before the eval. "
               "Among comparisons not fixed by design, " + "; ".join(en) + "." + cost + " "
               f"{'/'.join(fixed)} are largely determined by the safeguard rules. H1 (prompt rules) is inconclusive. "
               "Faults are injected, most domains are not field records, and no claim is made about larger models.")
    return "\n".join([head, "", *ko, "", tail, "", f"> **English summary.** {english}"])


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
