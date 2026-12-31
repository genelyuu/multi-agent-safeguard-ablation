"""eval_p1 의 출력(p1.json)만 읽어 report/index.html 한 파일을 만든다. 결과 수치는 code 에 두지 않는다.

실행: .venv/bin/python scripts/make_report.py <eval_p1 --out 폴더> [--out report/index.html]
"""
from __future__ import annotations

import argparse
import json
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mea import llm  # noqa: E402
from mea.eval_p1 import DELTA, MAX_LOST, SCRIPTED, SIGN  # noqa: E402  등록한 판정 상수

BANNER = "등록 판정 아님"
TIERS = {"field": "현장 기록", "human": "사람이 만들거나 실험 환경에서 기록", "simulated": "벤치마크·모의·합성"}
FIXED = ("H2", "H3", "H8", "H9")      # treat 의 값이 설계로 거의 정해지는 비교(docs/REVIEW.md)
CSS = """
body{font:15px/1.55 system-ui,sans-serif;max-width:1080px;margin:0 auto;padding:24px;color:#1b1f24;background:#fff}
h1{font-size:24px}h2{font-size:18px;margin-top:36px}h3{font-size:15px}
table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid #d0d7de;padding:5px 9px;text-align:right}th:first-child,td:first-child{text-align:left}
.scroll{overflow-x:auto}.banner{background:#b42318;color:#fff;font-weight:700;padding:12px 16px;border-radius:6px}
.note{color:#57606a;font-size:13px}svg{max-width:100%;height:auto;font:12px system-ui,sans-serif}
"""


def not_registered(out: dict, folder: str) -> list:
    """등록 판정으로 볼 수 없는 이유. 비어 있으면 띠를 넣지 않는다."""
    llm_rows = [r for r in out["contrasts"].values() if r["llm_result"] or r["planned"] is not None]
    why = []
    if "dev" in folder.lower():
        why.append("입력 폴더 이름에 dev 가 있다")
    if not llm_rows or any(r["planned"] is None for r in llm_rows):
        why.append("등록 대조(--plan-cases) 없이 계산하였다")
    if not all(r["llm_result"] for r in llm_rows) or set(llm.MODELS) - set(out["models"]):
        why.append("등록한 LLM 네 종의 결과가 모두 있지 않다")
    return why


def pp(x) -> str:
    """비율의 차이를 %p 로."""
    return "-" if x is None else f"{x * 100:+.1f}"


def pct(x) -> str:
    return "-" if x is None else f"{x:.1%}"


def cell(x) -> str:
    return "-" if x is None else escape(str(x))


def table(head, rows, ids=None) -> str:
    th = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join((f'<tr id="{ids[i]}">' if ids else "<tr>") + "".join(f"<td>{v}</td>" for v in r) + "</tr>"
                   for i, r in enumerate(rows))
    return f'<div class="scroll"><table><tr>{th}</tr>{body}</table></div>'


def split_scripted(items):
    return [u for u in items if u[2] != SCRIPTED], [u for u in items if u[2] == SCRIPTED]


def verdict_table(contrasts) -> str:
    rows, ids = [], []
    for id_, r in contrasts.items():
        unpaired, _ = split_scripted(r["unpaired_list"])
        excluded, _ = split_scripted(r["excluded_list"])
        n = r["n"] if r["llm_result"] else 0
        lost = None if r["planned"] is None else r["planned"] - n - len(excluded)
        ci = "-" if r["ci95"] is None else f"[{pp(r['ci95'][0])}, {pp(r['ci95'][1])}]"
        if r["all_equal"] is not None:
            ci += " · 구간 폭 0(불확실성 아님)"
        sent = " → ".join(pct(x) for x in r["delivered"].values())
        rows.append([escape(id_) + (" *" if id_ in FIXED else ""), f"{escape(r['base'])} → {escape(r['treat'])}",
                     escape(r["outcome"]), pp(r["value"]), ci, "-" if r["p_holm"] is None else f"{r['p_holm']:.4f}",
                     cell(n), cell(len(unpaired)), cell(len(excluded)), cell(lost), sent, escape(str(r["verdict"]))])
        ids.append(f"v-{escape(id_)}")
    return table(("가설", "비교", "결과 지표", "차이(%p)", "95% CI", "p(Holm)", "짝", "짝 없음", "제외", "결손",
                  "전달률", "판정"), rows, ids)


def forest(contrasts) -> str:
    """가설 방향을 오른쪽(+)으로 맞춘 차이와 95% CI."""
    items = []
    for id_, r in contrasts.items():
        if r["ci95"] is None:
            continue
        s = SIGN.get(id_, 1)
        low, high = sorted(s * x for x in r["ci95"])
        items.append((id_, s * r["value"], low, high))
    if not items:
        return "<p>그릴 값이 없다.</p>"
    lo = min(0.0, *(i[2] for i in items))
    hi = max(DELTA, *(i[3] for i in items))
    pad = (hi - lo) * 0.06
    lo, hi = lo - pad, hi + pad
    left, width, step = 56, 640, 30
    height = step * len(items) + 40

    def x(v):
        return round(left + (v - lo) / (hi - lo) * width, 1)

    parts = [f'<svg viewBox="0 0 {left + width + 150} {height}" role="img" aria-label="가설별 차이와 95% 신뢰구간">']
    for v, label, dash in ((0.0, "0", ""), (DELTA, f"δ {pp(DELTA)}", ' stroke-dasharray="4 4"')):
        parts.append(f'<line x1="{x(v)}" y1="0" x2="{x(v)}" y2="{height - 24}" stroke="#8c959f"{dash}/>'
                     f'<text x="{x(v)}" y="{height - 8}" text-anchor="middle">{label}</text>')
    for i, (id_, d, low, high) in enumerate(items):
        y = i * step + 18
        parts.append(f'<text x="4" y="{y + 4}">{escape(id_)}</text>'
                     f'<line x1="{x(low)}" y1="{y}" x2="{x(high)}" y2="{y}" stroke="#0969da" stroke-width="3"/>'
                     f'<circle cx="{x(d)}" cy="{y}" r="5" fill="#0969da"/>'
                     f'<text x="{left + width + 8}" y="{y + 4}">{pp(d)} [{pp(low)}, {pp(high)}]</text>')
    return "".join(parts) + "</svg>"


