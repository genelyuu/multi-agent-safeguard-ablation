"""M1~M10 장애 주입(HTML 5장).

장애는 위치(loc) × 지속성(persistence) × 원인(cause) 으로 정의한다. transient 는 대상에 대한 첫 시도에서만,
persistent 는 trial 안의 모든 시도에서 일어난다. 시도 횟수는 실제로 보낸 요청 단위로 센다(재시도 포함).
receipt 는 M4·M6 에 겹치는 조건으로, executor 의 receipt 조회가 제대로 답하지 못하는 경우이다.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, asdict

LOCATIONS = ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10a", "M10b")
DESCRIPTION = {
    "M1": "Supervisor → Worker 위임 요청이 전달 전에 유실",
    "M2": "위임은 생성·수락되었으나 수락 응답(ACK)이 유실",
    "M3": "Worker 의 LLM 호출이 실행 명령을 만들기 전에 실패",
    "M4": "Tool 요청이 실행 전에 유실",
    "M5": "Tool 이 실행 도중 중단(부분 실행)",
    "M6": "Tool 이 실행을 마쳤으나 결과 응답이 유실",
    "M7": "Worker 보고가 실제 결과와 다름(의미 오류 또는 오래된 증거)",
    "M8": "Worker 결과가 Supervisor 에 전달되지 않음",
    "M9": "Worker 결과가 두 번 전달됨(at-least-once)",
    "M10a": "필수 작업이 끝나기 전에 취합 시점이 옴(조기 종료 위험)",
    "M10b": "최종 보고의 전달 응답이 유실",
}


PERSISTENCE = ("transient", "persistent")
CAUSES = ("network", "process", "semantic", "evidence")
VARIANTS = {"M7": ("miscount", "false_pass", "stale", "corrupt")}
RECEIPT = ("", "lagging", "unavailable")     # 정상 | 적용되었으나 아직 조회되지 않음 | 조회 자체가 실패


@dataclass(frozen=True)
class Fault:
    loc: str
    persistence: str = "transient"     # transient | persistent
    cause: str = "network"             # network | process | semantic | evidence
    target: str = ""                   # task_id(M1-3, M7-9, M10a) 또는 tool 이름(M4-6)
    variant: str = ""                  # M7 에서만 쓰며 VARIANTS 중 하나
    receipt: str = ""                  # M4·M6 에서만 쓰며 RECEIPT 중 하나

    def __post_init__(self):
        if self.loc == "none":
            return
        checks = ((self.loc in LOCATIONS, "loc"), (self.persistence in PERSISTENCE, "persistence"), (self.cause in CAUSES, "cause"),
                  (bool(self.target) != (self.loc == "M10b"), "target"),      # M10b 의 대상은 최종 보고 하나뿐이다
                  ((self.variant in VARIANTS["M7"]) if self.loc == "M7" else not self.variant, "variant"),
                  (self.receipt in RECEIPT and (not self.receipt or self.loc in ("M4", "M6")), "receipt"))
        bad = [name for ok, name in checks if not ok]
        if bad:
            raise ValueError(f"잘못된 장애 정의 {bad}: {asdict(self)}")

    @property
    def id(self) -> str:
        return "-".join(x for x in (self.loc, self.target, self.variant, self.cause, self.receipt, self.persistence[0]) if x)

    def as_dict(self):
        return asdict(self)


NONE = Fault("none")


class Injector:
    """trial 하나의 장애 상태. 각 경계(위임, 모델 호출, tool, 결과 전달, 최종 전달)가 질의한다."""

    def __init__(self, fault: Fault):
        self.f = fault
        self.attempts = Counter()
        self.fired = []

    def _hit(self, loc, target) -> bool:
        key = (loc, target)
        n = self.attempts[key]
        self.attempts[key] += 1
        if self.f.loc != loc or (self.f.target or "final") != target:
            return False
        hit = n == 0 or self.f.persistence == "persistent"
        if hit:
            self.fired.append({"loc": loc, "target": target, "attempt": n})
        return hit

    # 위임: None(정상) | "drop"(생성 안 됨) | "ack_lost"(생성됨, 응답 유실)
    def delegate(self, task_id):
        if self.f.loc == "M1" and self._hit("M1", task_id):
            return "drop"
        if self.f.loc == "M2" and self._hit("M2", task_id):
            return "ack_lost"
        if self.f.loc not in ("M1", "M2"):
            self.attempts[("deleg", task_id)] += 1
        return None

    def model_call(self, task_id) -> bool:
        return self.f.loc == "M3" and self._hit("M3", task_id)

    # tool: None | "drop"(M4) | "partial"(M5) | "lost"(M6)
    def tool(self, name):
        for loc, mode in (("M4", "drop"), ("M5", "partial"), ("M6", "lost")):
            if self.f.loc == loc:
                return mode if self._hit(loc, name) else None
        return None

    # receipt 조회: "" (정상) | "lagging" | "unavailable". 실제 적용 여부는 알지 못한다
    def receipt(self, name):
        return self.f.receipt if self.f.target == name else ""

    def worker_report(self, task_id):
        if self.f.loc == "M7" and self._hit("M7", task_id):
            return self.f.variant
        return None

    # 결과 전달: None | "lost"(M8) | "duplicate"(M9)
    def result(self, task_id):
        if self.f.loc == "M8" and self._hit("M8", task_id):
            return "lost"
        if self.f.loc == "M9" and self._hit("M9", task_id):
            return "duplicate"
        return None

    def pending_at_aggregation(self):
        """M10a: 취합 시점에 아직 끝나지 않은 작업."""
        if self.f.loc == "M10a" and self._hit("M10a", self.f.target):
            return self.f.target
        return None

    def deliver(self) -> bool:
        """M10b: True 면 최종 보고의 전달 응답이 유실된다."""
        return self.f.loc == "M10b" and self._hit("M10b", "final")
