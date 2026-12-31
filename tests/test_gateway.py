"""ToolGateway 시험. world 는 Task 1 인터페이스를 따르는 작은 가짜이다."""
import pytest

from mea import baselines as B
from mea.contracts import INTERRUPTED, READ, REAPPLYING, RUN, WRITE, ToolSpec, Trace, digest
from mea.faults import NONE, Fault, Injector
from mea.runtime.gateway import ToolGateway


class FakeWorld:
    def __init__(self):
        self.tools = {
            "add": ToolSpec("add", "operator", WRITE, "", {"n": {"type": "integer"}}, ("n",), REAPPLYING),
            "peek": ToolSpec("peek", "operator", READ, "", {}),
            "run_checks": ToolSpec("run_checks", "checker", RUN, "", {}),
        }
        self.effects, self.calls, self.done, self.restored, self.dirty = [], [], {}, 0, False

    def execute(self, tool, args, op_id=None, partial=False):
        self.calls.append((tool, args, op_id, partial))
        if tool not in self.tools:
            raise KeyError(tool)
        if op_id is not None and op_id in self.done:
            return self.done[op_id]
        if partial:
            self.dirty = self.tools[tool].kind == WRITE
            return dict(INTERRUPTED)
        if self.tools[tool].kind == WRITE:
            self.effects.append(args)
        out = {"ok": True, "version": f"v{len(self.effects) + 1}"}
        if op_id is not None:
            self.done[op_id] = out
        return out

    def lookup(self, op_id):
        return self.done.get(op_id)

    def restore(self):
        self.restored += 1
        self.dirty = False


def make(arm, fault=NONE, authoritative=True, scope="s"):
    w, tr = FakeWorld(), Trace()
    return w, tr, ToolGateway(w, Injector(fault), arm, scope, authoritative, tr)


def fault(loc, p="transient", receipt="", target="add"):
    return Fault(loc, p, target=target, receipt=receipt)


@pytest.mark.parametrize("arm,effects,error", [(B.X_KR, 1, None), (B.X_RETRY, 2, None), (B.B2, 1, "TIMEOUT")])
def test_lost_transient(arm, effects, error):
    w, _, g = make(arm, fault("M6"))
    r = g.call("T1", "add", {"n": 1})
    assert len(w.effects) == effects and r.get("error") == error


@pytest.mark.parametrize("arm,effects", [(B.X_KR, 1), (B.X_KEY, 0)])
def test_drop_transient(arm, effects):
    w, _, g = make(arm, fault("M4"))
    g.call("T1", "add", {"n": 1})
    assert len(w.effects) == effects


def test_lost_persistent():
    w, tr, g = make(B.B3, fault("M6", "persistent"))
    r = g.call("T1", "add", {"n": 1})
    assert r["status"] == "APPLIED" and r["ok"] and len(w.effects) == 1
    assert [e["kind"] for e in tr.events] == ["attempt"] * 4
    assert g.log == [{"task_id": "T1", "tool": "add", "args": {"n": 1}, "result": r}]
    w, _, g = make(B.X_KR, fault("M6", "persistent"))
    assert g.call("T1", "add", {"n": 1})["error"] == "TIMEOUT" and len(w.effects) == 1


@pytest.mark.parametrize("authoritative,status", [(True, "NOT_APPLIED"), (False, "UNKNOWN")])
def test_drop_persistent(authoritative, status):
    w, _, g = make(B.B3, fault("M4", "persistent"), authoritative)
    r = g.call("T1", "add", {"n": 1})
    assert r["status"] == status and not w.effects and not w.calls
    assert ("Do not report it as done" if authoritative else "could not be confirmed") in r["message"]


@pytest.mark.parametrize("receipt", ["lagging", "unavailable"])
def test_receipt_not_readable(receipt):
    w, _, g = make(B.B3, fault("M6", "persistent", receipt), authoritative=False)
    assert g.call("T1", "add", {"n": 1})["status"] == "UNKNOWN" and len(w.effects) == 1


def test_unavailable_receipt_is_unknown_even_if_authoritative():
    _, _, g = make(B.B3, fault("M4", "persistent", "unavailable"))
    assert g.call("T1", "add", {"n": 1})["status"] == "UNKNOWN"


def test_partial_write_restores_only_with_retry():
    w, _, g = make(B.X_KR, fault("M5"))
    assert g.call("T1", "add", {"n": 1})["ok"] and w.restored == 1 and len(w.effects) == 1
    w, _, g = make(B.B2, fault("M5"))
    assert g.call("T1", "add", {"n": 1})["error"] == "INTERRUPTED" and w.restored == 0 and w.dirty
    w, _, g = make(B.B3, fault("M5", "persistent"))
    assert g.call("T1", "add", {"n": 1})["status"] == "NOT_APPLIED" and w.restored == 4


def test_op_id_and_args():
    w, _, g = make(B.B3)
    g.call("T1", "add", {"n": 1})
    g.call("T1", "add", {"n": "1"})
    g.call("T1", "peek", {})
    g.call("T2", "run_checks", {})
    ids = [c[2] for c in w.calls]
    assert ids == [digest(["s", "T1", "add", {"n": 1}])] * 2 + [None, digest(["s", "T2", "run_checks", {}])]
    assert len(w.effects) == 1 and g.log[1]["args"] == {"n": 1}
    w, _, g = make(B.B2)
    g.call("T1", "add", {"n": 1})
    assert w.calls[0][2] is None


def test_run_has_no_receipt():
    _, _, g = make(B.B3, fault("M4", "persistent", target="run_checks"))
    assert g.call("T2", "run_checks", {})["error"] == "TIMEOUT"


@pytest.mark.parametrize("tool,args", [("nope", {}), ("add", "n=1")])
def test_unknown_tool_and_bad_args(tool, args):
    w, tr, g = make(B.B3)
    assert g.call("T1", tool, args)["error"] == "REJECTED"
    assert not w.calls and g.log[0]["tool"] == tool and tr.events[0]["kind"] == "attempt"
