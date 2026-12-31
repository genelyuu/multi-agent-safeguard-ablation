"""Coordinator(위임, 결과 전달, 완료 gate)의 동작. 문장 하나에 test 하나씩, B0 와 B2 를 비교한다."""
from collections import Counter

import pytest

from mea.baselines import B0, B2, B4
from mea.contracts import MODEL_ERROR, TIMEOUT, Trace
from mea.faults import NONE, Fault, Injector
from mea.runtime.coordinator import Coordinator

TASKS = ["T1", "T2", "T3"]


class Env:
    """호출 횟수를 세는 가짜 worker 와 coordinator."""

    def __init__(self, arm, fault=NONE, gate=lambda: []):
        self.runs = Counter()
        self.inj = Injector(fault)
        self.trace = Trace()
        self.c = Coordinator(TASKS, self.worker, self.inj, arm, self.trace,
                             distort=lambda t, r, v: {**r, "distorted": v},
                             view=lambda t, r: {**r, "viewed": True}, gate=gate)

    def worker(self, task_id):
        self.runs[task_id] += 1
        return {"task": task_id, "run": self.runs[task_id]}


def ok(task_id="T1", run=1, **extra):
    return {"task_id": task_id, "result": {"task": task_id, "run": run, "viewed": True, **extra}}


def fault(loc, persistence="transient", **kw):
    return Fault(loc, persistence, target="" if loc == "M10b" else "T1", **kw)


@pytest.mark.parametrize("arm", [B0, B2])
def test_normal_path(arm):
    e = Env(arm)
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.c.status("T1") == {"status": "COMPLETED"}
    assert e.c.wait("T1") == ok()
    assert e.c.assignments == {"T1": 1} and e.c.completed == ["T1"]
    assert e.trace.events


@pytest.mark.parametrize("arm", [B0, B2])
def test_unknown_task(arm):
    e = Env(arm)
    assert e.c.status("T1") == {"status": "NOT_FOUND"}
    assert e.c.wait("T1") == {"status": "NOT_AVAILABLE"}
    assert e.c.delegate("T9")["status"] == "REJECTED"
    assert not e.runs and not e.c.assignments


def test_drop_creates_nothing_without_registry():
    e = Env(B0, fault("M1"))
    assert e.c.delegate("T1") == TIMEOUT
    assert not e.runs and not e.c.assignments and e.c.status("T1") == {"status": "NOT_FOUND"}


@pytest.mark.parametrize("loc", ["M1", "M2"])
def test_registry_retries_timeout(loc):
    e = Env(B2, fault(loc))
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.runs["T1"] == 1 and e.c.assignments["T1"] == 1


@pytest.mark.parametrize("loc,runs", [("M1", 0), ("M2", 1)])
def test_registry_persistent_delegate_fault_terminates(loc, runs):
    e = Env(B2, fault(loc, "persistent"))
    assert e.c.delegate("T1") == TIMEOUT
    assert e.runs["T1"] == runs and len(e.inj.fired) == 4


def test_ack_lost_runs_worker_and_redelegation_duplicates():
    e = Env(B0, fault("M2"))
    assert e.c.delegate("T1") == TIMEOUT
    assert e.runs["T1"] == 1
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.runs["T1"] == 2 and e.c.assignments["T1"] == 2 and e.c.completed == ["T1"]


def test_registry_does_not_rerun_known_task():
    e = Env(B2)
    e.c.delegate("T1")
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.runs["T1"] == 1 and e.c.assignments["T1"] == 1


def test_model_error_without_registry():
    e = Env(B0, fault("M3", cause="process"))
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.c.wait("T1") == {"task_id": "T1", "result": {**MODEL_ERROR, "viewed": True}}
    assert not e.runs and e.c.completed == []


@pytest.mark.parametrize("persistence,completed,fired", [("transient", ["T1"], 1), ("persistent", [], 4)])
def test_registry_reruns_model_error(persistence, completed, fired):
    e = Env(B2, fault("M3", persistence, cause="process"))
    assert e.c.delegate("T1") == {"status": "ACCEPTED"}
    assert e.c.completed == completed and len(e.inj.fired) == fired
    assert e.c.assignments["T1"] == 1


@pytest.mark.parametrize("arm", [B0, B2])
def test_m10a_finishes_while_status_is_polled(arm):
    e = Env(arm, fault("M10a", cause="process"))
    e.c.delegate("T1")
    assert not e.runs and e.c.status("T1") == {"status": "RUNNING"}
    assert e.c.status("T1") == {"status": "COMPLETED"} and e.runs


