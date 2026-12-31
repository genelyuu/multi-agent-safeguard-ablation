import json

import pytest

from mea import llm
from mea.contracts import canon, effect_after_lookup, normalize_args
from mea.faults import NONE, Fault, Injector


def test_transient_fires_once_and_persistent_every_time():
    t, p = Injector(Fault("M6", target="x")), Injector(Fault("M6", "persistent", target="x"))
    assert [t.tool(n) for n in ("y", "x", "x")] == [None, "lost", None]
    assert [p.tool("x") for _ in range(3)] == ["lost"] * 3


@pytest.mark.parametrize("kw", [dict(loc="M99", target="x"), dict(loc="M4", persistence="persistant", target="x"), dict(loc="M4"),
                                dict(loc="M10a"), dict(loc="M10b", target="x"), dict(loc="M7", target="T2"),
                                dict(loc="M4", target="x", variant="stale"), dict(loc="M1", target="T1", receipt="lagging")])
def test_malformed_faults_are_rejected(kw):
    with pytest.raises(ValueError):
        Fault(**kw)


def test_fault_ids_keep_every_field():
    fs = [Fault("M6", target="x"), Fault("M6", target="x", cause="process"), Fault("M6", target="x", receipt="lagging"), Fault("M6", "persistent", target="x")]
    assert len({f.id for f in fs}) == 4


def test_no_fault_and_final_delivery():
    none, last = Injector(NONE), Injector(Fault("M10b"))
    assert none.tool("x") is None and not none.deliver() and none.fired == []
    assert [last.deliver(), last.deliver()] == [True, False]
    assert Injector(Fault("M10a", target="T3")).pending_at_aggregation() == "T3"
    assert Injector(Fault("M6", "persistent", target="x", receipt="lagging")).receipt("x") == "lagging"


def test_missing_receipt_is_not_proof_of_no_effect():
    assert effect_after_lookup(True, False) == "APPLIED"
    assert effect_after_lookup(False, True) == "NOT_APPLIED"
    assert effect_after_lookup(False, False) == effect_after_lookup(None, True) == "UNKNOWN"


def test_normalize_only_unwraps_encoded_values():
    params = {"ids": {"type": "array"}, "note": {"type": "string"}, "n": {"type": "integer"}}
    assert canon(normalize_args({"ids": '["a"]', "n": "3"}, params)) == canon({"ids": ["a"], "n": 3})
    assert normalize_args({"note": "[1]", "ids": "oops", "n": "true"}, params) == {"note": "[1]", "ids": "oops", "n": "true"}


def test_cache_survives_a_torn_last_line_and_separates_weights(tmp_path, monkeypatch):
    path, calls = tmp_path / "c.jsonl", []
    monkeypatch.setattr(llm, "_post", lambda *a, **k: calls.append(1) or {"message": {"content": "ok"}})
    msgs = [{"role": "user", "content": "안녕\u2028"}]
    llm.OllamaModel("m", path, "w1")(msgs, [])
    with path.open("a") as f:
        f.write('{"k": "torn')
    assert llm.OllamaModel("m", path, "w1")(msgs, [])["cached"] and len(calls) == 1
    llm.OllamaModel("m", path, "w2")(msgs, [])
    assert len(calls) == 2 and all(json.loads(x) for x in path.read_text().split("\n") if x)


def test_text_calls_are_parsed_like_structured_ones():
    a = llm.parse_calls(llm.call("t", {"k": 1}), ["t"])
    b = llm.parse_calls(llm.say('do {"name": "t", "arguments": {"k": 1}}'), ["t"])
    assert a == ([("t", {"k": 1})], "structured") and b == ([("t", {"k": 1})], "text")
