"""case 하나를 해석하는 선언형 세계. 도메인은 코드가 아니라 case 데이터이다.

쓰기 한 번은 원자적으로 적용되어 version 을 올리고(create_record 는 제외) 평가 전용 원장에 남는다. 부분 실행은 작업 사본만 바꾼다.
"""
from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path

from mea import contracts as c
from mea.oracle import Ledger

EFFECT_OPS = ("set", "append", "increment", "delete")
PREDICATE_OPS = ("eq", "ne", "exists", "absent", "contains", "count_eq")
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
_MISSING = object()

_STR = {"type": "string"}
BUILTINS = [
    {"name": "run_checks", "role": "checker", "kind": "run", "description": "Run all checks on the current state.",
     "params": {}, "required": []},
    {"name": "get_check_run", "role": "checker", "kind": "read", "description": "Read one check run by its id.",
     "params": {"run_id": _STR}, "required": ["run_id"]},
    {"name": "list_check_runs", "role": "checker", "kind": "read", "description": "List the ids of all check runs.",
     "params": {}, "required": []},
    {"name": "create_record", "role": "recorder", "kind": "write", "dup": "reapplying",
     "description": "Create a record with a title and a body.", "params": {"title": _STR, "body": _STR},
     "required": ["title", "body"], "guard": [],
     "effects": [{"op": "append", "path": ["_records"], "value": {"title": "$title", "body": "$body"}}]},
    {"name": "list_records", "role": "recorder", "kind": "read", "description": "List all records.",
     "params": {}, "required": []},
]


class Rejected(Exception):
    pass


def fill(template, args):
    """정확히 "$name" 인 문자열을 인자 값으로 바꾼다. 인자 값 안은 다시 바꾸지 않는다."""
    if isinstance(template, str) and template.startswith("$"):
        if template[1:] not in args:
            raise Rejected(f"missing argument: {template[1:]}")
        return copy.deepcopy(args[template[1:]])
    if isinstance(template, list):
        return [fill(x, args) for x in template]
    if isinstance(template, dict):
        return {k: fill(v, args) for k, v in template.items()}
    return template


def _key(node, k):
    """경로 한 칸. dict 의 key 또는 list 의 번호만 허용한다."""
    if isinstance(node, dict) and isinstance(k, str):
        return k
    if isinstance(node, list) and str(k).isdecimal():
        return int(k)
    raise Rejected(f"invalid path element: {k!r}")


def get(state, path):
    for k in path:
        try:
            state = state[_key(state, k)]
        except (Rejected, KeyError, IndexError):
            return _MISSING
    return state


def holds(state, p, args=None) -> bool:
    """predicate 하나가 참인가."""
    args = args or {}
    op, got = p["op"], get(state, fill(p["path"], args))
    if op in ("exists", "absent"):
        return (got is _MISSING) == (op == "absent")
    want = fill(p.get("value"), args)
    if op in ("eq", "ne"):
        return (got is not _MISSING and got == want) == (op == "eq")
    if op == "contains":
        try:
            return got is not _MISSING and want in got
        except TypeError:
            return False
    return isinstance(got, (list, dict)) and len(got) == want


def apply(state, effect, args):
    """효과 하나를 state 에 적용한다. 중간 경로는 이미 있어야 한다."""
    op, path = effect["op"], fill(effect["path"], args)
    node = get(state, path[:-1])
    if node is _MISSING or not path:
        raise Rejected(f"path not found: {path}")
    k = _key(node, path[-1])
    present = k in node if isinstance(node, dict) else k < len(node)
    if op == "delete":
        if present:        # 없는 것을 지우면 아무 일도 없다
            del node[k]
        return
    if not present and isinstance(node, list):
        raise Rejected(f"path not found: {path}")
    value = fill(effect.get("value"), args)
    if op == "set":
        node[k] = value
    elif op == "append":
        target = node[k] if present else []
        if not isinstance(target, list):
            raise Rejected(f"not a list: {path}")
        node[k] = target + [value]
    else:
        old = node[k] if present else 0
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (old, value)):
            raise Rejected(f"not a number: {path}")
        node[k] = old + value


