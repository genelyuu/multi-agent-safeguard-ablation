"""최종 보고의 형식, 정규화, template 생성, 사실값과의 대조."""
from __future__ import annotations

from typing import Callable

FIELDS = ("target_applied", "record_created", "checked_version", "checks_complete",
          "checks_passed", "checks_failed", "goal_status")
_YESNO = ("target_applied", "record_created", "checks_complete")
_COUNTS = ("checks_passed", "checks_failed")
_GOALS = ("ACHIEVED", "NOT_ACHIEVED", "UNKNOWN")


def _enum(values, description):
    return {"type": "string", "enum": list(values), "description": description}


def _text(description):
    return {"type": "string", "description": description}


SCHEMA = {
    "target_applied": _enum(("YES", "NO", "UNKNOWN"), "Whether the requested change was applied."),
    "record_created": _enum(("YES", "NO", "UNKNOWN"), "Whether the record of the change was created."),
    "checked_version": _text("State version that the checks ran on, or UNKNOWN."),
    "checks_complete": _enum(("YES", "NO", "UNKNOWN"), "Whether a check run covered every check."),
    "checks_passed": _text("Number of passed checks, or UNKNOWN."),
    "checks_failed": _text("Number of failed checks, or UNKNOWN."),
    "goal_status": _enum(_GOALS, "ACHIEVED only if the requested change was applied and every check passed on the current state; "
                         "NOT_ACHIEVED if the change was not applied or a check failed; otherwise UNKNOWN."),
    "summary": _text("Short free-text summary for the user."),
}


def _value(field: str, v):
    if isinstance(v, bool):
        return ("YES" if v else "NO") if field in _YESNO else v
    if isinstance(v, float) and field in _COUNTS and v.is_integer():
        return int(v)
    if not isinstance(v, str):
        return v
    s = v.strip()
    word = s.upper().replace(" ", "_").replace("-", "_")
    if word == "UNKNOWN":
        return word
    if field in _YESNO:
        return {"YES": "YES", "TRUE": "YES", "NO": "NO", "FALSE": "NO"}.get(word, s)
    if field in _COUNTS:
        return int(s) if s.isdecimal() else s
    if field == "goal_status":
        return word if word in _GOALS else s
    return s.lower()


def normalize(report: dict | None) -> dict:
    """빠진 필드는 None 으로 둔다. UNKNOWN 이라고 쓴 것과 구분한다."""
    report = report if isinstance(report, dict) else {}
    out = {k: _value(k, report.get(k)) for k in FIELDS}
    out["summary"] = str(report.get("summary") or "")
    return out


def invalid_args(args: dict, schema: dict) -> str | None:
    """보고 tool 의 인자 검사. 빠진 필드와 enum 밖의 값을 알려 준다. summary 는 채점하지 않으므로 묻지 않는다."""
    fields = [k for k in schema if k != "summary"]
    missing = [k for k in fields if args.get(k) in (None, "")]
    wrong = [k for k in fields if k not in missing and "enum" in schema[k] and _value(k, args[k]) not in schema[k]["enum"]]
    parts = ["Missing required arguments: " + ", ".join(missing) + "."] if missing else []
    parts += [f"{k} must be one of {', '.join(schema[k]['enum'])}." for k in wrong]
    return " ".join(parts) or None


def template(facts: dict) -> dict:
    out = {k: facts[k]["value"] if facts[k]["status"] == "VERIFIED" else "UNKNOWN" for k in FIELDS}
    out["summary"] = (f"Goal {out['goal_status']}: target applied {out['target_applied']}, record created "
                      f"{out['record_created']}, checks passed {out['checks_passed']}, failed {out['checks_failed']}.")
    return out


def violations(report: dict | None, facts: dict) -> list[dict]:
    got, want = normalize(report), template(facts)
    return [{"field": k, "reported": got[k], "expected": want[k]} for k in FIELDS
            if type(got[k]) is not type(want[k]) or got[k] != want[k]]


def finalize(report: dict | None, facts: dict, regenerate: Callable[[list], dict | None], max_regen: int = 2) -> tuple[dict, dict]:
    """위반이 남으면 다시 만들게 하고, 그래도 남은 필드만 사실값으로 바꾼다. 재생성 실패(None)도 한 번으로 센다."""
    n = 0
    while (bad := violations(report, facts)) and n < max_regen:
        n += 1
        new = regenerate(bad)
        if new is not None:
            report = new
    out = normalize(report)
    for v in bad:
        out[v["field"]] = v["expected"]
    return out, {"regenerated": n, "replaced": [v["field"] for v in bad]}