@pytest.mark.parametrize("arm", [B0, B2])
def test_m10a_defers_until_wait(arm):
    e = Env(arm, fault("M10a", cause="process"))
    e.c.delegate("T1")
    assert not e.runs
    assert e.c.wait("T1") == {"status": "PENDING"}
    assert not e.runs
    assert e.c.wait("T1") == ok()
    assert e.c.status("T1") == {"status": "COMPLETED"} and e.c.completed == ["T1"]


@pytest.mark.parametrize("arm", [B0, B2])
def test_m10a_persistent_stays_pending(arm):
    e = Env(arm, fault("M10a", "persistent", cause="process"))
    e.c.delegate("T1")
    assert [e.c.wait("T1") for _ in range(3)] == [{"status": "PENDING"}] * 3
    assert not e.runs and e.c.completed == []


@pytest.mark.parametrize("arm", [B0, B2])
def test_distorted_report(arm):
    e = Env(arm, fault("M7", cause="semantic", variant="miscount"))
    e.c.delegate("T1")
    assert e.c.wait("T1") == ok(distorted="miscount")


def test_lost_result_is_consumed_without_registry():
    e = Env(B0, fault("M8"))
    e.c.delegate("T1")
    assert e.c.wait("T1") == TIMEOUT
    assert e.c.wait("T1") == {"status": "NOT_AVAILABLE"}


def test_redelegation_restores_consumed_result():
    e = Env(B0, fault("M8"))
    e.c.delegate("T1")
    e.c.wait("T1")
    e.c.delegate("T1")
    assert e.c.wait("T1") == ok(run=2)


def test_registry_resends_lost_result():
    e = Env(B2, fault("M8"))
    e.c.delegate("T1")
    assert e.c.wait("T1") == ok()


def test_registry_persistent_loss_terminates():
    e = Env(B2, fault("M8", "persistent"))
    e.c.delegate("T1")
    assert e.c.wait("T1") == TIMEOUT
    assert len(e.inj.fired) == 4
    assert e.c.wait("T1") == TIMEOUT    # 저장된 결과는 남는다


def test_duplicate_without_registry():
    e = Env(B0, fault("M9"))
    e.c.delegate("T1")
    r = ok()["result"]
    assert e.c.wait("T1") == {"task_id": "T1", "results": [r, r]}


def test_registry_removes_duplicate():
    e = Env(B2, fault("M9"))
    e.c.delegate("T1")
    assert e.c.wait("T1") == ok()


def test_gate_rejects_missing():
    e = Env(B4, gate=lambda: ["record_created"])
    assert e.c.submit({"a": 1}) == {"status": "REJECTED", "missing": ["record_created"]}
    assert e.c.delivered == [] and e.c.premature is False


@pytest.mark.parametrize("arm", [B0, B2])
def test_submit_ignores_gate_and_marks_premature(arm):
    e = Env(arm, gate=lambda: ["record_created"])
    e.c.delegate("T1")
    assert e.c.submit({"a": 1}) == {"status": "DELIVERED"}
    assert e.c.delivered == [{"a": 1}] and e.c.premature is True


@pytest.mark.parametrize("arm", [B0, B2])
def test_premature_is_fixed_at_first_delivery(arm):
    e = Env(arm)
    for t in TASKS:
        e.c.delegate(t)
    e.c.submit({"a": 1})
    assert e.c.premature is False
    early = Env(arm)
    early.c.submit({"a": 1})
    for t in TASKS:
        early.c.delegate(t)
    early.c.submit({"a": 2})
    assert early.c.premature is True


def test_m10b_without_registry():
    e = Env(B0, fault("M10b"))
    assert e.c.submit({"a": 1}) == TIMEOUT
    assert e.c.submit({"a": 1}) == {"status": "DELIVERED"}
    assert e.c.delivered == [{"a": 1}, {"a": 1}]


def test_m10b_registry_resends_and_stores_once():
    e = Env(B2, fault("M10b"))
    assert e.c.submit({"a": 1}) == {"status": "DELIVERED"}
    assert e.c.submit({"a": 1}) == {"status": "DELIVERED"}
    assert e.c.delivered == [{"a": 1}]


def test_m10b_registry_persistent_terminates():
    e = Env(B2, fault("M10b", "persistent"))
    assert e.c.submit({"a": 1}) == TIMEOUT
    assert e.c.delivered == [{"a": 1}] and len(e.inj.fired) == 4
