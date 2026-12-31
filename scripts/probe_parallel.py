"""trial 을 병렬로 돌려도 결과가 같은지, 빨라지는지 재는 점검 도구. 실험 결과가 아니다.

실행(pilot 이 끝난 뒤): .venv/bin/python scripts/probe_parallel.py --model qwen3:8b --cases 2 --workers 1 2 4 --out outputs/probe

- 동시성은 thread 이다. 시간은 HTTP 응답을 기다리는 데 쓰이므로 process 를 나눌 필요가 없다.
- cache: OllamaModel 은 lock 없이 mem, stats, cache 파일을 고친다. 그래서 공유하지 않고 trial 마다 파일 없는
  instance 를 새로 만든다. worker 별 cache 로는 어느 worker 가 어느 trial 을 맡느냐에 따라 hit 가 달라져
  설정마다 실제 호출 수가 달라진다. 대신 run_p1.py 와 달리 trial 사이의 cache hit 가 없다.
- ollama 를 다시 시작하지 않는다. 실제 동시 처리 수는 server 의 OLLAMA_NUM_PARALLEL 이 정한다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mea import cases, llm, metrics, schedule, workflow  # noqa: E402

PARTS = ("final_report", "score", "tool_calls")


def _ps(*args) -> list[str]:
    return subprocess.run(["ps", *args], capture_output=True, text=True).stdout.splitlines()


def running_pilot() -> list[str]:
    """run_p1.py 를 언급하는 process. model 사이에서 잠깐 python 이 없어도 반복 shell 이 걸린다."""
    return [line.strip()[:160] for line in _ps("-axo", "pid=,command=")
            if "run_p1.py" in line and int(line.split()[0]) != os.getpid()]


def server_parallel(url: str) -> dict:
    """ollama 에 요청하지 않고 process 에서 읽는다. 같은 기계의 server 가 아니면 모두 None/빈 값."""
    u = urlsplit(url)
    out = {"env_OLLAMA_NUM_PARALLEL": None, "serve_found": False, "runner_np": []}
    if u.hostname not in ("127.0.0.1", "localhost"):
        return out
    for line in _ps("-axo", "pid=,command="):
        pid, _, command = line.strip().partition(" ")
        if not re.search(r"ollama serve\b", command):
            continue
        env = dict(re.findall(r"\b(OLLAMA_\w+)=(\S+)", " ".join(_ps("eww", "-p", pid, "-o", "command="))))
        port = re.search(r":(\d+)/?$", env.get("OLLAMA_HOST", ""))
        if int(port.group(1) if port else 11434) != u.port:
            continue
        out.update(serve_found=True, env_OLLAMA_NUM_PARALLEL=env.get("OLLAMA_NUM_PARALLEL"))
        for child in _ps("-axo", "ppid=,command="):
            ppid, _, cmd = child.strip().partition(" ")
            np = re.search(r"llama-server .*\s-np (\d+)", cmd)
            if ppid == pid and np:
                out["runner_np"].append(int(np.group(1)))
    return out


def tool_calls(rec) -> list:
    """agent 의 호출과 gateway 시도. ollama 가 임의로 붙이는 call id 는 뺀다."""
    out = []
    for e in rec["trace"]:
        if e["kind"] == "attempt":
            out.append(["attempt", e["task_id"], e["tool"], e["args"]])
        elif e["kind"] == "message" and e["message"].get("tool_calls"):
            out += [["call", e["agent"], c.get("function", {}).get("name"), c.get("function", {}).get("arguments")]
                    for c in e["message"]["tool_calls"]]
    return out


def signature(rec) -> dict:
    values = (rec["final_report"], metrics.score(rec), tool_calls(rec))
    return {k: json.dumps(v, sort_keys=True, ensure_ascii=False) for k, v in zip(PARTS, values)}


def compare(base: list, other: list) -> dict:
    """양쪽 다 성공한 trial 만 비교한다. 실패는 errors 에서 센다."""
    pairs = [(signature(a), signature(b)) for a, b in zip(base, other) if "error" not in a and "error" not in b]
    out = {k: sum(a[k] != b[k] for a, b in pairs) for k in PARTS}
    return {"compared": len(pairs), **out, "any": sum(a != b for a, b in pairs)}


def run_setting(jobs, every, name, digest, workers) -> tuple[list, float]:
    def one(job):
        case, fault, arm = job
        key = [case["case_id"], fault.id, arm.name]
        try:
            generate = llm.OllamaModel(name, None, digest)
            with tempfile.TemporaryDirectory() as tmp:
                rec = workflow.run_trial(case, schedule.resolve(fault, case), arm, schedule.goal_of(case, every),
                                         generate, Path(tmp), name)
            rec["probe"] = generate.stats
        except Exception as e:
            rec = {"error": f"{type(e).__name__}: {e}"}
        rec["key"] = [*key, name]
        return rec

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(one, jobs))      # 순서는 jobs 와 같다
    return records, time.perf_counter() - start


def markdown(result) -> str:
    server = result["settings"][-1]["server"]
    env = server["env_OLLAMA_NUM_PARALLEL"] or ("설정 안 됨" if server["serve_found"] else "확인 못 함")
    lines = [
        "# 병렬 실행 점검", "",
        f"model `{result['model']}`, dev 사례 {len(result['case_ids'])}개, trial {result['trials']}개. 실험 결과가 아니다.", "",
        "| 설정 | 초 | trial/분 | 오류 | 비교 | 보고 다름 | 점수 다름 | 호출 순서 다름 | 하나라도 다름 | runner -np |",
        "|---|--:|--:|--:|--:|--:|--:|--:|--:|---|",
    ]
    for s in result["settings"]:
        d = s["diff"]
        cells = [d[k] for k in ("compared", *PARTS, "any")] if d else ["기준", "-", "-", "-", "-"]
        row = [s["label"], f"{s['seconds']:.1f}", f"{s['trials_per_minute']:.2f}", s["errors"], *cells,
               ", ".join(map(str, s["server"]["runner_np"])) or "?"]
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines += [
        "",
        "- `1-repeat` 의 차이는 동시 실행 없이도 생기는 변동이다. 병렬 설정의 차이는 이것과 견주어 본다.",
        f"- server 의 `OLLAMA_NUM_PARALLEL`: {env}. 실제 동시 처리 수는 이 값(runner 의 `-np`)이 제한한다. "
        "worker 를 늘려도 넘는 요청은 server 에서 줄을 선다. `-np 1` 이면 속도 비교에 의미가 없다.",
        "- trial 마다 cache 가 비어 있다. run_p1.py 는 trial 사이에 cache 를 함께 쓰므로 본 실험 시간을 이 값에서 바로 계산하지 않는다.",
        "- 설정은 적힌 순서로 한 번씩 돌렸다. server 의 prompt cache, 발열, 다른 작업의 영향은 분리하지 않았다.",
    ]
    if result["forced_over"]:
        lines.append("- **경고: 다른 run_p1.py 가 있는 상태에서 --force 로 실행했다. 시간은 쓸 수 없다.**")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--cases", type=int, required=True, help="dev 에서 분야를 돌아가며 고를 사례 수")
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--url", default=llm.API.removesuffix("/api/"))
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "cases")
    ap.add_argument("--force", action="store_true", help="run_p1.py 가 있어도 실행")
    args = ap.parse_args(argv)
    out = args.out.resolve()
    if out.is_relative_to((ROOT / "results" / "pilot").resolve()):
        raise SystemExit("results/pilot 에는 쓰지 않는다")
    if args.cases < 1 or min(args.workers) < 1:
        raise SystemExit("--cases 와 --workers 는 1 이상이다")
    busy = running_pilot()
    if busy and not args.force:
        raise SystemExit("실행 중인 run_p1.py 가 있어 시작하지 않는다(--force 로 무시):\n" + "\n".join(busy))

    every = [c for p in sorted(args.data.glob("*.jsonl")) for c in cases.load(p)]
    chosen = schedule.pick(schedule.split(every)["dev"], args.cases)
    jobs = schedule.jobs(chosen, False)
    if not jobs:
        raise SystemExit(f"실행할 trial 이 없다: {args.data}")

    previous, llm.API = llm.API, args.url.rstrip("/") + "/api/"
    try:
        info = llm.model_info(args.model)
        # model 을 올리는 시간이 첫 설정에만 들어가지 않게 한 번 부른다
        llm.OllamaModel(args.model, None, info["digest"])([{"role": "user", "content": "ok"}], [])
        plan = [("1", 1), ("1-repeat", 1)] + [(str(w), w) for w in dict.fromkeys(args.workers) if w != 1]
        result = {"model": args.model, "model_info": info, "url": args.url, "case_ids": [c["case_id"] for c in chosen],
                  "trials": len(jobs), "forced_over": busy, "settings": []}
        out.mkdir(parents=True, exist_ok=True)
        base = None
        for label, workers in plan:
            print(f"{label}: trial {len(jobs)}개", flush=True)
            records, seconds = run_setting(jobs, every, args.model, info["digest"], workers)
            (out / f"records-{label}.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
            errors = [r["error"] for r in records if "error" in r]
            result["settings"].append({
                "label": label, "workers": workers, "seconds": seconds,
                "trials_per_minute": (len(jobs) - len(errors)) / seconds * 60,      # 성공한 trial 만
                "errors": len(errors), "error_messages": sorted(set(errors))[:5],
                "model_calls": sum(r["probe"]["calls"] for r in records if "probe" in r),
                "diff": compare(base, records) if base is not None else None,
                "server": server_parallel(args.url)})
            base = records if base is None else base
            # 설정이 끝날 때마다 저장해서 중간에 끊겨도 앞의 값이 남는다
            (out / "parallel.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            (out / "parallel.md").write_text(markdown(result), encoding="utf-8")
    finally:
        llm.API = previous
    print(out / "parallel.md")


if __name__ == "__main__":
    main()
