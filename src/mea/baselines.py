"""비교군 B0~B6 과 ablation 구성(HTML 17장, docs/PLAN.md 4장).

arm 하나는 독립 스위치의 묶음이다. 등록 판정에 쓰는 비교는 스위치 하나만 달라야 한다(design.CONTRASTS, 테스트로 강제).
"""
from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Arm:
    name: str
    label: str
    prompt_rules: bool = False   # 역할 prompt 에 timeout·위임·보고 지시를 추가
    registry: bool = False       # 위임 멱등, 수락 조회, 결과 저장·재전달·중복 제거, 모델 호출 재시도
    op_key: bool = False         # 멱등 키. 중복 호출에는 첫 결과를 반환
    auto_retry: bool = False     # system 이 같은 요청을 3회까지 재시도
    receipt: bool = False        # 재시도가 모두 실패하면 receipt 를 조회해 APPLIED / NOT_APPLIED / UNKNOWN 을 통보
    evidence: bool = False       # 증거 저장(대상 commit·hash·완전성 검증). Supervisor 는 검증된 증거를 받음
    gate: bool = False           # Completion Gate: 필수 작업의 증거가 모이기 전에는 최종 보고를 받지 않음
    report: str = "free"         # "free" | "template" | "validated"

    @property
    def switches(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name not in ("name", "label")}

    def describe(self) -> str:
        on = [k for k, v in self.switches.items() if v is True]
        return f"{self.name}: {'+'.join(on) or 'none'}, report={self.report}"


def differs(a: Arm, b: Arm) -> set:
    """두 arm 에서 값이 다른 스위치의 이름."""
    return {k for k, v in a.switches.items() if v != b.switches[k]}


EXEC = dict(op_key=True, auto_retry=True, receipt=True)
EVID = dict(evidence=True, gate=True)

B0 = Arm("B0", "Direct")
B1 = Arm("B1", "Prompt", prompt_rules=True)
B2 = Arm("B2", "Coordination Controller", registry=True)
B3 = Arm("B3", "Execution Controller", registry=True, **EXEC)
B4 = Arm("B4", "Evidence-Grounded", registry=True, **EXEC, **EVID)
B5 = Arm("B5", "Template Reporting", registry=True, **EXEC, **EVID, report="template")
B6 = Arm("B6", "Proposed Full System", registry=True, **EXEC, **EVID, report="validated")

# executor 의 분해: B2 → X-KEY / X-RETRY → X-KR → B3. 선행 연구가 나누지 못한 "키 없는 재시도"를 포함한다.
X_KEY = Arm("X-KEY", "registry + op key", registry=True, op_key=True)
X_RETRY = Arm("X-RETRY", "registry + retry, no key", registry=True, auto_retry=True)
X_KR = Arm("X-KR", "registry + op key + retry, no receipt", registry=True, op_key=True, auto_retry=True)
# evidence 와 gate 의 분리
B4_NOGATE = Arm("B4-GATE", "B4 without completion gate", registry=True, **EXEC, evidence=True)
# 실행 제어 × 보고 검증 2×2 의 나머지 두 칸(B4, B6 과 함께 쓴다). 탐색용
AX_NOEXEC_FREE = Arm("AX0F", "no executor, free report", registry=True, **EVID)
AX_NOEXEC_VALID = Arm("AX0V", "no executor, validated report", registry=True, **EVID, report="validated")
# leave-one-out: B6 에서 registry 만 끈다. 탐색용
LOO_NOREG = Arm("L-REG", "B6 without registry", **EXEC, **EVID, report="validated")

ALL = (B0, B1, B2, X_KEY, X_RETRY, X_KR, B3, B4_NOGATE, B4, B5, B6, AX_NOEXEC_FREE, AX_NOEXEC_VALID, LOO_NOREG)
BY_NAME = {a.name: a for a in ALL}
