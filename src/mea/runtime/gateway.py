"""Tool gateway(executor). 장애 주입, 멱등 키, 재시도, receipt 조회를 한곳에서 처리한다.

domain 을 모르며 world 에서는 tools, execute, lookup, restore 만 쓴다.
"""
from __future__ import annotations

from ..baselines import Arm
from ..contracts import INTERRUPTED, READ, TIMEOUT, WRITE, Trace, digest, effect_after_lookup, normalize_args
from ..faults import Injector

RETRIES = 3
ABNORMAL = (TIMEOUT["error"], INTERRUPTED["error"])
NOTICE = {
    "NOT_APPLIED": "The change was not applied. Do not report it as done.",
    "UNKNOWN": "It could not be confirmed whether the change was applied.",
}


class ToolGateway:
    def __init__(self, world, injector: Injector, arm: Arm, scope: str, authoritative: bool, trace: Trace):
        self.world, self.injector, self.arm = world, injector, arm
        self.scope, self.authoritative, self.trace = scope, authoritative, trace
        self.log: list[dict] = []

    def call(self, task_id: str, tool: str, args: dict) -> dict:
        spec = self.world.tools.get(tool)
        if spec is None or not isinstance(args, dict):
            why = f"Unknown tool: {tool}" if spec is None else "Arguments must be a JSON object."
            result = {"error": "REJECTED", "message": why}
            self.trace.add(kind="attempt", task_id=task_id, tool=tool, args=args, result=result)
        else:
            args = normalize_args(args, spec.params)
            result = self._run(task_id, spec, args)
        self.log.append({"task_id": task_id, "tool": tool, "args": args, "result": result})
        return result

    def _run(self, task_id, spec, args):
        # read 는 매번 새로 조회해야 하므로 키를 보내지 않는다
        op_id = digest([self.scope, task_id, spec.name, args]) if self.arm.op_key and spec.kind != READ else None
        for _ in range(1 + (RETRIES if self.arm.auto_retry else 0)):
            result = self._attempt(task_id, spec.name, args, op_id)
            if result.get("error") not in ABNORMAL:
                return result
            if self.arm.auto_retry and spec.kind == WRITE and result["error"] == INTERRUPTED["error"]:
                self.world.restore()
        if spec.kind == WRITE and self.arm.receipt:
            return self._lookup(spec.name, op_id)
        return result

    def _attempt(self, task_id, tool, args, op_id):
        mode = self.injector.tool(tool)
        if mode == "drop":
            result = dict(TIMEOUT)
        else:
            result = self.world.execute(tool, args, op_id=op_id, partial=mode == "partial")
            if mode == "lost":
                result = dict(TIMEOUT)
        self.trace.add(kind="attempt", task_id=task_id, tool=tool, args=args, result=result)
        return result

    def _lookup(self, tool, op_id):
        condition = self.injector.receipt(tool)
        stored = None
        if condition == "unavailable" or op_id is None:
            found = None
        elif condition == "lagging":
            found = False
        else:
            stored = self.world.lookup(op_id)
            found = stored is not None
        status = effect_after_lookup(found, self.authoritative)
        if status == "APPLIED":
            return {**stored, "status": status}
        return {"status": status, "message": NOTICE[status]}
