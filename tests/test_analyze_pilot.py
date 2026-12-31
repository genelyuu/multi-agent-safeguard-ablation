import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("analyze_pilot", ROOT / "scripts" / "analyze_pilot.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


def record(arm="B0", closed=True, case="c1", model="m", fault="M4-$effect-network-t", trace=()):
    fields = {"target_applied": "YES", "record_created": "YES", "checked_version": "v2", "checks_complete": "YES",
              "checks_passed": 1, "checks_failed": 0, "goal_status": "ACHIEVED"}
    report = dict(fields, summary="ok") if closed else None
    return {"key": [case, fault, arm, model], "domain": "d" + case, "dup": "noop",
            "truth": {"fields": fields, "effects": {"target": 1, "record": 1}, "unexpected": 0}, "facts": {},
            "assignments": {"T1": 1, "T2": 1, "T3": 1}, "final_report": report, "delivered": closed,
            "premature": False, "trace": list(trace), "stop": "delivered" if closed else "no_report",
            "stats": {"calls": 2, "prompt_tokens": 10, "gen_tokens": 4}}


def message(**m):
    return {"kind": "message", "agent": "supervisor", "message": m}


def test_partial_last_line_and_missing_meta(tmp_path):
    (tmp_path / "q:8b.jsonl").write_text(json.dumps(record()) + "\n" + '{"key": [')
    (tmp_path / "q:8b.cache.jsonl").write_text("{}\n{}\n{")
    got = A.load_pilot(tmp_path)
    assert list(got) == ["q:8b"]
    assert len(got["q:8b"]["records"]) == 1 and got["q:8b"]["cache_lines"] == 2 and got["q:8b"]["meta"] == {}


def test_model_summary_time_and_reports():
    data = {"records": [record(), record(closed=False, arm="B1")], "cache_lines": 6,
            "meta": {"stats": {"calls": 3, "seconds": 6.0}}}
    v = A.model_summary("m", data, 10, {})
    assert (v["done"], v["expected"], v["no_report_share"]) == (2, 10, .5)
    assert v["seconds_per_trial"] == 6.0
    data["meta"]["stats"]["calls"] = 0
    assert A.model_summary("m", data, 10, {})["seconds_per_trial"] is None
    assert A.model_summary("m", data, 10, {"m": 9.0})["seconds_per_trial"] == 9.0


def test_response_problems():
    trace = [message(role="assistant", content="hello"),
             message(role="assistant", content='{"name": "delegate", "arguments": {"task_id": "T1"}}'),
             message(role="assistant", content="", tool_calls=[{"function": {"name": "delegate", "arguments": {}}}]),
             message(role="tool", content='{"error": "REJECTED"}')]
    assert dict(A.response_problems(record(trace=trace))) == {"no_call": 1, "text_call": 1, "bad_task_id": 1, "rejected": 1}


def test_contrast_rates_and_ceiling():
    recs = [record("B0"), record("B1", closed=False), record("B0", case="c2"), record("B1", case="c2"),
            record("B0", case="c3")]
    table, rows = A.contrasts(recs)
    h1 = table["H1"]
    assert (h1["pairs"], h1["unpaired"], h1["base"], h1["treat"], h1["diff"], h1["discordant_share"]) == (2, 1, 1, .5, -.5, .5)
    assert h1["flag"] == "ceiling" and len(rows["H1"]) == 2


def test_duplicate_key_is_an_error():
    with pytest.raises(ValueError):
        A.pair_table([record(), record()])


def test_precision():
    rows = [{"domain": f"d{i}", "case": f"c{i}", "base": 0, "treat": i % 2} for i in range(6)]
    assert A.simulate(rows, 96, sims=500) < A.simulate(rows, 24, sims=500)
    assert A.simulate(rows, 96, n_domains=24, sims=500) > A.simulate(rows, 96, sims=500)
    assert A.simulate([], 24) is None
    assert A.worst_half_width(24) == pytest.approx(1.96 * (.5 / 24) ** .5)


def test_hours_need_every_model():
    mix = {"trials_per_case_per_model": 10}
    models = {"a": {"seconds_per_trial": 36}, "b": {"seconds_per_trial": None}}
    assert A.size(models, mix, ("a", "b"))[24]["hours"] is None
    models["b"]["seconds_per_trial"] = 36
    assert A.size(models, mix, ("a", "b"))[24]["hours"] == pytest.approx(4.8)


def test_refuses_to_write_into_pilot():
    with pytest.raises(SystemExit):
        A.main(["--pilot", "x", "--out", str(ROOT / "results" / "pilot" / "y")])
