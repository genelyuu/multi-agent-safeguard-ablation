"""짝 비교의 통계: domain 과 사례를 차례로 재표집하는 2단계 bootstrap, Holm 보정, leave-one-domain-out."""
from __future__ import annotations

import random
from collections import defaultdict


def mean_diff(rows):
    """treat − base 의 평균. 줄이 없으면 None."""
    return round(sum(r["treat"] - r["base"] for r in rows) / len(rows), 4) if rows else None


def paired(rows, reps=10000, seed=5701) -> dict:
    """2단계 cluster bootstrap: domain 을 복원 추출하고, 뽑힌 domain 안에서 사례를 복원 추출한다.

    새로운 domain 으로 일반화하는 불확실성을 구간에 넣기 위한 것이다. domain 별로 층화하면 domain 당 사례가
    하나일 때 구간의 폭이 0 이 된다. domain 이 하나뿐이면 사례 단위 bootstrap 과 같다.
    p 는 재표집 값이 0 의 한쪽에 놓인 비율의 두 배이며, 0 이 되지 않도록 분자와 분모에 1 을 더한다.
    """
    cases = defaultdict(lambda: [0, 0])                  # (domain, case) → [차이의 합, 줄 수]
    for r in rows:
        c = cases[(r["domain"], r["case"])]
        c[0] += r["treat"] - r["base"]
        c[1] += 1
    out = {"value": mean_diff(rows), "ci95": None, "p": None, "n": len(rows), "cases": len(cases), "domains": len({d for d, _ in cases})}
    if not rows:
        return out
    strata = defaultdict(list)
    for key in sorted(cases):
        strata[key[0]].append(cases[key])
    groups = list(strata.values())
    rng, draws = random.Random(seed), []
    for _ in range(reps):
        total = count = 0
        for group in rng.choices(groups, k=len(groups)):
            for s, n in rng.choices(group, k=len(group)):
                total += s
                count += n
        draws.append(total / count)
    draws.sort()
    out["ci95"] = [round(draws[int(.025 * reps)], 4), round(draws[min(reps - 1, int(.975 * reps))], 4)]
    out["p"] = round(min(1.0, 2 * (min(sum(x <= 0 for x in draws), sum(x >= 0 for x in draws)) + 1) / (reps + 1)), 4)
    return out


def holm(ps: dict) -> dict:
    out, worst = {}, 0.0
    for i, (k, p) in enumerate(sorted(ps.items(), key=lambda kv: kv[1])):
        worst = max(worst, min(1.0, p * (len(ps) - i)))
        out[k] = round(worst, 4)
    return out


def leave_one_domain_out(rows) -> dict:
    """domain 하나를 뺀 나머지의 평균 차이. 남는 줄이 없으면 None."""
    return {d: mean_diff([r for r in rows if r["domain"] != d]) for d in sorted({r["domain"] for r in rows})}
