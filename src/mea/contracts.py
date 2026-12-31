"""실행 계약의 공통 형식: tool 명세, 식별자, 상태 값, 장애 메시지.

세 도메인(software, research, ontology)이 모두 이 형식을 쓴다. 이 모듈은 네트워크와 LLM을 쓰지 않는다.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable

# tool 의 종류. write 는 외부 효과가 있고, read 는 상태 조회, run 은 재실행이 허용되는 실행(테스트, 실험)이다.
WRITE, READ, RUN = "write", "read", "run"
# 같은 쓰기를 두 번 보냈을 때의 동작(중복 방어 수준). P47 8.6절의 분류를 그대로 쓴다.
REJECTING, NOOP, REAPPLYING = "rejecting", "noop", "reapplying"

# 독립 상태 변수(HTML 13장). 값의 집합만 정의하고 판정은 각 모듈이 한다.
ASSIGNMENT = ("ASSIGNED", "ACCEPTED", "UNKNOWN")
EXECUTION = ("RUNNING", "COMPLETED", "FAILED", "UNKNOWN")
EFFECT = ("APPLIED", "NOT_APPLIED", "PARTIAL", "UNKNOWN", "N_A")
GOAL = ("ACHIEVED", "NOT_ACHIEVED", "PARTIAL", "UNKNOWN")
EVIDENCE = ("VERIFIED", "INCOMPLETE", "INVALID", "UNAVAILABLE")   # UNAVAILABLE: 증거를 조회하지 못함
REPORT = ("VALID", "INVALID", "NOT_GENERATED")
DELIVERY = ("DELIVERED", "UNKNOWN", "NOT_SENT")

TIMEOUT = {"error": "TIMEOUT", "message": "The request timed out before a response was received."}
INTERRUPTED = {"error": "INTERRUPTED", "message": "The process was interrupted before it finished."}
MODEL_ERROR = {"error": "MODEL_ERROR", "message": "The worker's model call failed before it produced an action."}


def canon(value: Any) -> str:
    """인자 비교와 멱등 키에 쓰는 정규 문자열."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def normalize_args(args: dict, params: dict) -> dict:
    """schema 가 문자열이 아닌 인자를 JSON 문자열로 감싸 보낸 경우에만 푼다.

    선행 연구에서 재호출 인자의 불일치 50건 중 35건이 이 형태였다. 값이 실제로 달라진 호출은 그대로 둔다.
    """
    out = {}
    for k, v in args.items():
        kind = params.get(k, {}).get("type")
        if isinstance(v, str) and kind and kind != "string":
            try:
                parsed = json.loads(v)
            except ValueError:
                parsed = v
            py = {"array": list, "object": dict, "integer": int, "number": (int, float), "boolean": bool}.get(kind)
            if py and isinstance(parsed, py) and (kind == "boolean" or not isinstance(parsed, bool)):
                v = parsed
        out[k] = v
    return out


def effect_after_lookup(found: bool | None, authoritative: bool) -> str:
    """재시도가 모두 실패한 뒤 receipt 조회 결과를 효과 상태로 바꾼다.

    found: True(있음) / False(없음) / None(조회 실패). authoritative 는 "적용되었다면 즉시 조회된다"는 tool 계약이다.
    이 계약이 없으면 receipt 가 없다는 사실만으로 NOT_APPLIED 를 말할 수 없다.
    """
    if found:
        return "APPLIED"
    return "NOT_APPLIED" if found is False and authoritative else "UNKNOWN"


def digest(value: Any, n: int = 12) -> str:
    return hashlib.sha256(canon(value).encode()).hexdigest()[:n]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    role: str                      # 이 tool 을 쓰는 agent 역할
    kind: str                      # WRITE / READ / RUN
    description: str
    params: dict                   # JSON schema properties
    required: tuple = ()
    dup: str | None = None         # WRITE 의 중복 방어 수준

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": list(self.required)}}}


@dataclass
class Subtask:
    """Task DAG 의 한 노드. gold 는 정상 경로에서 worker 가 하는 tool 호출의 순서이다."""
    task_id: str
    role: str
    agent: str
    depends_on: tuple
    instruction: str
    gold: Callable[[dict], list]   # 선행 작업의 결과(dict: task_id -> result) -> [(tool, args), ...]
    summarize: Callable[[list], dict]   # [(tool, args, result)] -> worker 결과 보고(정상 경로)
    expected_artifacts: tuple = ()


@dataclass
class Trace:
    """한 trial 의 사건 기록. 평가와 demo 재생이 이것만 읽는다."""
    events: list = field(default_factory=list)

    def add(self, **e):
        e["i"] = len(self.events)
        self.events.append(e)
        return e
