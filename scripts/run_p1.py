"""P1 실행. 끊기면 같은 명령으로 이어서 실행한다.

실행: .venv/bin/python scripts/run_p1.py --model scripted --split dev --out /tmp/p1
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mea import llm, schedule  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=(*llm.MODELS, "scripted"))
    ap.add_argument("--split", default="dev", choices=("dev", "eval"))      # holdout 은 고를 수 없다
    ap.add_argument("--cases", type=int, help="분야를 돌아가며 고를 사례 수(기본: 전부)")
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "cases")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    scripted, out = args.model == "scripted", args.out.resolve()

    if scripted and out.is_relative_to((ROOT / "results" / "pilot").resolve()):
        raise SystemExit("scripted 결과는 results/pilot 에 쓰지 않는다")
    commit = schedule.plan_commit(ROOT) if args.split == "eval" and not scripted else None

    from mea import cases, workflow

    every = [c for p in sorted(args.data.glob("*.jsonl")) for c in cases.load(p)]
    if not every:
        raise SystemExit(f"사례가 없다: {args.data}")
    chosen = schedule.split(every)[args.split]
    if args.cases is not None:
        chosen = schedule.pick(chosen, args.cases)

    out.mkdir(parents=True, exist_ok=True)
    if scripted:
        from mea.agents import prompts
        generate, info = llm.ScriptedModel(prompts.scripted_policy), None
    else:
        info = llm.model_info(args.model)
        generate = llm.OllamaModel(args.model, out / f"{args.model}.cache.jsonl", info["digest"])

    def trial(case, fault, arm):
        with tempfile.TemporaryDirectory() as tmp:
            return workflow.run_trial(case, fault, arm, schedule.goal_of(case, every), generate, Path(tmp), args.model)

    jobs = schedule.jobs(chosen, scripted)
    meta = {"model": args.model, "split": args.split, "commit": commit, "model_info": info,
            "case_ids": [c["case_id"] for c in chosen]}

    def write_meta():      # stats 는 이번 실행분이다
        (out / f"{args.model}.meta.json").write_text(
            json.dumps({**meta, "stats": getattr(generate, "stats", None)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    write_meta()
    try:
        n = schedule.run(jobs, trial, out / f"{args.model}.jsonl")
    finally:
        write_meta()
    print(f"{n}개 실행, 전체 {len(jobs)}개: {out / (args.model + '.jsonl')}")


if __name__ == "__main__":
    main()
