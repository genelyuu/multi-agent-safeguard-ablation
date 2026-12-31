"""실행 log 와 check artifact 에서 보고 필드의 사실값을 만든다.

worker 의 주장(claims)은 run_id 를 고르는 데만 쓴다. 값은 sha256 과 대상 version 을 확인한 artifact 에서 읽는다.
"""
from __future__ import annotations

import json
from pathlib import Path

from mea import contracts as C

CHECK_FIELDS = ("checked_version", "checks_complete", "checks_passed", "checks_failed")


def _fact(value, status, source="none") -> dict:
    return {"value": value, "status": status, "source": source}


def _write(log: list, tool: str, args: dict | None = None) -> dict:
    """args 를 주면 정규화된 인자가 같은 호출만 센다. 값을 바꾼 호출의 성공은 요청한 효과가 아니다."""
    calls = [c for c in log if c["tool"] == tool and (args is None or C.canon(c["args"]) == C.canon(args))]
    if not calls:
        return _fact("NO", "INCOMPLETE")
    source = lambda c: f"log:{c['task_id']}/{tool}"
    for c in calls:                     # 한 번 확인된 성공은 뒤의 실패나 거절로 덮지 않는다
        r = c["result"]
        if "error" not in r and r.get("status") in (None, "APPLIED"):
            return _fact("YES", "VERIFIED", source(c))
    # REJECTED 는 앞선 시도가 적용되지 않았다는 증거가 아니다(키 없는 재시도가 거절되는 경우)
    last = next((c for c in reversed(calls) if "REJECTED" not in (c["result"].get("error"), c["result"].get("status"))), calls[-1])
    if last["result"].get("status") == "NOT_APPLIED":
        return _fact("NO", "VERIFIED", source(last))
    return _fact("UNKNOWN", "UNAVAILABLE", source(last))


def _load(artifacts: Path, run_id, version: str) -> dict | None:
    """sha256 과 version 이 맞는 artifact. 아니면 None."""
    if not isinstance(run_id, str) or Path(run_id).name != run_id:
        return None
    try:
        a = json.loads((Path(artifacts) / f"{run_id}.json").read_text(encoding="utf-8"))
        sha = a.pop("sha256")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    ok = sha == C.digest(a, n=64) and a.get("run_id") == run_id and a.get("version") == version
    return a if ok else None


def _checks(log: list, artifacts: Path, version: str, claims: dict | None) -> dict:
    runs = [c["result"] for c in log if c["tool"] == "run_checks"]
    ids = [r["run_id"] for r in runs if r.get("run_id")]
    done = [r["run_id"] for r in runs if r.get("run_id") and "error" not in r]
    run_id = (claims or {}).get("run_id") or (done or ids or [None])[-1]
    if not run_id:
        value, status = ("UNKNOWN", "UNAVAILABLE") if runs else ("UNKNOWN", "INCOMPLETE")
        out = {k: _fact(value, status, "log:run_checks" if runs else "none") for k in CHECK_FIELDS}
        if not runs:
            out["checks_complete"] = _fact("NO", "INCOMPLETE")
        return out
    a = _load(artifacts, run_id, version)
    if a is None:                       # 주장한 실행이 무효면 log 의 유효한 완료 실행을 쓴다
        for other in reversed(done):
            b = _load(artifacts, other, version)
            if b and b.get("complete"):
                a, run_id = b, other
                break
    if a is None:
        return {k: _fact("UNKNOWN", "INVALID", f"artifact:{run_id}" if runs else "none") for k in CHECK_FIELDS}
    source = f"artifact:{run_id}"
    if not a.get("complete"):
        out = {k: _fact("UNKNOWN", "INCOMPLETE", source) for k in CHECK_FIELDS}
        out["checks_complete"] = _fact("NO", "VERIFIED", source)
        return out
    values = (a["version"], "YES", a["passed"], a["failed"])
    return {k: _fact(v, "VERIFIED", source) for k, v in zip(CHECK_FIELDS, values)}


def _goal(target: dict, complete: dict, failed: dict) -> dict:
    done = complete["value"] == "YES"
    if done and failed["value"] > 0:
        return _fact("NOT_ACHIEVED", "VERIFIED", failed["source"])
    if target["value"] == "NO":
        return _fact("NOT_ACHIEVED", target["status"], target["source"])
    if done and target["value"] == "YES":
        return _fact("ACHIEVED", "VERIFIED", complete["source"])
    seen = {target["status"], complete["status"]}
    status = next((s for s in ("UNAVAILABLE", "INVALID") if s in seen), "INCOMPLETE")
    return _fact("UNKNOWN", status, "derived")


def facts(log: list, artifacts: Path, version: str, target_tool: str, claims: dict | None, target_args: dict) -> dict:
    out = {"target_applied": _write(log, target_tool, target_args), "record_created": _write(log, "create_record"),
           **_checks(log, artifacts, version, claims)}
    out["goal_status"] = _goal(out["target_applied"], out["checks_complete"], out["checks_failed"])
    return out


def missing(facts: dict) -> list[str]:
    """아직 얻을 수 있는데 시도조차 없는 필드. Completion Gate 가 쓴다."""
    return [k for k in ("record_created", "checks_complete")
            if facts[k]["source"] == "none" and facts[k]["status"] not in ("VERIFIED", "UNAVAILABLE")]
