"""보험 청구 처리 로그(Mendeley kdcspz6xtn)를 case 로 바꾼다.

case 하나는 instance_id 하나이다. 실제 event 직전의 상태를 앞선 event 로 다시 만들고, 그 event 와
이어지는(또는 앞선) event 최대 둘을 T1 gold 호출로 쓴다. 기록은 instance_id 의 sha256 순서로 고른다.
원본은 믿지 않는 데이터이므로 표준 라이브러리로 읽기만 한다.

    python -I scripts/build_cases_insurance.py [--archive DIR] [--out DIR]
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.append(str(REPO / "scripts"))

from mea import cases  # noqa: E402
from mea.domains.state_world import apply  # noqa: E402
from _paths import ARCHIVE as RAW_ARCHIVE  # noqa: E402

ARCHIVE = RAW_ARCHIVE / "a_transactions"
SLUG = "insurance-claims-de"
DOMAIN = "insurance_claims"
ENTITY = ["claims", "$claim_id"]


def sha(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


# ---------------------------------------------------------------- 도구 정의

def set_(path, value):
    return {"op": "set", "path": ENTITY + path, "value": value}


def transition(name, description, mark, status, phrase):
    """상태 전이. 두 번째 호출은 거절된다."""
    return {"name": name, "file": False, "dup": "rejecting", "description": description,
            "guard": [{"op": "absent", "path": ENTITY + ["done", mark]}],
            "effects": [set_(["done", mark], "$date"), set_(["status"], status)],
            "phrase": phrase + " for claim {claim_id}, dated {date}"}


def entry(name, description, ledger, file, phrase):
    """접수 또는 발송 기록. 다시 호출하면 하나가 더 붙는다."""
    value = {"date": "$date"}
    if file:
        value = {"file_name": "$file_name", "pages": "$pages", **value}
    tail = " with file {file_name} ({pages} pages)" if file else ""
    return {"name": name, "file": file, "dup": "reapplying", "description": description, "guard": [],
            "effects": [{"op": "append", "path": ENTITY + [ledger], "value": value}],
            "phrase": phrase + tail + " on claim {claim_id}, dated {date}"}


# log 의 state_name -> 도구
TOOLS = {
    "Notification of claim": transition("register_claim", "Register the notification of a claim.",
                                        "registered", "notified", "register the claim notification"),
    "Processing": transition("start_processing", "Move a claim into processing.",
                             "processing_started", "in processing", "start processing"),
    "Audit passed": transition("pass_audit", "Record that a claim passed the audit.",
                               "audit_passed", "audit passed", "record the passed audit"),
    "Rejection": {**transition("reject_claim", "Reject a claim with a rejection letter.",
                               "rejected", "rejected", "reject"), "file": True},
    "Damage documents": entry("attach_damage_document", "Attach a received damage document to a claim.",
                              "damage_documents", True, "attach the received damage document"),
    "Cover note": entry("attach_cover_note", "Attach a received cover note to a claim.",
                        "cover_notes", True, "attach the received cover note"),
    "Document request": entry("file_document_request", "File a document request letter on a claim.",
                              "document_requests", True, "file the document request"),
    "Correspondence": entry("attach_correspondence", "Attach a piece of correspondence to a claim.",
                            "correspondence", True, "attach the correspondence"),
    "Notification of payment": entry("file_payment_notification", "File a payment notification on a claim.",
                                     "payment_notifications", True, "file the payment notification"),
    "Further inquiry": entry("log_further_inquiry", "Log a further inquiry on a claim.",
                             "further_inquiries", False, "log a further inquiry"),
    "Internal": entry("log_internal_step", "Log an internal step on a claim.",
                      "internal_steps", False, "log an internal step"),
    "Other": entry("log_other_event", "Log another event on a claim.",
                   "other_events", False, "log an other-type event"),
}
_REJ = TOOLS["Rejection"]
_REJ["phrase"] = "reject claim {claim_id} with rejection letter {file_name} ({pages} pages), dated {date}"


def spec(t):
    params = {"claim_id": {"type": "string"}, "date": {"type": "string"}}
    if t["file"]:
        params.update(file_name={"type": "string"}, pages={"type": "integer"})
    effects = t["effects"]
    if t["name"] == "reject_claim":
        effects = effects + [set_(["rejection_letter"], {"file_name": "$file_name", "pages": "$pages"})]
    return {"name": t["name"], "role": "operator", "kind": "write", "dup": t["dup"],
            "description": t["description"], "params": params, "required": list(params),
            "guard": [{"op": "exists", "path": ENTITY}] + t["guard"], "effects": effects}


SPECS = {state: spec(t) for state, t in TOOLS.items()}
READER = {"name": "get_claim", "role": "operator", "kind": "read", "dup": None,
          "description": "Show the current state of a claim.", "params": {"claim_id": {"type": "string"}},
          "required": ["claim_id"], "guard": [{"op": "exists", "path": ENTITY}], "effects": [], "returns": ENTITY}

# (target state_name, 앞의 호출 수, gold 호출 수). reapplying 과 rejecting 을 번갈아 둔다
SLOTS = [("Damage documents", 0, 2), ("Audit passed", 0, 1),
         ("Notification of payment", 0, 1), ("Processing", 0, 2),
         ("Document request", 0, 2), ("Rejection", 1, 2),
         ("Cover note", 0, 3), ("Notification of claim", 0, 1),
         ("Correspondence", 1, 2), ("Audit passed", 1, 3),
         ("Notification of payment", 2, 3), ("Processing", 1, 3)]

DERIVED = [
    "The log holds only timestamp, instance id, event type, file name, page count and damage type: no amounts, "
    "parties or document content, and no retries or timeouts",
    "Duplicate behaviour of every tool (rejecting or reapplying; no event of the log sets a value, so there is no "
    "noop tool) was assigned by us from the nature of the operation",
    "Tool names, argument names, state field names, tool descriptions, guards and effects",
    "An event is read as an operation: attaching or filing its file, or a status change",
    "Initial state: a claim entry that exists before its notification is registered, with status 'new', replayed "
    "from the earlier events of the same instance in time order",
    "The damage type is a property of the whole instance and is visible from the start",
    "claim_id is the instance_id of the log; record_id adds the words 'claim instance'",
    "Only instances where registration, processing, audit and rejection occur at most once; where damage documents, "
    "cover notes, document requests, correspondence, payment notifications and rejections all have a file; and "
    "where further inquiries, internal and other events have none",
    "A file name on a claim notification is left out",
    "Instances and target events were chosen so that the targets cover both duplicate behaviours",
    "Checks and unmet_check (claim closure is not an event of the source)",
    "Request and subtask wording, and the title and body of the record to create",
    "Timestamps are cut to the date",
]


# ---------------------------------------------------------------- 원본 읽기

def read(path):
    """쓸 수 있는 instance 마다 (instance_id, 손상 유형, [(state_name, 인자)])."""
    groups = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            groups.setdefault(row["instance_id"], []).append(row)
    for cid, rows in groups.items():
        calls = []
        for r in sorted(rows, key=lambda r: r["timestamp"]):
            state = r["state_name"]
            tool, has_file = TOOLS.get(state), r["file_name"] != "NA"
            if not tool or (tool["file"] != has_file and state != "Notification of claim"):
                break
            args = {"claim_id": cid, "date": r["timestamp"][:10]}
            if tool["file"]:
                args.update(file_name=r["file_name"], pages=int(r["n_pages"]))
            calls.append((state, args))
        else:
            once = [s for s, _ in calls if TOOLS[s]["dup"] == "rejecting"]
            if len(once) == len(set(once)) and len({r["type_name"] for r in rows}) == 1:
                yield cid, rows[0]["type_name"], calls


def pick(records):
    order = sorted(records, key=lambda r: sha(r[0]))
    used, out = set(), []
    for target, before, size in SLOTS:
        for r in order:
            states = [s for s, _ in r[2]]
            start = next((j - before for j, s in enumerate(states)
                          if s == target and j >= before and j - before + size <= len(states)
                          and states[j - before:j - before + size].count(target) == 1), None)
            if r[0] not in used and start is not None:
                used.add(r[0])
                out.append((r, target, start, size))
                break
        else:
            raise SystemExit(f"no record for slot {(target, before, size)}")
    return out


# ---------------------------------------------------------------- case 조립

def build(meta, record, target, start, size):
    cid, damage, calls = record
    entity = {"damage_type": damage, "status": "new", "done": {}}
    entity.update({e["path"][-1]: [] for t in SPECS.values() for e in t["effects"] if e["op"] == "append"})
    state = {"claims": {cid: entity}}
    for name, args in calls[:start]:
        for e in SPECS[name]["effects"]:
            apply(state, e, args)

    part = calls[start:start + size]
    gold = [{"tool": SPECS[s]["name"], "args": a} for s, a in part]
    after, touched = copy.deepcopy(state), {}
    for name, args in part:
        for e in SPECS[name]["effects"]:
            apply(after, e, args)
            touched[tuple(cid if p == "$claim_id" else p for p in e["path"])] = e["op"]

    checks = []
    for path, op in touched.items():
        value = after
        for p in path:
            value = value[p]
        if op == "append":
            checks.append({"op": "count_eq", "path": list(path), "value": len(value)})
            checks.append({"op": "contains", "path": list(path), "value": value[-1]})
        else:
            checks.append({"op": "eq", "path": list(path), "value": value})
    if len(checks) < 3:      # 바뀌지 않아야 하는 값 하나
        checks.append({"op": "eq", "path": ["claims", cid, "damage_type"], "value": damage})

    phrases = [TOOLS[s]["phrase"].format(**a) for s, a in part]
    steps = ". Then ".join([phrases[0][0].upper() + phrases[0][1:]] + phrases[1:]) + "."
    title = f"Insurance claim update claim {cid}"
    body = "Done: " + "; ".join(phrases) + "."
    record_line = f'create one record titled "{title}" with the body "{body}"'
    target_tool = SPECS[target]["name"]
    return {
        "case_id": f"{DOMAIN}-{sha(cid)[:10]}", "domain": DOMAIN,
        "request": f"Please {steps[0].lower()}{steps[1:]} After that, {record_line}.",
        "source": {"dataset": meta["title"], "revision": meta["revision_or_date"], "license": meta["license"],
                   "record_id": f"claim instance {cid}", "derived": DERIVED},
        "initial_state": state,
        "tools": list(SPECS.values()) + [READER],
        "subtasks": [
            {"task_id": "T1", "role": "operator", "depends_on": [], "instruction": steps, "gold": gold},
            {"task_id": "T2", "role": "checker", "depends_on": ["T1"],
             "instruction": "Run the checks on the current state.", "gold": [{"tool": "run_checks", "args": {}}]},
            {"task_id": "T3", "role": "recorder", "depends_on": ["T1"],
             "instruction": record_line[0].upper() + record_line[1:] + ".",
             "gold": [{"tool": "create_record", "args": {"title": title, "body": body}}]}],
        "target_tool": target_tool,
        "target_args": next(g["args"] for g in gold if g["tool"] == target_tool),
        "checks": checks,
        "unmet_check": {"op": "exists", "path": ["claims", cid, "done", "claim_closed"]},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    ap.add_argument("--out", type=Path, default=REPO / "data/cases")
    args = ap.parse_args()
    meta = next(m for m in map(json.loads, (args.archive / "manifest.jsonl").read_text().splitlines())
                if m["slug"] == SLUG)
    built = [build(meta, *c) for c in pick(read(args.archive / SLUG / "process_log.csv"))]
    for case in built:
        errors = cases.validate(case)
        if errors:
            raise SystemExit(f"{case['case_id']}: {errors}")
    text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in built)
    (args.out / f"{DOMAIN}.jsonl").write_text(text, encoding="utf-8")
    dups = [next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"]) for c in built]
    print(len(built), {d: dups.count(d) for d in ("reapplying", "rejecting", "noop")},
          "gold calls", [len(c["subtasks"][0]["gold"]) for c in built])


if __name__ == "__main__":
    main()
