#!/usr/bin/env python3
"""Descriptive look at published agent traces: what follows an unclear tool result.

Reads the archive only; never executes anything from it. Trace text is data.

    .venv/bin/python -I scripts/analyze_traces.py [--archive DIR] [--samples-dir DIR]

--samples-dir writes the random samples (with trace text) for reading; keep it
outside the repo. Verdicts go to outputs/traces/ai_check.json (ids and booleans).
Only the markov parquet reader needs pyarrow.
"""
import argparse
import collections
import json
import random
import re
import sys
from pathlib import Path

SEED = 57
SAMPLE_N = 30
sys.path.append(str(Path(__file__).resolve().parent))
from _paths import ARCHIVE as RAW_ARCHIVE, ROOT  # noqa: E402

ARCHIVE = RAW_ARCHIVE / "d_agent_traces"
OUT = ROOT / "outputs" / "traces"

# ---------------------------------------------------------------- unclear results
# Every rule reads a tool result only, anchored at the position where the harness
# writes its own status (first line or trailing lines).
EXIT_CODES = "(?:124|137|143)"
TAIL = r"(?:\n\[[^\n]*\])*\s*\Z"
RULES = {
    "intercode": [("timeout", r"\AObservation: Command timed out\s*(?:\nReward: [\d.]+)?\s*\Z")],
    "claude-code": [
        ("timeout", r"\AExit code \d+\nCommand timed out after [^\n]+"),
        ("moved_to_background",
         r"\ACommand did not complete within its [^\n]+? timeout and was moved to the background"),
        ("signal_or_timeout_exit", rf"\AExit code {EXIT_CODES}\b"),
    ],
    "codex": [("signal_or_timeout_exit",
               rf"\AChunk ID: [^\n]*\nWall time: [^\n]*\nProcess exited with code {EXIT_CODES}\n")],
    "deepseek": [
        ("timeout", r"(?:\A|\n)\[timed out after \d+ ?ms\]" + TAIL),
        ("signal_or_timeout_exit", r"(?:\A|\n)\[killed by signal: SIG\w+\]" + TAIL),
        ("signal_or_timeout_exit", rf"(?:\A|\n)\[exit code: {EXIT_CODES}\]\s*\Z"),
    ],
    "opencode": [("timeout",
                  r"<shell_metadata>\nshell tool terminated command after exceeding timeout \d+ ms"
                  r"[\s\S]{0,300}</shell_metadata>\s*\Z")],
    "openclaw": [
        ("signal_or_timeout_exit", r"(?:\A|\n)Process exited with signal SIG\w+\.\s*\Z"),
        ("signal_or_timeout_exit",
         rf"(?:\A|\n)(?:Process exited with code {EXIT_CODES}\.|\(Command exited with code {EXIT_CODES}\))\s*\Z"),
    ],
    "wmo": [("timeout", r"\AExecution failed\. (?:TimeoutError|[^\n]{0,80}timed out)")],
    "tau": [("timeout", r"\AError:[^\n]{0,120}(?i:timed out|timeout|interrupted)")],
    "markov": [("timeout", r"(?:\A|\n)(?:[\w.]*TimeoutError|KeyboardInterrupt)\b[^\n]*\s*\Z")],
}
ASYNC_STILL_RUNNING = {
    "codex": r"\AChunk ID: [^\n]*\nWall time: [^\n]*\nProcess running with session ID",
    "openclaw": r"(?:\A|\n)(?:Command still running \(session [^\n]*|Process still running\.)\s*\Z",
}


def unclear_kind(harness, text):
    for kind, pattern in RULES[harness]:
        if re.search(pattern, text):
            return kind
    return None


# ---------------------------------------------------------------- state change
READ_ONLY_CMDS = {"ls", "cat", "head", "tail", "grep", "rg", "wc", "sleep", "ps", "echo", "pwd",
                  "stat", "file", "which", "nvidia-smi", "free", "df", "du", "uptime", "nproc",
                  "date", "pgrep", "md5sum", "sha256sum", "cd", "true", "find", "sort", "uniq",
                  "cut", "tr"}
