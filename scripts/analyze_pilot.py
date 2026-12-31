"""dev pilot 원자료를 요약한다. 연구 결과가 아니라 PLAN_P1.md 를 정하기 위한 계산이다. LLM 을 부르지 않는다.

실행: .venv/bin/python scripts/analyze_pilot.py --pilot results/pilot/p1_dev --out DIR [--seconds-per-trial MODEL=SECONDS]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.dont_write_bytecode = True      # 실행 중인 pilot 의 src 에 아무것도 남기지 않는다
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mea import cases as case_io, design, eval_p1, llm, metrics, schedule  # noqa: E402
from mea.agents import prompts as P  # noqa: E402
from mea.runtime import reporting  # noqa: E402

CASE_COUNTS = (24, 48, 72, 96)
WORST_DISCORDANT = 0.5


# --- 읽기 (pilot 폴더에는 쓰지 않는다) ---

def read_jsonl(path: Path) -> list:
    """쓰는 중인 마지막 줄(개행 없음)은 버린다."""
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_bytes().split(b"\n")[:-1] if x.strip()]


def load_pilot(folder: Path) -> dict:
    """model -> {records, meta, cache_lines}"""
    names = {p.name.removesuffix(s) for s in (".meta.json", ".cache.jsonl", ".jsonl")
             for p in folder.glob("*" + s) if s != ".jsonl" or not p.name.endswith(".cache.jsonl")}
    out = {}
    for m in sorted(names):
        try:
            meta = json.loads((folder / f"{m}.meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):      # 없거나 쓰는 중
            meta = {}
        cache = folder / f"{m}.cache.jsonl"
        out[m] = {"records": read_jsonl(folder / f"{m}.jsonl"), "meta": meta,
                  "cache_lines": cache.read_bytes().count(b"\n") if cache.exists() else 0}
    return out


# --- 1. model 별 ---

def response_problems(rec: dict) -> Counter:
    """trace 에 남은 것만 센다. B6 의 재생성 응답은 trace 에 없다."""
    c = Counter()
    names = {t["function"]["name"] for t in P.SUPERVISOR_TOOLS} | {"report_result"}
    names |= {e["tool"] for e in rec["trace"] if e.get("kind") == "attempt"}
    for e in rec["trace"]:
        if e.get("kind") != "message":
            continue
        m = e["message"]
        if m["role"] == "assistant":
            calls = m.get("tool_calls") or []
            if not calls:
                _, how = llm.parse_calls(m, names)
                c["text_call" if how == "text" else "no_call"] += 1
            for call in calls:
                f = call.get("function", {})
                args = f.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = None
                if not isinstance(args, dict):
                    c["bad_arguments"] += 1
                elif e.get("agent") == "supervisor" and f.get("name") in (
                        "delegate", "get_task_status", "wait_result") and args.get("task_id") not in P.TASK_IDS:
                    c["bad_task_id"] += 1
        elif m["role"] == "user" and m.get("content", "").startswith("You have not sent your report yet"):
            c["nudge"] += 1
        elif m["role"] == "tool":
            try:
                result = json.loads(m["content"])
            except ValueError:
                continue
            if isinstance(result, dict) and result.get("error") == "REJECTED":
                c["rejected"] += 1
    return c


def report_state(rec: dict) -> str:
    report = rec.get("final_report")
    if report is None or not rec.get("delivered"):
        return "not_delivered"
    got = reporting.normalize(report)
    return "incomplete" if any(got[k] is None or got[k] == "" for k in reporting.FIELDS) else "ok"


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def model_summary(name, data, expected, override) -> dict:
    recs, meta = data["records"], data["meta"]
    n = len(recs)
    states = Counter(map(report_state, recs))
    problems = Counter()
    for r in recs:
        problems += response_problems(r)
    stats = meta.get("stats") or {}
    per_call = stats["seconds"] / stats["calls"] if stats.get("calls") else None
    seconds, source = override.get(name), "--seconds-per-trial" if name in override else None
    if seconds is None and per_call is not None and n and data["cache_lines"]:
        seconds = per_call * data["cache_lines"] / n
        source = "meta 의 호출당 시간 × (cache 줄 수 / trial 수)"
    return {"done": n, "expected": expected, "stop": dict(Counter(r["stop"] for r in recs)),
            "calls_per_trial": _mean(r["stats"]["calls"] for r in recs),
            "prompt_tokens_per_trial": _mean(r["stats"]["prompt_tokens"] for r in recs),
            "gen_tokens_per_trial": _mean(r["stats"]["gen_tokens"] for r in recs),
            "unique_calls": data["cache_lines"],
            "no_report_share": states["not_delivered"] / n if n else None,
            "incomplete_report_share": states["incomplete"] / n if n else None,
            "problems": dict(problems), "seconds_per_call": per_call,
            "seconds_per_trial": seconds, "seconds_source": source}


# --- 2. 비교 ---

def pair_table(records) -> dict:
    table = {}
    for r in records:
        key = tuple(r["key"])
        if key in table:
            raise ValueError(f"같은 key 의 record 가 두 번 있다: {key}")
        table[key] = (r, metrics.score(r))
    return table


def describe(rows, excluded, unpaired) -> dict:
    n = len(rows)
    return {"pairs": n, "unpaired": unpaired, "excluded": excluded,
            "excluded_share": excluded / (n + excluded) if n + excluded else None,
            "base": _mean(r["base"] for r in rows), "treat": _mean(r["treat"] for r in rows),
            "diff": _mean(r["treat"] - r["base"] for r in rows),
            "discordant_share": _mean(int(r["base"] != r["treat"]) for r in rows)}


def flag(by_model):
    bases = [g["base"] for g in by_model.values() if g["base"] is not None]
    if not bases or any(b not in (0, 1) for b in bases):
        return None
    return "floor" if not any(bases) else "ceiling" if all(bases) else "floor/ceiling"


def contrasts(records) -> tuple:
    table = pair_table(records)
    out, rows_by_id = {}, {}
    for c in design.CONTRASTS:
        if not c.llm:
            continue
        rows, unpaired, excluded = eval_p1._pairs(c, table)
        rows = [r for r in rows if r["model"] != eval_p1.SCRIPTED]
        models = sorted({r["model"] for r in rows} | {x[2] for x in excluded})
        by_model = {m: describe([r for r in rows if r["model"] == m], sum(x[2] == m for x in excluded),
                                sum(x[2] == m for x in unpaired)) for m in models}
        out[c.id] = describe(rows, len(excluded), len(unpaired)) | {
            "comparison": f"{c.base.name} → {c.treat.name}", "outcome": c.outcome,
            "by_model": by_model, "flag": flag(by_model)}
        rows_by_id[c.id] = rows
    return out, rows_by_id


# --- 3. 정밀도 ---

def simulate(rows, n_cases, n_domains=None, sims=2000, seed=5701):
    """평균 차이의 95% 구간 반폭. domain 을 복원 추출하고 그 안에서 사례를 복원 추출한다.

    n_domains 가 None 이면 사례마다 domain 을 새로 뽑는다(domain 효과가 없다고 보는 경우, 1/√N 으로 줄어든다).
    값을 주면 그 수의 domain 만 뽑아 사례를 나눠 담는다.
    """
    cells = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        c = cells[r["domain"]][r["case"]]
        c[0] += r["treat"] - r["base"]
        c[1] += 1
    if not cells or n_cases < 1:
        return None
    groups = [[v for _, v in sorted(cells[d].items())] for d in sorted(cells)]
    k = min(n_domains or n_cases, n_cases)
    sizes = [n_cases // k + (i < n_cases % k) for i in range(k)]
    rng, draws = random.Random(seed), []
    for _ in range(sims):
        total = count = 0
        for group, size in zip(rng.choices(groups, k=k), sizes):
            for s, n in rng.choices(group, k=size):
                total += s
                count += n
        draws.append(total / count)
    draws.sort()
    return (draws[int(.975 * sims) - 1] - draws[int(.025 * sims)]) / 2


def worst_half_width(n_cases):
    """불일치 비율 0.5, 평균 차이 0, 한 사례의 짝이 모두 같은 값이라는 가정(가장 넓은 쪽)."""
    return 1.96 * (WORST_DISCORDANT / n_cases) ** .5 if n_cases else None


def case_mix(all_cases) -> dict:
    """eval 분할의 대상 tool 중복 방어 유형. 비교별 사례 수와 trial 수가 여기에 달려 있다."""
    pool = schedule.split(all_cases)["eval"]
    dups = [(c["domain"], next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"])) for c in pool]
    per_case = _mean(len(schedule.jobs([c], False)) for c in pool)
    mix = {"trials_per_case_per_model": per_case, "contrasts": {}}
    for c in design.CONTRASTS:
        ok = [d for d, dup in dups if dup in c.dup]
        mix["contrasts"][c.id] = {"share": len(ok) / len(dups), "domains": len(set(ok))}
    mix["domains"] = len({d for d, _ in dups})
    return mix


def precision(rows_by_id, mix, sims=2000) -> dict:
    out = {}
    for id_, rows in rows_by_id.items():
        m = mix["contrasts"][id_]
        table = {}
        for n in CASE_COUNTS:
            k = round(n * m["share"])
            table[n] = {"cases": k, "case_level": simulate(rows, k, sims=sims),
                        "domain_level": simulate(rows, k, n_domains=m["domains"], sims=sims),
                        "conservative": worst_half_width(k)}
        out[id_] = {"pilot_cases": len({r["case"] for r in rows}), "pilot_domains": len({r["domain"] for r in rows}),
                    "no_variation": bool(rows) and len({r["treat"] - r["base"] for r in rows}) == 1,
                    "by_cases": table}
    return out


# --- 4. 규모 ---

def size(models, mix, names=llm.MODELS) -> dict:
    out = {}
    for n in CASE_COUNTS:
        per_model = round(n * mix["trials_per_case_per_model"])
        hours = {m: per_model * models[m]["seconds_per_trial"] / 3600
                 for m in names if models.get(m, {}).get("seconds_per_trial") is not None}
        out[n] = {"trials_per_model": per_model, "trials": per_model * len(names), "hours_by_model": hours,
                  "hours": sum(hours.values()) if len(hours) == len(names) else None,
                  "missing": [m for m in names if m not in hours]}
    return out


def analyze(pilot: dict, all_cases: list, override=None, sims=2000) -> dict:
    override = override or {}
    by_id = {c["case_id"]: c for c in all_cases}
    # meta 가 아직 없는 model 은 다른 model 과 같은 사례를 돌린다고 본다
    default = next((p["meta"]["case_ids"] for p in pilot.values() if p["meta"].get("case_ids")), None)

    def expected(ids):
        if not ids or any(i not in by_id for i in ids):
            return None
        return len(schedule.jobs([by_id[i] for i in ids], False))

    names = [*llm.MODELS, *sorted(set(pilot) - set(llm.MODELS))]
    empty = {"records": [], "meta": {}, "cache_lines": 0}
    models = {m: model_summary(m, pilot.get(m, empty),
                               expected(pilot.get(m, empty)["meta"].get("case_ids") or default), override)
              for m in names}
    table, rows = contrasts([r for p in pilot.values() for r in p["records"]])
    mix = case_mix(all_cases)
    return {"kind": "dev pilot (연구 결과 아님)", "models": models, "contrasts": table,
            "precision": precision(rows, mix, sims), "case_mix": mix, "size": size(models, mix)}


# --- 출력 ---

def _f(x, digits=2):
    return "-" if x is None else f"{x:.{digits}f}"


def _pct(x):
    return "-" if x is None else f"{100 * x:.1f}%"


def _pp(x):
    return "-" if x is None else f"±{100 * x:.1f}"


def _table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(map(str, r)) + " |" for r in rows), ""]


def markdown(out: dict) -> str:
    models = out["models"]
    lines = ["# P1 dev pilot 요약 (연구 결과 아님)", "",
             "dev 분할의 소수 사례를 돌린 점검용 실행이다. 가설 판정이나 LLM 비교에 쓰지 않고, `PLAN_P1.md`의 규모를 정하는 데만 쓴다.",
             "실행이 끝나지 않은 model 의 값은 실행 순서에 치우쳐 있다.", "", "## 1. model 별", ""]
    lines += _table(["model", "trial(완료/예정)", "stop", "호출/trial", "prompt token", "생성 token",
                     "보고 미전달", "보고 필드 누락", "초/호출", "초/trial"],
                    [[m, f"{v['done']}/{v['expected'] if v['expected'] is not None else '?'}",
                      ", ".join(f"{k} {n}" for k, n in sorted(v["stop"].items())) or "-", _f(v["calls_per_trial"]),
                      _f(v["prompt_tokens_per_trial"], 0), _f(v["gen_tokens_per_trial"], 0), _pct(v["no_report_share"]),
                      _pct(v["incomplete_report_share"]), _f(v["seconds_per_call"]),
                      _f(v["seconds_per_trial"]) if v["seconds_per_trial"] is not None else "기록 없음"]
                     for m, v in models.items()])
    lines += ["호출/trial 은 cache 에서 답한 호출을 포함한다. 초/trial 은 실제로 LLM 을 부른 시간만 센 값이다.", ""]
    lines += [f"- {m} 의 초/trial 출처: {v['seconds_source']}" for m, v in models.items() if v["seconds_source"]]
    over = [m for m, v in models.items() if (v["calls_per_trial"] or 0) > 4]
    if over:
        lines.append(f"- trial당 호출이 4회를 넘는 model: {', '.join(over)} (PLAN.md 6장의 중단 기준)")
    keys = [("no_call", "tool 호출 없는 응답"), ("text_call", "본문에 글로 쓴 호출"), ("nudge", "보고 재촉"),
            ("rejected", "REJECTED 결과"), ("bad_arguments", "인자 형식 오류"), ("bad_task_id", "잘못된 task_id")]
    lines += ["", "## tool 호출 이상 (건수)", ""]
    lines += _table(["model", *(k for _, k in keys)],
                    [[m, *(v["problems"].get(k, 0) for k, _ in keys)] for m, v in models.items() if v["done"]])
    lines += ["REJECTED 에는 모르는 tool 과 다른 역할의 tool 호출, world 가 거절한 인자가 섞여 있다. "
              "B6 의 보고 재생성 응답은 trace 에 없어 세지 않았다.", "", "## 2. 등록 비교 (LLM)", ""]
    rows = []
    for id_, c in out["contrasts"].items():
        for name, g in [("전체", c), *c["by_model"].items()]:
            rows.append([id_, c["comparison"], name, g["pairs"], g["unpaired"], _pct(g["base"]), _pct(g["treat"]),
                         "-" if g["diff"] is None else f"{100 * g['diff']:+.1f}%p", _pct(g["discordant_share"]),
                         _pct(g["excluded_share"])])
    lines += _table(["ID", "비교", "model", "짝", "짝 없음", "base", "treat", "차이", "불일치", "None 제외"], rows)
    for id_, c in out["contrasts"].items():
        if c["flag"]:
            lines.append(f"- {id_} ({c['outcome']}): 자료가 있는 model {len(c['by_model'])}개 모두 base 가 0 또는 1 이다 ({c['flag']}).")
    lines += ["", "## 3. 정밀도 어림: 95% 구간의 반폭 (%p)", "",
              "아주 거친 값이다. pilot 은 domain 당 사례가 하나라 domain 간 분산과 사례 간 분산을 가를 수 없다. 그래서 두 가지로 계산한다.",
              "`사례`는 domain 효과가 없다고 보고 사례 수만큼 다시 뽑은 값(좁은 쪽), `domain`은 분산이 모두 domain 사이에 있다고 본 값이다"
              "(domain 수를 넘는 사례는 구간을 줄이지 못한다). `보수`는 불일치 비율 0.5, 한 사례의 짝이 모두 같다는 가정이다.",
              "중복 방어 유형이 제한된 비교는 eval 분할에서의 비율만큼 사례가 적다.", ""]
    rows = []
    for id_, p in out["precision"].items():
        note = "변동 없음: 0 은 믿을 수 없다" if p["no_variation"] else ""
        for n, v in p["by_cases"].items():
            rows.append([id_, n, v["cases"], _pp(v["case_level"]), _pp(v["domain_level"]), _pp(v["conservative"]),
                         f"{p['pilot_cases']}/{p['pilot_domains']}", note])
    lines += _table(["ID", "사례 수", "쓸 수 있는 사례", "사례", "domain", "보수", "pilot 사례/domain", "비고"], rows)
    lines += ["## 4. 규모 (LLM 4종, 등록 비교만)", ""]
    lines += _table(["사례 수", "model 당 trial", "전체 trial", "시간", "시간을 모르는 model"],
                    [[n, v["trials_per_model"], v["trials"],
                      _f(v["hours"], 1) if v["hours"] is not None else
                      ("부분: " + ", ".join(f"{m} {h:.1f}h" for m, h in v["hours_by_model"].items()) if v["hours_by_model"] else "-"),
                      ", ".join(v["missing"]) or "-"] for n, v in out["size"].items()])
    lines += ["시간은 pilot 의 cache 적중 비율이 eval 에서도 같다고 가정한다. model 적재 시간은 따로 재지 않았다."]
    return "\n".join(lines) + "\n"


def _seconds(text):
    model, _, value = text.rpartition("=")
    if not model:
        raise argparse.ArgumentTypeError("MODEL=SECONDS 형식이어야 한다")
    return model, float(value)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "cases")
    ap.add_argument("--seconds-per-trial", type=_seconds, action="append", default=[], metavar="MODEL=SECONDS")
    args = ap.parse_args(argv)
    if args.out.resolve().is_relative_to((ROOT / "results" / "pilot").resolve()) or args.out.resolve() == args.pilot.resolve():
        raise SystemExit("results/pilot 에는 쓰지 않는다")
    every = [c for p in sorted(args.data.glob("*.jsonl")) for c in case_io.load(p)]
    out = analyze(load_pilot(args.pilot), every, dict(args.seconds_per_trial))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "pilot.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (args.out / "pilot.md").write_text(markdown(out), encoding="utf-8")


if __name__ == "__main__":
    main()
