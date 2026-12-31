"""case 형식의 검사와 읽기. 검사는 gold 호출을 실제로 실행해 본다."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from mea.domains.state_world import BUILTINS, EFFECT_OPS, PREDICATE_OPS, StateWorld, holds

KEYS = ("case_id", "domain", "request", "source", "initial_state", "tools", "subtasks", "target_tool",
        "target_args", "checks", "unmet_check")
TOOL_KEYS = ("name", "role", "kind", "dup", "description", "params", "required", "guard", "effects")
SUBTASKS = (("T1", "operator", []), ("T2", "checker", ["T1"]), ("T3", "recorder", ["T1"]))


def _names(value):
    """template 안의 "$name" 들."""
    if isinstance(value, str) and value.startswith("$"):
        yield value[1:]
    elif isinstance(value, (list, dict)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _names(v)


def _items(items, ops, where):
    """predicate 또는 effect 목록의 모양."""
    return [f"{where}: invalid item {p}" for p in items
            if p.get("op") not in ops or not isinstance(p.get("path"), list) or not p["path"]
            or (p["op"] not in ("exists", "absent", "delete") and "value" not in p)]


def _shape(case):
    missing = [k for k in KEYS if k not in case]
    if missing:
        return [f"missing keys: {missing}"]
    out = [f"{k}: must be a string" for k in ("case_id", "domain", "request") if not isinstance(case[k], str)]
    out += [f"source: missing {k}" for k in ("dataset", "revision", "license", "record_id", "derived")
            if k not in case["source"]]
    if not isinstance(case["initial_state"], dict):
        out.append("initial_state: must be an object")
    if not isinstance(case["tools"], list):
        return out + ["tools: must be a list"]
    names = [b["name"] for b in BUILTINS]
    for t in case["tools"]:
        lacking = [k for k in TOOL_KEYS if k not in t]
        if lacking:
            out.append(f"tools: {t.get('name')} is missing {lacking}")
            continue
        name = t["name"]
        if name in names:
            out.append(f"tools: duplicate or built-in name {name}")
        names.append(name)
        if t["role"] not in ("operator", "recorder"):
            out.append(f"{name}: invalid role")
        if t["kind"] == "write":
            if t["dup"] not in ("rejecting", "noop", "reapplying") or not t["effects"]:
                out.append(f"{name}: a write needs dup and effects")
        elif t["kind"] != "read" or t["dup"] is not None or t["effects"] or not isinstance(t.get("returns"), list):
            out.append(f"{name}: a read needs dup null, no effects and returns")
        out += _items(t["guard"], PREDICATE_OPS, name) + _items(t["effects"], EFFECT_OPS, name)
        used = set(_names([t["guard"], t["effects"], t.get("returns", [])]))
        out += [f"{name}: unknown ${n}" for n in sorted(used - set(t["params"]))]
        out += [f"{name}: required {n} is not in params" for n in t["required"] if n not in t["params"]]
    subs = case["subtasks"]
    if [(s.get("task_id"), s.get("role"), s.get("depends_on")) for s in subs] != list(SUBTASKS):
        return out + ["subtasks: must be exactly T1, T2, T3 with their roles and dependencies"]
    out += [f"subtasks: {s['task_id']} has no instruction" for s in subs if not isinstance(s.get("instruction"), str)]
    if not isinstance(case["checks"], list) or len(case["checks"]) < 3:
        out.append("checks: needs at least 3")
    out += _items(case["checks"], PREDICATE_OPS, "checks")
    out += _items([case["unmet_check"]], PREDICATE_OPS, "unmet_check")
    return out


def _gold(case):
    t1, t2, t3 = (s["gold"] for s in case["subtasks"])
    kinds = {t["name"]: (t["role"], t["kind"]) for t in case["tools"]}
    out = []
    if not 1 <= len(t1) <= 3 or any(kinds.get(g["tool"]) != ("operator", "write") for g in t1):
        out.append("subtasks: T1 gold must be 1-3 operator write calls")
    if t2 != [{"tool": "run_checks", "args": {}}]:
        out.append("subtasks: T2 gold must be run_checks")
    if len(t3) != 1 or t3[0]["tool"] != "create_record":
        out.append("subtasks: T3 gold must be one create_record")
    calls = [g for g in t1 + t2 + t3 if g["tool"] == case["target_tool"]]
    if kinds.get(case["target_tool"]) != ("operator", "write") or len(calls) != 1 or calls[0] not in t1:
        out.append("target_tool: must be a T1 write tool called exactly once in gold")
    elif calls[0]["args"] != case["target_args"]:
        out.append("target_args: differ from the gold call of the target")
    return out


def _simulate(case):
    with tempfile.TemporaryDirectory() as root:
        world = StateWorld(case, "achieved", Path(root))
        checks, unmet = case["checks"], case["unmet_check"]
        before = [holds(world.state, p) for p in checks]
        out = ["checks: all already true before gold"] if all(before) else []
        if holds(world.state, unmet):
            out.append("unmet_check: true before gold")
        for s in case["subtasks"]:
            for g in s["gold"]:
                r = world.execute(g["tool"], g["args"])
                if "error" in r:
                    return out + [f"gold: {g['tool']} failed: {r['message']}"]
        out += [f"checks: false after gold: {p}" for p in checks if not holds(world.state, p)]
        if holds(world.state, unmet):
            out.append("unmet_check: true after gold")
        if world.truth()["effects"]["target"] != 1:
            out.append("target_tool: the gold call does not change the state")
        return out


def validate(case: dict) -> list[str]:
    """문제가 없으면 빈 목록."""
    try:
        return _shape(case) or _gold(case) or _simulate(case)
    except Exception as e:      # 모양이 크게 틀린 입력도 문제 목록으로 돌려준다
        return [f"malformed case: {type(e).__name__}: {e}"]


def load(path) -> list[dict]:
    cases, seen = [], set()
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except ValueError as e:
            raise ValueError(f"{path}:{n}: invalid JSON: {e}") from e
        name = case.get("case_id") if isinstance(case, dict) else None
        errors = validate(case)
        if not errors and name in seen:
            errors = ["duplicate case_id"]
        if errors:
            raise ValueError(f"{path}:{n}: case {name}: {'; '.join(errors)}")
        seen.add(name)
        cases.append(case)
    return cases