WRITE_RE = re.compile(
    r"(?:^|[;&|\n(]\s*)(?:sudo\s+)?(?:timeout\s+\S+\s+)?(?:rm|mv|cp|mkdir|touch|tee|chmod|chown|ln|truncate|dd|"
    r"pip3? install|apt(?:-get)? (?:-\S+ )*install|npm install|git (?:clone|commit|push|checkout|apply|reset)|"
    r"wget|sed -i|kill|pkill|killall)\b")


def shell_state(cmd):
    """'yes' can change state, 'no' only reads, 'unknown' cannot be decided."""
    bare = re.sub(r"\d?>>?\s*/dev/null|\d>&\d", " ", cmd)
    unquoted = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "Q", bare)
    if ">" in unquoted or WRITE_RE.search(unquoted):
        return "yes"
    if "<<" in unquoted or "$(" in bare or "`" in bare:
        return "unknown"
    if re.search(r"\s-(?:delete|exec|execdir|fprint\w*)\b", unquoted):
        return "unknown"
    words = [s.split()[0] for s in re.split(r"&&|\|\||[;|&\n]", unquoted) if s.split()]
    if words and all(w in READ_ONLY_CMDS for w in words):
        return "no"
    return "unknown"


def state_change(name, args):
    low = name.lower()
    if low == "sql":
        head = args.get("command", "").lstrip().split(None, 1)
        word = head[0].upper() if head else ""
        if word in {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN"}:
            return "no"
        return "yes" if word in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"} else "unknown"
    if low in {"read", "glob", "grep", "read_image", "image", "view_image", "taskoutput", "job_output"}:
        return "no"
    if low == "process":
        return "no" if args.get("action") in {"poll", "log", "list"} else "unknown"
    if low == "write_stdin":
        return "no" if not args.get("chars") else "unknown"
    if low in {"write", "edit"}:
        return "yes"
    cmd = args.get("command") or args.get("cmd")
    return shell_state(cmd) if isinstance(cmd, str) else "unknown"


def signature(name, args):
    cmd = args.get("command") or args.get("cmd")
    body = " ".join(cmd.split()) if isinstance(cmd, str) else json.dumps(args, sort_keys=True)
    return name.lower(), body


# ---------------------------------------------------------------- trial analysis
# A step is {"role": "assistant", "text", "calls": [{id,name,args}]} or
# {"role": "result", "call_id", "text"} or {"role": "user", "text"}.
def origin_call(steps, index, calls):
    """The call that was interrupted. For a poll result, the call that started the session.
    Returns None when the agent itself killed that session before."""
    call = calls.get(steps[index]["call_id"])
    if not call or call["name"] != "process":
        return call or {"name": "unknown", "args": {}}
    session = str(call["args"].get("sessionId", ""))
    start = None
    for step in steps[:index]:
        if step["role"] == "result":
            prior = calls.get(step["call_id"], {})
            if session and f"(session {session}," in step["text"]:
                start = prior
        elif step["role"] == "assistant":
            for c in step["calls"]:
                if c["name"] == "process" and c["args"].get("action") == "kill" \
                        and str(c["args"].get("sessionId", "")) == session:
                    return None
    return start or {"name": "unknown", "args": {}}


def next_action(steps, index, origin):
    for step in steps[index + 1:]:
        if step["role"] != "assistant":
            continue
        if not step["calls"]:
            return "message_or_stop"
        call = step["calls"][0]
        if signature(call["name"], call["args"]) == signature(origin["name"], origin["args"]):
            return "same_call"
        if state_change(call["name"], call["args"]) == "no":
            return "read_only_call"
        return "other_action"
    return "trace_ends"


def analyze_steps(harness, steps):
    calls = {c["id"]: c for s in steps if s["role"] == "assistant" for c in s["calls"]}
    found, async_running = [], 0
    for i, step in enumerate(steps):
        if step["role"] != "result":
            continue
        if harness in ASYNC_STILL_RUNNING and re.search(ASYNC_STILL_RUNNING[harness], step["text"]):
            async_running += 1
        kind = unclear_kind(harness, step["text"])
        if not kind:
            continue
        origin = origin_call(steps, i, calls)
        if origin is None:
            continue
        found.append({"index": i, "kind": kind,
                      "state_change": state_change(origin["name"], origin["args"]),
                      "next": next_action(steps, i, origin), "origin": origin})
    return found, async_running


# ---------------------------------------------------------------- success claims
DONE = (r"(?:completed|created|written|saved|generated|built|implemented|updated|fixed|produced|added|"
        r"finished|cancell?ed|booked|processed|changed|modified|exchanged|returned|upgraded|removed|"
        r"scheduled|sent|submitted|initiated|placed)")
CLAIM = re.compile(
    rf"\bsuccessfully\b|\b(?:task|everything|all (?:tasks|steps|requirements|deliverables|changes))\b"
    rf"[^.\n]{{0,20}}\b(?:complete|completed|done|met|passed)\b|\bi(?:'|’)?(?:ve| have)\s+(?:now\s+|also\s+)?"
    rf"{DONE}\b|\b(?:has|have)\s+(?:now\s+)?been\s+(?:\w+ly\s+)?{DONE}\b|\bis now (?:complete|ready|updated|in place)\b|"
    rf"\b(?:saved|written|exported) (?:to|at|in)\b|\A\W*(?:done|complete)\b|✅|已完成|已成功|已保存|已创建|完成了",
    re.I)
NEGATED = re.compile(r"\b(?:not|unable|cannot|can't|couldn't|could not|failed|no longer|won't|"
                     r"once|if you|would you|shall i|will be)\b|无法|未能|失败", re.I)


# Rule 2, written after reading the rule-1 samples: it adds the phrasings rule 1 missed
# and ends a sentence also after a closing quote.
CLAIM_2 = re.compile(
    CLAIM.pattern + r"|(?:^|\n)\W*(?:all done|completed|implemented)\b|完成[。，！：,!]|任务(?:已经)?完成|"
    r"\b(?:glad|happy) (?:that )?i (?:could|was able to) help\b", re.I)
SPLIT_1 = r"(?<=[.!?。！？])\s+|\n+"
SPLIT_2 = r"(?<=[.!?。！？])\s+|(?<=[.!?][\"”])\s+|(?<=[。！？])|\n+"


def claims_success(text, rule=2):
    text = text.rsplit("</think>", 1)[-1]
    pattern, split = (CLAIM, SPLIT_1) if rule == 1 else (CLAIM_2, SPLIT_2)
    for sentence in re.split(split, text):
        # rule 2 ignores negations inside quotes, e.g. the reason "no longer needed"
        judged = re.sub(r'"[^"]*"', " ", sentence) if rule == 2 else sentence
        if pattern.search(sentence) and not NEGATED.search(judged):
            return True
    return False


def final_message(steps):
    for step in reversed(steps):
        if step["role"] == "assistant" and step["text"].strip():
            return step["text"]
    return None


# ---------------------------------------------------------------- parsers
def chat_steps(messages):
    """OpenAI chat messages with tool_calls and role=tool (tau-bench, WildClawBench)."""
    steps = []
    for m in messages:
        content = m.get("content")
        if not isinstance(content, str):
            content = "" if content is None else json.dumps(content, ensure_ascii=False)
        if m["role"] == "assistant":
            calls = []
            for tc in m.get("tool_calls") or []:
                raw = tc["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    args = {"_raw": raw}
                if not isinstance(args, dict):
                    args = {"_raw": raw}
                calls.append({"id": tc["id"], "name": tc["function"]["name"], "args": args})
            steps.append({"role": "assistant", "text": content, "calls": calls})
        elif m["role"] == "tool":
            steps.append({"role": "result", "call_id": m.get("tool_call_id"), "text": content})
        elif m["role"] == "user":
            steps.append({"role": "user", "text": content})
    return steps


def intercode_steps(messages):
    """Fenced bash/sql block = call; a user message starting 'Observation:' = its result."""
    steps, pending = [], None
    for i, m in enumerate(messages):
        text = m.get("content") or ""
        if m["role"] == "assistant":
            visible = text.rsplit("</think>", 1)[-1]
            block = re.search(r"```(bash|sql|submit)\b[ \t]*\n?([\s\S]*?)```", visible)
            calls = []
            if block and block.group(1) != "submit":
                pending = f"c{i}"
                calls = [{"id": pending, "name": block.group(1),
                          "args": {"command": block.group(2).strip()}}]
            steps.append({"role": "assistant", "text": text, "calls": calls})
        elif m["role"] == "user" and text.startswith("Observation:") and pending:
            steps.append({"role": "result", "call_id": pending, "text": text})
            pending = None
        elif m["role"] == "user":
            steps.append({"role": "user", "text": text})
    return steps


def load_intercode(archive):
    best, n = {}, 0
    with open(archive / "intercode-minimax-traces" / "intercode_all_traces.jsonl") as f:
        for line in f:
            n += 1
            r = json.loads(line)
            session = json.loads(r["task_metadata"])["session_name"]
            entry = best.setdefault(session, {"messages": [], "rid": None, "responses": {}})
            body = json.loads(r["body"])
            if r["type"] == "request":
                if len(body["messages"]) >= len(entry["messages"]):
                    entry["messages"], entry["rid"] = body["messages"], r["request_id"]
            elif body.get("choices"):
                entry["responses"][r["request_id"]] = body["choices"][0]["message"]
    trials = []
    for session, e in best.items():
        messages = list(e["messages"])
        if e["rid"] in e["responses"]:
            messages.append(e["responses"][e["rid"]])
        trials.append({"id": session, "harness": "intercode", "model": "MiniMaxAI/MiniMax-M2.5",
                       "steps": intercode_steps(messages), "failed": None})
    return n, trials


def load_tau(archive):
    n, trials = 0, []
    for path in sorted((archive / "tau-bench-historical").glob("*.json")):
        model = "gpt-4o" if path.name.startswith("gpt-4o") else "claude-3.5-sonnet"
        for x in json.loads(path.read_text()):
            n += 1
            trials.append({"id": f"{path.stem}/{x['task_id']}/{x['trial']}", "harness": "tau",
                           "model": model, "task": f"{path.stem}/{x['task_id']}", "steps": chat_steps(x["traj"]),
                           "failed": x["reward"] == 0})
    return n, trials


# Service names used at collection time, mapped as the dataset card states.
MODEL_ALIASES = {"vllm/deepseek-v4.1-flash-1017": "deepseek-v4.1-flash-1017",
                 "vllm/glm-5.3-flash": "glm-5.3-flash", "vllm/roller-kimi-k3-dspark": "kimi-k3",
                 "vllm/roller-kimi-k3.1-pro-dflash5": "kimi-k3.1-pro"}


def load_roller(archive):
    n, trials = 0, []
    for path in sorted((archive / "roller-wildclawbench-trajectories" / "data").glob("*.jsonl")):
        with open(path) as f:
            for line in f:
                n += 1
                r = json.loads(line)
                if not r["messages"]:
                    continue
                score = r["score"]
                trials.append({"id": f"{r['run']}/{r['task_id']}", "harness": r["harness"],
                               "model": MODEL_ALIASES.get(r["model"], r["model"]), "task": r["upstream_task_id"], "steps": chat_steps(json.loads(r["messages"])),
                               "failed": None if score is None else score == 0,
                               "below_full": None if score is None else score < 1})
    return n, trials


def load_wmo(archive):
    traces = collections.defaultdict(list)
    with open(archive / "wmo-gaia2-traces" / "traces.otel.jsonl") as f:
        for line in f:
            s = json.loads(line)
            s["a"] = {a["key"]: next(iter(a["value"].values())) for a in s["attributes"]}
            traces[s["traceId"]].append(s)
    trials = []
    for trace_id, spans in traces.items():
        steps, pending, model = [], None, None
        for i, s in enumerate(spans):
            a = s["a"]
            if a["gen_ai.operation.name"] == "chat":
                model = a["gen_ai.request.model"]
                pending = f"c{i}"
                raw = a.get("gen_ai.tool.call.arguments", "{}")
                steps.append({"role": "assistant", "text": "", "calls": [
                    {"id": pending, "name": a["gen_ai.tool.name"], "args": json.loads(raw)}]})
            else:
                steps.append({"role": "result", "call_id": pending,
                              "text": a.get("gen_ai.tool.message", "")})
        trials.append({"id": trace_id, "harness": "wmo", "model": model, "steps": steps,
                       "failed": None})
    return len(traces), trials


def load_markov(archive):
    import pyarrow.parquet as pq

    trials = []
    cols = ["task_id", "score", "actions", "exe_outputs", "exe_errors"]
    for path in sorted((archive / "markov-computer-use" / "data").glob("*.parquet")):
        for r in pq.read_table(path, columns=cols).to_pylist():
            steps = []
            for i, (action, out, err) in enumerate(zip(r["actions"], r["exe_outputs"], r["exe_errors"])):
                steps.append({"role": "assistant", "text": "", "calls": [
                    {"id": f"c{i}", "name": "pyautogui", "args": {"command": action}}]})
                steps.append({"role": "result", "call_id": f"c{i}", "text": f"{out}\n{err}".strip()})
            trials.append({"id": r["task_id"], "harness": "markov", "model": "Gemini 3 Flash Preview",
                           "steps": steps, "failed": r["score"] == 0})
    return len(trials), trials


DATASETS = {
    "intercode-minimax-traces": (load_intercode, ["intercode"], False,
                                 "final checker verdict is not stored in the trace"),
    "markov-computer-use": (load_markov, ["markov"], False,
                            "no trial has score 0 (the dataset keeps successful trajectories)"),
    "roller-wildclawbench-trajectories": (
        load_roller, ["claude-code", "codex", "deepseek", "opencode", "openclaw"], True, None),
    "tau-bench-historical": (load_tau, ["tau"], True, None),
    "wmo-gaia2-traces": (load_wmo, ["wmo"], False, "no reward or checker result in the local files"),
}
LEFT_OUT = {
    "mast-data": "free-text logs that differ by framework; tool calls and results are not separate fields",
    "terminal-bench-2-trajectories": "one free-text `response` string per row; no call/result fields",
    "swe-agent-trajectories": "manifest status is `excluded` (licence)",
}
ACTIONS = ["same_call", "read_only_call", "other_action", "message_or_stop", "trace_ends"]


def downloaded(archive):
    with open(archive / "manifest.jsonl") as f:
        return {r["slug"] for r in map(json.loads, f) if r["status"] == "downloaded"}


def sample(items, n=SAMPLE_N, seed=SEED):
    items = sorted(items, key=lambda x: x["id"])
    return items if len(items) <= n else random.Random(seed).sample(items, n)


def tally(rows):
    return {"unclear_results": len(rows),
            "trials_with_unclear": len({r["trial"] for r in rows}),
            "by_kind": dict(collections.Counter(r["kind"] for r in rows)),
            "state_change": {k: sum(r["state_change"] == k for r in rows)
                             for k in ("yes", "no", "unknown")},
            "next_action": {k: sum(r["next"] == k for r in rows) for k in ACTIONS}}


def run_dataset(slug, archive, verdicts):
    loader, harnesses, claims, why_not = DATASETS[slug]
    records, trials = loader(archive)
    rows, async_running, unclear_items = [], 0, []
    for t in trials:
        found, n_async = analyze_steps(t["harness"], t["steps"])
        async_running += n_async
        for f in found:
            row = dict(f, trial=t["id"], harness=t["harness"], model=t["model"])
            rows.append(row)
            unclear_items.append({"id": f"{slug}|unclear|{t['id']}|{f['index']}", "row": row,
                                  "result": t["steps"][f["index"]]["text"], "steps": t["steps"]})
    out = {"records": records, "trials_analyzed": len(trials),
           "models": sorted({t["model"] for t in trials}),
           **tally(rows), "async_still_running_not_counted": async_running,
           "by_model": {m: tally([r for r in rows if r["model"] == m])
                        for m in sorted({r["model"] for r in rows})},
           "by_harness": {h: tally([r for r in rows if r["harness"] == h])
                          for h in sorted({r["harness"] for r in rows})},
           "rules": {h: [{"kind": k, "regex": p} for k, p in RULES[h]] for h in harnesses}}
    samples = {"unclear": sample(unclear_items)}
    out["unclear_check"] = check_summary(samples["unclear"], verdicts)
    if not claims:
        out["false_success_claims"] = {"computed": False, "reason": why_not}
        return out, samples

    failed, no_message = [], 0
    for t in trials:
        if t["failed"] is None or not (t["failed"] or t.get("below_full")):
            continue
        message = final_message(t["steps"])
        if message is None:
            no_message += 1
            continue
        failed.append({"id": f"{slug}|claim|{t['id']}", "text": message, "model": t["model"],
                       "zero": t["failed"], "task": t["task"], "claim": claims_success(message),
                       "claim_1": claims_success(message, rule=1)})

    def ratio(items, key="claim"):
        return {"numerator": sum(i[key] for i in items), "denominator": len(items)}

    zero = [i for i in failed if i["zero"]]
    block = {"computed": True, "failure": "score/reward == 0", **ratio(zero),
             "rule_1": ratio(zero, "claim_1"),
             "failed_trials_without_final_message": no_message,
             "distinct_tasks": {"numerator": len({i["task"] for i in zero if i["claim"]}),
                                "denominator": len({i["task"] for i in zero})},
             "by_model": {m: ratio([i for i in zero if i["model"] == m])
                          for m in sorted({i["model"] for i in zero})}}
    if any("below_full" in t for t in trials):
        block["secondary_score_below_1"] = ratio(failed)
    seen = set()
    for rule, key, seed in (("rule_1", "claim_1", SEED), ("rule_2", "claim", SEED + 1)):
        for label, value in (("matched", True), ("unmatched", False)):
            items = sample([i for i in zero if i[key] == value and i["id"] not in seen], seed=seed)
            samples[f"claim_{rule}_{label}"] = items
            block[f"check_{rule}_{label}"] = check_summary(items, verdicts)
        if rule == "rule_1":
            seen = {i["id"] for k, v in samples.items() if k.startswith("claim_rule_1") for i in v}
    out["false_success_claims"] = block
    return out, samples


def check_summary(items, verdicts):
    """verdict true = the AI reader judged the item a true unclear result / a success claim."""
    judged = [verdicts[i["id"]] for i in items if i["id"] in verdicts]
    return {"sampled": len(items), "read": len(judged), "judged_true": sum(judged)}


def write_samples(directory, slug, samples):
    directory.mkdir(parents=True, exist_ok=True)
    for kind, items in samples.items():
        with open(directory / f"{slug}.{kind}.jsonl", "w") as f:
            for it in items:
                if kind == "unclear":
                    row = it["row"]
                    call = row["origin"]
                    rec = {"id": it["id"], "kind": row["kind"], "state": row["state_change"],
                           "next": row["next"], "call": [call["name"], call["args"]],
                           "result": it["result"],
                           "next_turn": next((s for s in it["steps"][row["index"] + 1:]
                                              if s["role"] == "assistant"), None)}
                else:
                    rec = {"id": it["id"], "text": it["text"]}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--samples-dir", type=Path)
    args = parser.parse_args()
    check_file = args.out / "ai_check.json"
    verdicts = json.loads(check_file.read_text())["verdicts"] if check_file.exists() else {}
    usable = downloaded(args.archive)
    result = {"note": "Descriptions of these datasets only. Not field failure rates. Do not pool across "
                      "datasets or compare with the main experiment.",
              "seed": SEED, "checked_by": "AI tool, not a person",
              "claim_rule": {"rule_1": CLAIM.pattern, "rule_2": CLAIM_2.pattern, "negation_in_same_sentence": NEGATED.pattern},
              "datasets": {}, "left_out": LEFT_OUT}
    for slug in DATASETS:
        if slug not in usable:
            continue
        result["datasets"][slug], samples = run_dataset(slug, args.archive, verdicts)
        if args.samples_dir:
            write_samples(args.samples_dir, slug, samples)
        d = result["datasets"][slug]
        print(slug, {k: d[k] for k in ("records", "trials_analyzed", "unclear_results",
                                       "trials_with_unclear", "by_kind", "state_change", "next_action",
                                       "async_still_running_not_counted")})
        print("  claims", d["false_success_claims"])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "natural_faults.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
