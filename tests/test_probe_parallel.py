"""probe_parallel.py 를 가짜 HTTP server 로 시험한다. ollama 에는 요청하지 않는다."""
import importlib.util
import itertools
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mea import llm
from mea.agents import prompts

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("probe_parallel", ROOT / "scripts" / "probe_parallel.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def serve(mode):
    counter = itertools.count()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, body, status=200):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply({"models": [{"name": "fake", "digest": "d"}]} if self.path == "/api/tags" else {"version": "0"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            names = [t["function"]["name"] for t in body["tools"]]
            if not names:      # warm-up
                return self.reply({"message": {"content": "ok"}})
            if mode == "fail":
                return self.reply({}, 500)
            m = prompts.scripted_policy(body["messages"], names)
            for c in m.get("tool_calls") or []:
                c["id"] = f"call_{next(counter)}"      # 실제 ollama 처럼 매번 다른 id
                if mode == "vary" and c["function"]["name"] == "submit_report":
                    c["function"]["arguments"]["summary"] = str(next(counter))
            self.reply({"message": m})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(probe, "running_pilot", lambda: [])
    server = serve(mode)
    try:
        probe.main(["--model", "fake", "--cases", "1", "--workers", "1", "4", "--out", str(tmp_path),
                    "--url", f"http://127.0.0.1:{server.server_port}"])
    finally:
        server.shutdown()
    result = json.loads((tmp_path / "parallel.json").read_text())
    assert [s["label"] for s in result["settings"]] == ["1", "1-repeat", "4"]
    assert (tmp_path / "parallel.md").read_text().startswith("# 병렬")
    return result


def test_same_answers_have_no_difference(tmp_path, monkeypatch):
    api = llm.API
    result = run(tmp_path, monkeypatch, "same")
    assert llm.API == api
    for s in result["settings"]:
        assert s["errors"] == 0
        # 설정마다 cache 가 비어 있으므로 실제 호출 수가 같고 0 이 아니다
        assert s["model_calls"] == result["settings"][0]["model_calls"] > 0
    for s in result["settings"][1:]:
        assert s["diff"] == {"compared": result["trials"], "final_report": 0, "score": 0, "tool_calls": 0, "any": 0}


def test_varying_summary_is_counted(tmp_path, monkeypatch):
    result = run(tmp_path, monkeypatch, "vary")
    diff = result["settings"][1]["diff"]
    assert diff["final_report"] > 0 and diff["score"] == 0


def test_server_errors_are_counted_not_compared(tmp_path, monkeypatch):
    result = run(tmp_path, monkeypatch, "fail")
    assert all(s["errors"] == result["trials"] for s in result["settings"])
    assert result["settings"][1]["diff"]["compared"] == 0


def test_refuses_while_pilot_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "running_pilot", lambda: ["1 python scripts/run_p1.py"])
    with pytest.raises(SystemExit, match="run_p1"):
        probe.main(["--model", "fake", "--cases", "1", "--out", str(tmp_path), "--url", "http://127.0.0.1:1"])
    assert not list(tmp_path.iterdir())


def test_refuses_pilot_folder():
    with pytest.raises(SystemExit, match="results/pilot"):
        probe.main(["--model", "fake", "--cases", "1", "--out", str(ROOT / "results" / "pilot" / "x"), "--force"])
