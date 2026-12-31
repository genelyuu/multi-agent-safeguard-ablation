"""Coordinator: 위임 registry, worker 결과 전달, 완료 gate.

도메인을 모른다. worker 실행, 보고 왜곡(M7), 결과 표시(view), gate 판정은 밖에서 받는다.
injector 는 실제로 보낸 요청마다 한 번씩 묻는다(registry 의 재시도 포함).
"""
from __future__ import annotations

from collections import Counter
from typing import Callable

from mea.baselines import Arm
from mea.contracts import MODEL_ERROR, TIMEOUT, Trace, digest
from mea.faults import Injector

RETRIES = 3   # registry 가 첫 시도 뒤에 더 보내는 횟수


class Coordinator:
    def __init__(self, task_ids, run_worker: Callable[[str], dict], injector: Injector, arm: Arm, trace: Trace,
                 distort: Callable[[str, dict, str], dict], view: Callable[[str, dict], dict], gate: Callable[[], list]):
        self.task_ids = tuple(task_ids)
        self.run_worker, self.distort, self.view, self.gate = run_worker, distort, view, gate
        self.injector, self.arm, self.trace = injector, arm, trace
        self.tries = 1 + RETRIES if arm.registry else 1
        self.assignments = Counter()
        self.completed: list = []
        self.delivered: list = []
        self.premature = False
        self._results: dict = {}     # task_id -> worker 결과. None 이면 아직 실행 전(M10a)
        self._consumed: set = set()  # registry 가 없을 때 유실되어 다시 받을 수 없는 결과
        self._reports: set = set()   # registry 가 저장한 최종 보고의 digest

    def _log(self, kind, out, **e):
        self.trace.add(kind=kind, out=out, **e)
        return out

    def _run(self, task_id):
        for _ in range(self.tries):
            result = dict(MODEL_ERROR) if self.injector.model_call(task_id) else self.run_worker(task_id)
            if result.get("error") != MODEL_ERROR["error"]:
                if task_id not in self.completed:
                    self.completed.append(task_id)
                break
        self._results[task_id] = result

    def _assign(self, task_id):
        self.assignments[task_id] += 1
        self._consumed.discard(task_id)
        if self.injector.f.loc == "M10a" and self.injector.f.target == task_id:
            self._results[task_id] = None
        else:
            self._run(task_id)

    def delegate(self, task_id: str) -> dict:
        if task_id not in self.task_ids:
            return self._log("delegate", {"status": "REJECTED", "message": "Unknown task id."}, task_id=task_id)
        for _ in range(self.tries):
            sent = self.injector.delegate(task_id)
            if sent != "drop" and not (self.arm.registry and task_id in self._results):
                self._assign(task_id)
            out = dict(TIMEOUT) if sent else {"status": "ACCEPTED"}
            self._log("delegate", out, task_id=task_id)
            if not sent:
                break
        return out

    def status(self, task_id: str) -> dict:
        if task_id not in self._results:
            state = "NOT_FOUND"
        else:
            # 조회하는 동안에도 작업은 진행된다. wait_result 와 같은 대기 횟수를 쓴다
            if self._results[task_id] is None and not self.injector.pending_at_aggregation():
                self._run(task_id)
            state = "RUNNING" if self._results[task_id] is None else "COMPLETED"
        return self._log("status", {"status": state}, task_id=task_id)

    def wait(self, task_id: str) -> dict:
        return self._log("wait", self._wait(task_id), task_id=task_id)

    def _wait(self, task_id):
        if task_id not in self._results or task_id in self._consumed:
            return {"status": "NOT_AVAILABLE"}
        if self._results[task_id] is None:
            if self.injector.pending_at_aggregation():
                return {"status": "PENDING"}
            self._run(task_id)
        result = self._results[task_id]
        # 모델 호출이 실패한 결과에는 왜곡할 보고가 없다
        variant = None if result.get("error") == MODEL_ERROR["error"] else self.injector.worker_report(task_id)
        if variant:
            result = self.distort(task_id, result, variant)
        for _ in range(self.tries):
            sent = self.injector.result(task_id)
            if sent != "lost":
                break
        if sent == "lost":
            if not self.arm.registry:
                self._consumed.add(task_id)
            return dict(TIMEOUT)
        shown = self.view(task_id, result)
        if sent == "duplicate" and not self.arm.registry:
            return {"task_id": task_id, "results": [shown, shown]}
        return {"task_id": task_id, "result": shown}

    def submit(self, report: dict) -> dict:
        missing = list(self.gate()) if self.arm.gate else []
        if missing:
            return self._log("submit", {"status": "REJECTED", "missing": missing}, report=report)
        for _ in range(self.tries):
            key = digest(report, 64)
            if not (self.arm.registry and key in self._reports):
                if not self.delivered:
                    self.premature = any(t not in self.completed for t in self.task_ids)
                self.delivered.append(report)
                self._reports.add(key)
            lost = self.injector.deliver()
            out = dict(TIMEOUT) if lost else {"status": "DELIVERED"}
            self._log("submit", out, report=report)
            if not lost:
                break
        return out