def group_table(contrasts, key, names, labels) -> str:
    rows = []
    for id_, r in contrasts.items():
        g = r[key]
        rows.append([escape(id_)] + [f"{pp(g[n]['value'])} ({cell(g[n]['n'])})" if n in g else "-" for n in names])
    return table(["가설", *labels], rows)


def lists(contrasts, pick) -> str:
    out = []
    for id_, r in contrasts.items():
        for label, key in (("짝 없음(사례, 장애, model, 빠진 arm)", "unpaired_list"),
                           ("분모 밖이라 제외(사례, 장애, model)", "excluded_list")):
            items = pick(r[key])
            if items:
                lis = "".join(f"<li>{escape(', '.join(map(str, u)))}</li>" for u in items)
                out.append(f"<details><summary>{escape(id_)} · {label}: {len(items)}건</summary><ul>{lis}</ul></details>")
    return "".join(out) or "<p>없다.</p>"


def render(out: dict, folder: str) -> str:
    cs = out["contrasts"]
    # LLM 줄이 없는 비교의 값은 scripted 의 것이므로 결과 자리에 싣지 않는다
    blank = {"value": None, "ci95": None, "p_holm": None, "all_equal": None, "delivered": {}, "by_model": {}, "by_provenance": {}}
    main = {k: v if v["llm_result"] else v | blank for k, v in cs.items() if k != "H5"}
    models = [m for m in out["models"] if m != SCRIPTED]
    tiers = [t for t in TIERS if any(t in r["by_provenance"] for r in main.values())]
    why = not_registered(out, folder)
    banner = f'<p class="banner">{BANNER} — {escape(", ".join(why))}.</p>' if why else ""
    h5 = cs.get("H5")
    scripted = "<p>H5 자료가 없다.</p>"
    if h5:
        scripted = table(("가설", "비교", "결과 지표", "차이(%p)", "짝", "판정"),
                         [["H5", f"{escape(h5['base'])} → {escape(h5['treat'])}", escape(h5["outcome"]), pp(h5["value"]),
                           cell(h5["n"]), escape(str(h5["verdict"]))]])
    arms = [[escape(i), escape(a), pct(v)] for i, r in main.items() for a, v in r["delivered"].items()]
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Multi-agent 실행·보고 보증: 1단계</title><style>{CSS}</style></head><body>
{banner}
<h1>Multi-agent 실행·보고 보증: 1단계 장애 주입 비교</h1>
<p class="note">장애는 주입한 것이다. LLM 은 7–8B 네 종이며 더 큰 LLM 에 결과가 옮겨진다고 주장하지 않는다.
1인 프로젝트이며 AI 도구를 사용하였다.</p>
<h2>가설별 판정</h2>
{verdict_table(main)}
<p class="note">차이는 treat − base. 판정의 최소 효과 δ 는 {pp(DELTA)}%p, 결손 허용치는 계획한 짝의 {MAX_LOST:.0%}이다.
짝·짝 없음·제외·결손은 LLM 줄만 센다. * 표시는 treat 의 값이 설계로 거의 정해지는 비교이며,
보호 장치가 없을 때 LLM 이 얼마나 실패하는가를 읽는 것이다. LLM 이 좋아졌다는 뜻이 아니다.</p>
<h2>차이와 95% CI</h2>
<p class="note">가설이 감소를 예상하는 비교는 부호를 뒤집었다. 오른쪽이 가설 방향이다. 단위는 %p.</p>
{forest(main)}
<h2>arm 별 전달률</h2>
{table(("가설", "arm", "전달률"), arms)}
<h2>LLM 별 차이(%p, 괄호는 짝의 수)</h2>
<p class="note">기술용이며 판정에는 쓰지 않는다.</p>
{group_table(main, "by_model", models, models)}
<h2>출처 등급별 차이(%p, 괄호는 짝의 수)</h2>
<p class="note">기술용이며 판정에는 쓰지 않는다.</p>
{group_table(main, "by_provenance", tiers, [TIERS[t] for t in tiers])}
<h2>짝 없음과 제외 목록</h2>
{lists(main, lambda items: split_scripted(items)[0])}
<h2 id="scripted">scripted model: LLM 결과 아님</h2>
<p class="note">H5 는 결과가 설계로 정해지는 동작 확인이며 p 값이 없다. scripted 결과는 LLM 결과와 합치지 않는다.</p>
{scripted}
<h3>scripted 줄의 짝 없음·제외</h3>
{lists(cs, lambda items: split_scripted(items)[1])}
</body></html>
"""


def main(argv=None):
    ap = argparse.ArgumentParser(prog="make_report")
    ap.add_argument("input", type=Path, help="eval_p1 의 --out 폴더")
    ap.add_argument("--out", type=Path, default=ROOT / "report" / "index.html")
    args = ap.parse_args(argv)
    folder = args.input.resolve()
    out = json.loads((folder / "p1.json").read_text(encoding="utf-8"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(out, folder.name), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
