"""등록 비교(design.CONTRASTS)를 trial record 에서 계산한다.

실행: PYTHONPATH=src .venv/bin/python -m mea.eval_p1 <jsonl...> --out DIR [--plan-cases 48]
--plan-cases 를 주면 등록한 eval 사례와 대조하여 빠진 trial 을 세고, 등록하지 않은 trial 이 있으면 멈춘다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import cases as case_files
from . import design, llm, schedule, stats
from .metrics import OUTCOME, score

SCRIPTED = "scripted"
PROVENANCE = json.loads((Path(__file__).resolve().parents[2] / "data/provenance.json").read_text())   # domain → 자료의 출처 등급
# 판정 규칙(docs/PLAN_P1.md 7장)
DELTA = 0.10                   # 의미 있는 최소 효과
MAX_LOST = 0.05                # 짝 없음과 누락의 허용 비율
SIGN = {"H5": -1, "H7": -1, "H8": -1}      # 가설이 감소를 예상하는 비교. 나머지는 증가


def verdict(id_: str, r: dict) -> str:
    """합친 값 하나에 대한 판정. r 은 value, ci95, p_holm, n, unpaired, planned, llm_result 를 가진다."""
    if not next(c for c in design.CONTRASTS if c.id == id_).llm:
        return "자료 없음" if not r["n"] else "확인" if r["all_equal"] == SIGN[id_] else "예외 있음"
    if not r["llm_result"]:
        return "LLM 결과 아님" if r["n"] else "자료 없음"
    if r["planned"] is None:
        return "판정 안 함(계획과 대조하지 않음)"
    if (r["planned"] - r["n"] - r["excluded"]) / r["planned"] > MAX_LOST:
        return "판단 불가(자료 부족)"
    if not r["n"]:
        return "판단 불가(자료 부족)"
    sign = SIGN.get(id_, 1)
    d, (low, high) = sign * r["value"], sorted(sign * x for x in r["ci95"])
    sure = r["p_holm"] < 0.05
    if high < 0 and sure:
        return "반대 방향"
    if low > 0 and sure and d >= DELTA:
        return "지지"
    if high < DELTA:
        return "지지 안 됨"
    return "판단 불가(정밀도 부족)"


def _dup(cases, case_id):
    case = next(c for c in cases if c["case_id"] == case_id)
    return next(t["dup"] for t in case["tools"] if t["name"] == case["target_tool"])


def _group(rows, key):
    return {g: {"value": stats.mean_diff(x), "n": len(x)}
            for g in sorted({r[key] for r in rows}) for x in [[r for r in rows if r[key] == g]]}


def _pairs(c, table):
    """(사례, 장애, model) 이 같은 두 arm 의 trial 을 짝짓는다. 점수가 None 인 짝은 따로 센다."""
    faults = {f.id for f in c.faults}
    units = sorted({(k[0], k[1], k[3]) for k in table if k[1] in faults and k[2] in (c.base.name, c.treat.name)
                    and (c.llm or k[3] == SCRIPTED)})
    rows, unpaired, excluded = [], [], []
    for case, fault, model in units:
        got = [table.get((case, fault, arm.name, model)) for arm in (c.base, c.treat)]
        if next(g for g in got if g)[0]["dup"] not in c.dup:
            continue
        if None in got:
            unpaired.append([case, fault, model, (c.base if got[0] is None else c.treat).name])
            continue
        base, treat = (s[OUTCOME[c.outcome]] for _, s in got)
        if base is None or treat is None:
            excluded.append([case, fault, model])
            continue
        rows.append({"case": case, "domain": got[0][0]["domain"],
                     "provenance": PROVENANCE.get(got[0][0]["domain"], "unknown"), "dup": got[0][0]["dup"], "model": model, "fault": fault, "goal": got[0][0].get("goal", "unknown"),
                     "delivered": [bool(r["delivered"]) for r, _ in got],
                     "base": int(base), "treat": int(treat)})
    return rows, unpaired, excluded


def planned_keys(cases, models) -> set:
    """등록한 사례에서 실행해야 하는 모든 trial 의 key."""
    return {(c["case_id"], f.id, a.name, m) for m in models for c, f, a in schedule.jobs(cases, m == SCRIPTED)}


def evaluate(records, plan_cases=None) -> dict:
    """plan_cases 는 등록한 eval 사례의 목록이다. 주지 않으면 LLM 비교를 판정하지 않는다."""
    table = {}
    for r in records:
        key = tuple(r["key"])
        if key in table:
            raise ValueError(f"같은 key 의 record 가 두 번 있다: {key}")
        table[key] = (r, score(r))
    plan = None
    if plan_cases is not None:
        plan = planned_keys(plan_cases, (*llm.MODELS, SCRIPTED))
        extra = sorted(set(table) - plan)
        if extra:
            raise ValueError(f"등록하지 않은 trial 이 {len(extra)}건 있다: {extra[:3]}")
    out = {"cases": len({k[0] for k in table}), "domains": sorted({r["domain"] for r, _ in table.values()}),
           "models": sorted({k[3] for k in table}), "trials": len(table), "contrasts": {}}
    ps = {}
    for c in design.CONTRASTS:
        rows, unpaired, excluded = _pairs(c, table)
        # scripted 는 LLM 결과와 합치지 않는다. LLM 짝이 없을 때만 scripted 로 계산한다
        real = [r for r in rows if r["model"] != SCRIPTED]
        pooled = real or rows
        result = stats.paired(pooled) | {
            "rq": c.rq, "base": c.base.name, "treat": c.treat.name, "outcome": c.outcome, "llm_result": bool(real),
            "p_holm": None, "verdict": None,
            "planned": None if plan is None else sum(
                k[1] in {f.id for f in c.faults} and k[2] == c.treat.name and k[3] != SCRIPTED
                and _dup(plan_cases, k[0]) in c.dup for k in plan) if c.llm else None,
            "all_equal": next(iter({r["treat"] - r["base"] for r in pooled})) if len({r["treat"] - r["base"] for r in pooled}) == 1 else None,
            "delivered": {a.name: round(sum(r["delivered"][i] for r in pooled) / len(pooled), 4) if pooled else None
                          for i, a in enumerate((c.base, c.treat))},
            "by_fault": _group(pooled, "fault"), "by_goal": _group(pooled, "goal"),
            "by_domain": _group(pooled, "domain"), "by_dup": _group(pooled, "dup"),
            "by_provenance": _group(pooled, "provenance"), "by_model": _group(rows, "model"),
            "leave_one_domain_out": stats.leave_one_domain_out(pooled),
            "unpaired": len(unpaired), "unpaired_list": unpaired,
            "excluded": len(excluded), "excluded_list": excluded}
        out["contrasts"][c.id] = result
        if c.llm and real:
            ps[c.id] = result["p"]
    for id_, p in stats.holm(ps).items():
        out["contrasts"][id_]["p_holm"] = p
    for id_, r in out["contrasts"].items():
        r["verdict"] = verdict(id_, r)
    return out


def _num(x):
    return "-" if x is None else f"{x:+.4f}"


def markdown(out: dict) -> str:
    lines = [f"사례 {out['cases']}개, domain {len(out['domains'])}개, model {len(out['models'])}개"
             f" (trial {out['trials']}건).", "",
             f"- domain: {', '.join(out['domains'])}",
             "- model: " + ", ".join(f"{m}(LLM 결과 아님)" if m == SCRIPTED else m for m in out["models"]), "",
             "| 비교 | 방식 | 결과 지표 | 차이 | 95% CI | p(Holm) | 짝 | 짝 없음 | 제외 | 전달률(base → treat) | 자료 | 판정 |",
             "|---|---|---|---:|---|---:|---:|---:|---:|---|---|---|"]
    for id_, h in out["contrasts"].items():
        ci = "-" if h["ci95"] is None else f"[{_num(h['ci95'][0])}, {_num(h['ci95'][1])}]"
        holm = "-" if h["p_holm"] is None else f"{h['p_holm']:.4f}"
        sent = " → ".join("-" if x is None else f"{x:.0%}" for x in h["delivered"].values())
        source = "-" if not h["n"] else "LLM" if h["llm_result"] else "LLM 결과 아님"
        lines.append(f"| {id_} | {h['base']} → {h['treat']} | {h['outcome']} | {_num(h['value'])} | {ci} | {holm} "
                     f"| {h['n']} | {h['unpaired']} | {h['excluded']} | {sent} | {source} | {h['verdict']} |")
    for id_, h in out["contrasts"].items():
        if not h["by_model"] and not h["unpaired"] and not h["excluded"]:
            continue
        lines += ["", f"## {id_}", "", "| 구분 | 값 | 차이 | 짝 |", "|---|---|---:|---:|"]
        for label, key in (("domain", "by_domain"), ("장애", "by_fault"), ("목표 조건", "by_goal"), ("출처 등급", "by_provenance"), ("중복 방어", "by_dup"), ("model", "by_model")):
            for name, g in h[key].items():
                mark = " (LLM 결과 아님)" if name == SCRIPTED else ""
                lines.append(f"| {label} | {name}{mark} | {_num(g['value'])} | {g['n']} |")
        lines += [f"| 제외한 domain | {d} | {_num(v)} | |" for d, v in h["leave_one_domain_out"].items()]
        if h["unpaired"]:
            lines += ["", "짝 없는 trial(사례, 장애, model, 빠진 arm):", ""]
            lines += [f"- {', '.join(u)}" for u in h["unpaired_list"]]
        if h["excluded"]:
            lines += ["", "분모에 들지 않아 제외한 짝(사례, 장애, model):", ""]
            lines += [f"- {', '.join(u)}" for u in h["excluded_list"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mea.eval_p1")
    ap.add_argument("jsonl", nargs="+", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--plan-cases", type=int, help="등록한 eval 사례 수")
    ap.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[2] / "data/cases")
    args = ap.parse_args(argv)
    plan = None
    if args.plan_cases:
        every = [c for p in sorted(args.data.glob("*.jsonl")) for c in case_files.load(p)]
        plan = schedule.pick(schedule.split(every)["eval"], args.plan_cases)
    records = [json.loads(line) for p in args.jsonl for line in p.read_text().splitlines() if line.strip()]
    out = evaluate(records, plan)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "p1.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    (args.out / "p1.md").write_text(markdown(out))


if __name__ == "__main__":
    main()
