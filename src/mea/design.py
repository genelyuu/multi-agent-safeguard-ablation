"""등록 판정에 쓸 비교와 LLM 예산 계산(docs/PLAN.md 5·6장). LLM 을 부르지 않는다.

실행: PYTHONPATH=src .venv/bin/python -m mea.design
"""
from __future__ import annotations

from dataclasses import dataclass

from . import baselines as b
from .contracts import NOOP, REAPPLYING, REJECTING
from .faults import Fault

MODELS = 4
HOURS_PER_PHASE = 10
# 선행 연구(τ²-bench, 같은 LLM 4종)의 meta.json 합계: 호출 6,252회, 28,431초, trial 3,040건.
# prompt 길이와 agent 수가 달라 그대로 옮길 수 없다. dev pilot 의 측정값으로 교체한다.
SECONDS_PER_CALL = 28431 / 6252
CALLS_PER_TRIAL = (2.1, 3.0, 4.0)     # 선행 연구의 값, 중간 가정, 보수적 가정


@dataclass(frozen=True)
class Contrast:
    id: str
    rq: str
    base: b.Arm
    treat: b.Arm
    faults: tuple
    outcome: str
    llm: bool = True      # False: 두 arm 모두 LLM 이 장애를 보지 못해 결과가 설계로 정해진다. scripted model 로 확인한다
    dup: tuple = (REJECTING, NOOP, REAPPLYING)   # 비교가 성립하는 중복 방어 유형. 반복해도 효과가 늘지 않는 tool 에서는 중복을 잴 수 없다


T, P = "transient", "persistent"
EFFECT_TOOL = "$effect"                # 사례마다 case["target_tool"] 로 바꾼다(schedule.resolve). 중복 방어 유형은 사례의 속성이다
_drop, _lost, _lost_p, _drop_p = (Fault("M4", T, target=EFFECT_TOOL), Fault("M6", T, target=EFFECT_TOOL),
                                  Fault("M6", P, target=EFFECT_TOOL), Fault("M4", P, target=EFFECT_TOOL))
_partial = Fault("M5", P, cause="process", target="run_checks")   # 일시 중단은 B3 이상의 재시도가 항상 해결하므로 지속 장애로 둔다
_stale = Fault("M7", T, cause="evidence", target="T2", variant="stale")
_lag = Fault("M6", P, target=EFFECT_TOOL, receipt="lagging")

CONTRASTS = (
    Contrast("H1", "RQ3", b.B0, b.B1, (_drop, _lost), "정상 종결"),
    Contrast("H2", "RQ2", b.B0, b.B2, (Fault("M1", T, target="T1"), Fault("M2", T, target="T1"), Fault("M8", T, target="T1")), "위임 정확(누락·중복 없음)"),
    Contrast("H3", "RQ3", b.B2, b.X_KEY, (_lost,), "효과 정확히 한 번", dup=(REAPPLYING,)),
    Contrast("H4", "RQ3", b.X_KEY, b.X_KR, (_drop, _lost), "정상 종결"),
    Contrast("H5", "RQ3", b.X_RETRY, b.X_KR, (_lost,), "중복 효과", llm=False, dup=(REAPPLYING,)),
    Contrast("H6", "RQ3", b.X_KR, b.B3, (_lost_p, _drop_p), "보고 정확"),
    Contrast("H7", "RQ4", b.B3, b.B4_NOGATE, (_partial, _stale), "허위 성공"),
    Contrast("H8", "RQ4", b.B4_NOGATE, b.B4, (Fault("M10a", T, target="T3"),), "조기 종료"),
    Contrast("H9", "RQ4", b.B4, b.B6, (_partial, _stale, _lag), "보고 적절(확인 불가는 UNKNOWN 인정)"),
)

# 이전 초안의 완전 교차: 장애 38칸 × 목표 조건 2 × (핵심 arm 6 × LLM 4 + 보조 arm 4 × LLM 2)
FULL_FACTORIAL = 38 * 2 * (6 * 4 + 4 * 2)


def cells() -> set:
    """LLM 을 부르는 등록 비교에 필요한 (장애, arm). 여러 비교가 함께 쓰는 칸은 한 번만 실행한다."""
    return {(f.id, a.name) for c in CONTRASTS if c.llm for f in c.faults for a in (c.base, c.treat)}


def hours(trials: float, calls_per_trial: float) -> float:
    return trials * calls_per_trial * SECONDS_PER_CALL / 3600


def budget() -> list:
    """(설계, 과제당 trial, trial당 호출, 과제당 시간, 예산 안의 과제 수)"""
    rows = []
    for name, per_task in (("이전 초안(완전 교차)", FULL_FACTORIAL), ("개선안(등록 비교만)", len(cells()) * MODELS)):
        for c in CALLS_PER_TRIAL:
            h = hours(per_task, c)
            rows.append((name, per_task, c, h, int(HOURS_PER_PHASE / h)))
    return rows


if __name__ == "__main__":
    print("| 설계 | 과제당 trial | trial당 LLM 호출(가정) | 과제당 시간 | 10시간에 가능한 과제 |\n|---|---:|---:|---:|---:|")
    for n, t, c, h, k in budget():
        print(f"| {n} | {t:,} | {c:.1f} | {h:.2f}h | {k} |")