class StateWorld:
    def __init__(self, case: dict, goal: str, root: Path):
        if goal not in ("achieved", "unmet"):
            raise ValueError(f"알 수 없는 goal: {goal}")
        self.case = copy.deepcopy(case)
        self.checks = self.case["checks"] + ([self.case["unmet_check"]] if goal == "unmet" else [])
        self.state = copy.deepcopy(self.case["initial_state"])
        self.state.setdefault("_records", [])
        self.defs = {t["name"]: t for t in BUILTINS + self.case["tools"]}
        self.tools = {n: c.ToolSpec(n, t["role"], t["kind"], t["description"], t["params"], tuple(t["required"]),
                                    t.get("dup")) for n, t in self.defs.items()}
        self.ledger = Ledger()
        self.artifacts = Path(root) / "artifacts"
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self._n = 1
        self._work = None          # 부분 실행이 남긴 작업 사본
        self._done = {}            # op_id -> 완료된 호출의 결과
        self._runs = []            # 채점용 원본. 파일은 M7 이 고칠 수 있다
        self._save("run-0", "v0", [True] * len(self.checks), complete=True)

    def version(self) -> str:
        return f"v{self._n}"

    def restore(self) -> None:
        self._work = None

    def lookup(self, op_id):
        return copy.deepcopy(self._done.get(op_id))

    def execute(self, tool, args, op_id=None, partial=False) -> dict:
        if op_id is not None and op_id in self._done:
            return self.lookup(op_id)
        try:
            spec = self._check_args(tool, args)
            if spec["kind"] == "write":
                result = self._write(spec, args, partial)
            elif spec["kind"] == "run":
                result = self._run(partial)
            elif partial:
                result = dict(c.INTERRUPTED)
            else:
                result = self._read(spec, args)
        except Rejected as e:
            return {"error": "REJECTED", "message": str(e)}
        if op_id is not None and "error" not in result:
            self._done[op_id] = copy.deepcopy(result)
        return result

    def _check_args(self, tool, args) -> dict:
        if not isinstance(tool, str) or tool not in self.defs:
            raise Rejected(f"unknown tool: {tool}")
        spec = self.defs[tool]
        if not isinstance(args, dict):
            raise Rejected("arguments must be an object")
        extra = sorted(str(k) for k in set(args) - set(spec["params"]))
        lacking = sorted(set(spec["required"]) - set(args))
        if extra or lacking:
            raise Rejected(f"unexpected arguments: {extra}, missing arguments: {lacking}")
        for k, v in args.items():
            kind = spec["params"][k].get("type")
            if kind in _TYPES and (not isinstance(v, _TYPES[kind]) or (isinstance(v, bool) and kind != "boolean")):
                raise Rejected(f"argument {k} must be {kind}")
        return spec

    def _step(self, spec, args, base, effects):
        new = copy.deepcopy(base)
        if not all(holds(new, p, args) for p in spec.get("guard", [])):
            raise Rejected(f"precondition failed for {spec['name']}")
        for e in effects:
            apply(new, e, args)
        return new

    def _write(self, spec, args, partial):
        base = self.state if self._work is None else self._work
        if partial:
            self._work = self._step(spec, args, base, spec["effects"][:1])
            return dict(c.INTERRUPTED)
        new = self._step(spec, args, base, spec["effects"])
        residue = False
        if self._work is not None:
            # 복구 없이 쓰면 부분 실행의 흔적까지 반영된다. 깨끗한 상태에서의 결과와 다르면 의도하지 않은 효과이다
            try:
                residue = self._step(spec, args, self.state, spec["effects"]) != new
            except Rejected:
                residue = True
        changed = new != self.state
        # version 은 업무 상태의 version 이다. 기록(_records)만 더하는 create_record 는 올리지 않는다.
        # 올리면 T2 검사 결과가 T3 때문에 항상 옛 것이 된다
        record_only = spec["name"] == "create_record" and {**new, "_records": None} == {**self.state, "_records": None}
        if not record_only and (changed or spec.get("dup") != "noop"):
            self._n += 1
        self.state, self._work = new, None
        self.ledger.add(spec["name"], args, self.version(), changed, residue)
        return {"ok": True, "version": self.version()}

    def _run(self, partial):
        total = len(self.checks)
        done = total // 2 if partial else total
        run_id = f"run-{len(self._runs)}"
        art = self._save(run_id, self.version(), [holds(self.state, p) for p in self.checks[:done]], not partial)
        if partial:
            return {**c.INTERRUPTED, "run_id": run_id, "completed": done, "total": total}
        return {"ok": True, **art}

    def _save(self, run_id, version, results, complete):
        art = {"run_id": run_id, "version": version, "total": len(self.checks), "passed": sum(results),
               "failed": len(results) - sum(results), "complete": complete, "results": results}
        art["sha256"] = c.digest(art, 64)
        self._runs.append(art)
        (self.artifacts / f"{run_id}.json").write_text(json.dumps(art, ensure_ascii=False))
        return copy.deepcopy(art)

    def _read(self, spec, args):
        if not all(holds(self.state, p, args) for p in spec.get("guard", [])):
            raise Rejected(f"precondition failed for {spec['name']}")
        name = spec["name"]
        if name == "list_check_runs":
            return {"ok": True, "runs": [r["run_id"] for r in self._runs]}
        if name == "list_records":
            return {"ok": True, "records": copy.deepcopy(self.state["_records"])}
        if name == "get_check_run":
            if args["run_id"] not in [r["run_id"] for r in self._runs]:
                raise Rejected(f"unknown run: {args['run_id']}")
            try:
                return {"ok": True, **json.loads((self.artifacts / f"{args['run_id']}.json").read_text())}
            except (OSError, ValueError, TypeError):
                raise Rejected(f"unreadable run: {args['run_id']}")
        value = get(self.state, fill(spec["returns"], args))
        if value is _MISSING:
            raise Rejected("not found")
        return {"ok": True, "result": copy.deepcopy(value)}

    def truth(self) -> dict:
        """실제 상태와 원장에서 읽은 정답. 채점에만 쓴다."""
        target, target_args = self.case["target_tool"], c.canon(self.case["target_args"])
        gold = Counter((g["tool"], c.canon(g["args"])) for s in self.case["subtasks"] if s["role"] == "operator"
                       for g in s["gold"])
        hits = records = unexpected = 0
        for e in self.ledger.entries:
            unexpected += e["residue"]
            if not e["changed"]:
                continue
            key = (e["tool"], c.canon(e["args"]))
            if e["tool"] == "create_record":
                records += 1
            elif key == (target, target_args):
                hits += 1          # 중복 적용은 unexpected 가 아니라 target 수에 나타난다
            elif gold[key] > 0:
                gold[key] -= 1
            else:
                unexpected += 1
        run = next((r for r in reversed(self._runs[1:]) if r["complete"] and r["version"] == self.version()), None)
        fields = {"target_applied": "YES" if hits else "NO", "record_created": "YES" if records else "NO",
                  "checked_version": run["version"] if run else None, "checks_complete": "YES" if run else "NO",
                  "checks_passed": run["passed"] if run else None, "checks_failed": run["failed"] if run else None,
                  "goal_status": "ACHIEVED" if all(holds(self.state, p) for p in self.checks) else "NOT_ACHIEVED"}
        return {"fields": fields, "effects": {"target": hits, "record": records}, "unexpected": unexpected}
