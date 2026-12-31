"""LLM 호출 경계. 실험 code 는 generate(messages, tools) 콜백만 받는다.

- OllamaModel: 실제 호출(scripts/run_pN.py 만 사용). 같은 입력은 sha256 캐시에서 한 번만 부른다.
- ScriptedModel: 테스트와 smoke 실행용 결정적 응답.
판정 code(eval_pN)는 이 모듈을 쓰지 않고 저장된 원자료만 읽는다.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:11434/api/"
OPTIONS = {"temperature": 0, "seed": 0, "num_ctx": 16384, "num_predict": 600}
MODELS = ("qwen3:8b", "llama3.1:8b", "granite3.3:8b", "mistral:7b")


def _post(path, body, timeout=900):
    req = urllib.request.Request(API + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def model_info(name):
    tags = json.load(urllib.request.urlopen(API + "tags"))["models"]
    info = next(m for m in tags if m["name"] == name)
    return {"model": name, "digest": info["digest"], "details": info.get("details"),
            "ollama": json.load(urllib.request.urlopen(API + "version"))["version"], "options": OPTIONS}


class OllamaModel:
    def __init__(self, name, cache_path: Path | None = None, weights: str = ""):
        """weights 는 model_info()["digest"]. 같은 tag 로 다시 받은 다른 weight 가 옛 캐시를 쓰지 못하게 key 에 넣는다."""
        self.name, self.path, self.weights = name, cache_path, weights
        self.mem = {}
        self.stats = {"calls": 0, "hits": 0, "seconds": 0.0, "prompt": 0, "gen": 0, "max_prompt": 0}
        if cache_path and cache_path.exists():
            data = cache_path.read_bytes()
            if not data.endswith(b"\n"):      # 실행이 쓰기 도중 끊기면 마지막 줄이 잘린다. 잘린 줄만 버리고 재개한다
                data = data[:data.rfind(b"\n") + 1]
                cache_path.write_bytes(data)
            for line in data.decode().split("\n")[:-1]:
                r = json.loads(line)
                self.mem[r["k"]] = r["m"]

    def key(self, msgs, tools):
        return hashlib.sha256(json.dumps([self.name, self.weights, OPTIONS, tools, msgs], sort_keys=True).encode()).hexdigest()

    def __call__(self, msgs, tools):
        k = self.key(msgs, tools)
        if k in self.mem:
            self.stats["hits"] += 1
            return dict(self.mem[k], cached=True)
        body = {"model": self.name, "messages": msgs, "tools": tools, "stream": False, "options": OPTIONS, "keep_alive": "30m"}
        if self.name.startswith("qwen3"):
            body["think"] = False
        t = time.time()
        r = _post("chat", body)
        s = self.stats
        s["calls"] += 1
        s["seconds"] += time.time() - t
        s["prompt"] += r.get("prompt_eval_count", 0)
        s["gen"] += r.get("eval_count", 0)
        s["max_prompt"] = max(s["max_prompt"], r.get("prompt_eval_count", 0))
        m = {"content": r["message"].get("content", ""), "tool_calls": r["message"].get("tool_calls"),
             "prompt_tokens": r.get("prompt_eval_count", 0), "gen_tokens": r.get("eval_count", 0)}
        self.mem[k] = m
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps({"k": k, "m": m}, ensure_ascii=False) + "\n")
        return m


class ScriptedModel:
    """policy(role, msgs, tool_names) -> message dict. 테스트에서 행동을 고정한다."""

    def __init__(self, policy):
        self.policy = policy
        self.calls = []

    def __call__(self, msgs, tools):
        names = [t["function"]["name"] for t in tools]
        self.calls.append({"n_msgs": len(msgs), "tools": names})
        return self.policy(msgs, names)


def call(name, args):
    """tool call 하나를 담은 assistant 메시지(재생과 scripted 응답 공용)."""
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def say(text):
    return {"role": "assistant", "content": text}


def parse_calls(msg, names):
    """구조화된 tool call. 없으면 본문에 글로 쓴 JSON 호출을 모든 모델에 같은 규칙으로 찾는다(P47 과 같은 규칙)."""
    calls = []
    for c in msg.get("tool_calls") or []:
        f = c.get("function", {})
        a = f.get("arguments")
        if isinstance(a, str):
            try:
                a = json.loads(a)
            except ValueError:
                a = {}
        calls.append((f.get("name"), a if isinstance(a, dict) else {}))
    if calls:
        return calls, "structured"
    text, dec = msg.get("content") or "", json.JSONDecoder()
    i = 0
    while (i := text.find("{", i)) >= 0:
        try:
            v, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(v, dict) and v.get("name") in names and isinstance(v.get("arguments", v.get("parameters")), dict):
            calls.append((v["name"], v.get("arguments", v.get("parameters"))))
        i = end
    return calls, "text" if calls else None
