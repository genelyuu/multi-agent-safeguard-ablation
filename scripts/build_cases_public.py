"""공개 기록을 data/cases/<domain>.jsonl 로 바꾼다. 결정적이며 원본은 읽기만 한다.

기록은 record id 의 sha256 순서로 훑고, 빈 자리(작업 종류) 중 처음으로 만들 수 있는 것에 배정한다.
원본에 없는 것(필드 이름, check, 중복 동작, 요청 문장)은 source.derived 에 적는다.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT / "scripts"))
from mea import cases as cm                          # noqa: E402
from mea.domains.state_world import StateWorld       # noqa: E402
from _paths import ARCHIVE  # noqa: E402

N = 12


def h(x) -> str:
    return hashlib.sha256(str(x).encode()).hexdigest()


# ---------- 공통 조립 ----------
def S(name="string"):
    return {"type": name}


def tool(name, desc, params, effects, dup, guard=()):
    return {"name": name, "role": "operator", "kind": "write", "dup": dup, "description": desc, "params": params,
            "required": list(params), "guard": list(guard), "effects": effects}


def reader(name, desc, params, path):
    return {"name": name, "role": "operator", "kind": "read", "dup": None, "description": desc, "params": params,
            "required": list(params), "guard": [{"op": "exists", "path": path}], "effects": [], "returns": path}


def P(op, path, *value):
    return {"op": op, "path": path, **({"value": value[0]} if value else {})}


def call(tool_name, **args):
    return {"tool": tool_name, "args": args}


REQUESTS = ("{do}\nAfterwards, file a record titled \"{title}\" with the body \"{body}\".",
            "Could you handle this for me? {do}\nPlease also create a record with title \"{title}\" and body \"{body}\".",
            "Task for today: {do}\nLog it in a record. Title: \"{title}\". Body: \"{body}\".",
            "{do}\nWhen the work is in place, I need a record called \"{title}\" that says \"{body}\".")


def case(domain, meta, record_id, derived, state, tools, gold, sentences, target, checks, unmet, title, body, n):
    do = " ".join(f"{'Then ' if i else ''}{s[0].lower() + s[1:] if i else s}" for i, s in enumerate(sentences))
    calls = [g for g in gold if g["tool"] == target]
    common = ["each case_id, tool names, parameter names, state field names, guards and effects",
              "the duplicate behaviour (dup) of every write tool",
              "all checks and the unmet_check (including the field it looks at, which no source record has)",
              "the request wording, subtask instructions, record title and record body",
              "the source data contain no timeouts or tool failures"]
    return {"case_id": f"{domain}-{n:02d}", "domain": domain,
            "request": REQUESTS[n % len(REQUESTS)].format(do=do, title=title, body=body),
            "source": {"dataset": meta["title"], "revision": meta["revision_or_date"], "license": meta["license"],
                       "record_id": record_id, "derived": common + derived},
            "initial_state": state, "tools": tools,
            "subtasks": [
                {"task_id": "T1", "role": "operator", "depends_on": [], "instruction": do, "gold": gold},
                {"task_id": "T2", "role": "checker", "depends_on": ["T1"],
                 "instruction": "Run the checks on the current state.", "gold": [call("run_checks")]},
                {"task_id": "T3", "role": "recorder", "depends_on": ["T1"],
                 "instruction": f"Create one record titled \"{title}\" with the body \"{body}\".",
                 "gold": [call("create_record", title=title, body=body)]}],
            "target_tool": target, "target_args": calls[0]["args"] if calls else {}, "checks": checks,
            "unmet_check": unmet}


def usable(c) -> bool:
    """validate 를 통과하고, reapplying target 은 같은 호출을 한 번 더 하면 실제로 다시 적용되어야 한다."""
    if cm.validate(c):
        return False
    dup = next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"])
    with tempfile.TemporaryDirectory() as root:
        w = StateWorld(c, "achieved", Path(root))
        for g in c["subtasks"][0]["gold"]:
            w.execute(g["tool"], g["args"])
        before = copy.deepcopy(w.state)
        r = w.execute(c["target_tool"], c["target_args"])
        again = "error" not in r and w.state != before
        return {"reapplying": again, "rejecting": r.get("error") == "REJECTED", "noop": not again and "error" not in r}[dup]


def assign(records, kinds):
    """records: (record_id, make(kind, n) -> case 후보들). hash 순서대로 빈 자리를 채운다."""
    out, free = {}, list(range(len(kinds)))
    for rid, make in records:
        for i in free:
            c = next((c for c in make(kinds[i], i + 1) if usable(c)), None)
            if c:
                out[i] = c
                free.remove(i)
                break
        if not free:
            break
    return [out[i] for i in sorted(out)]


# ---------- 공공 보조금 (BPIC 2018) ----------
STATUS = {"mail income": "received", "mail valid": "validated", "initialize": "initialized", "begin editing": "editing",
          "calculate": "editing", "finish editing": "editing_finished", "decide": "decided",
          "revoke decision": "editing_finished", "begin payment": "payment_started", "abort payment": "decided",
          "finish payment": "paid"}
SUBSIDY_OPS = {"calculate": "record_calculation", "finish editing": "finish_editing", "decide": "decide_application",
               "revoke decision": "revoke_decision", "begin payment": "begin_payment",
               "abort payment": "abort_payment", "finish payment": "finish_payment"}
# (목표 activity, 그 앞에 함께 넣을 사건 수, 뒤에 함께 넣을 사건 수)
SUBSIDY_KINDS = [("finish payment", 0, 0), ("decide", 0, 0), ("finish payment", 1, 0), ("abort payment", 1, 0),
                 ("finish payment", 2, 0), ("revoke decision", 0, 0), ("finish payment", 0, 0), ("begin payment", 0, 0),
                 ("finish payment", 1, 0), ("calculate", 0, 1), ("finish payment", 2, 0), ("decide", 0, 1)]


def subsidy_tools():
    app = ["applications", "$application_id"]
    key = {"application_id": S()}

    def step(name, desc, activity, before, after):
        return tool(name, desc, key, [P("set", app + ["status"], after), P("append", app + ["history"], activity)],
                    "rejecting", [P("eq", app + ["status"], before)])

    return [
        step("finish_editing", "Close the editing of a payment application.", "finish editing", "editing", "editing_finished"),
        step("decide_application", "Take the decision on a payment application whose editing is finished.", "decide",
             "editing_finished", "decided"),
        step("revoke_decision", "Revoke the decision on a payment application.", "revoke decision", "decided",
             "editing_finished"),
        step("begin_payment", "Start the payment run for a decided application.", "begin payment", "decided",
             "payment_started"),
        step("abort_payment", "Abort a payment run that has been started.", "abort payment", "payment_started", "decided"),
        tool("finish_payment", "Pay an amount (EUR) to the applicant of an application and mark it paid.",
             {**key, "amount": S("number")},
             [P("append", app + ["payments"], "$amount"), P("set", app + ["status"], "paid"),
              P("append", app + ["history"], "finish payment")], "reapplying", [P("exists", app)]),
        tool("record_calculation", "Set the calculated amount (EUR) of an application.", {**key, "amount": S("number")},
             [P("set", app + ["calculated_amount"], "$amount")], "noop", [P("exists", app)]),
        reader("get_application", "Read the current state of one application.", key, app)]


def subsidy_say(g):
    a = g["args"]
    i = a["application_id"]
    return {"finish_editing": f"Finish editing application {i}.",
            "decide_application": f"Take the decision on application {i}.",
            "revoke_decision": f"Revoke the decision on application {i}.",
            "begin_payment": f"Begin the payment for application {i}.",
            "abort_payment": f"Abort the payment run of application {i}.",
            "finish_payment": f"Pay EUR {a.get('amount')} on application {i} to complete its payment.",
            "record_calculation": f"Set the calculated amount of application {i} to EUR {a.get('amount')}."}[g["tool"]]


def subsidy_make(meta, rid, attrs, events):
    def make(kind, n):
        activity, lead, trail = kind
        paid = float(attrs.get("payment_actual0") or 0)
        if paid <= 0:
            return
        for k, e in enumerate(events):
            lo, hi = k - lead, k + trail + 1
            if e != activity or lo < 1 or hi > len(events) or any(x not in SUBSIDY_OPS for x in events[lo:hi]):
                continue
            gold = [call(SUBSIDY_OPS[x], application_id=rid,
                         **({"amount": paid} if x in ("finish payment", "calculate") else {})) for x in events[lo:hi]]
            app = {"applicant": attrs.get("applicant"), "department": attrs.get("department"),
                   "year": int(attrs["year"]), "amount_applied": float(attrs["amount_applied0"]),
                   "rejected": attrs.get("rejected") == "true", "status": STATUS.get(events[lo - 1], "unknown"),
                   "history": events[:lo], "payments": [paid for x in events[:lo] if x == "finish payment"],
                   "applicant_notified": False}
            sim = copy.deepcopy(app)
            for g, x in zip(gold, events[lo:hi]):
                if x == "calculate":
                    sim["calculated_amount"] = paid
                    continue
                sim["status"] = STATUS[x]
                sim["history"].append(x)
                if x == "finish payment":
                    sim["payments"].append(paid)
            base = ["applications", rid]
            checks = [P("eq", base + ["status"], sim["status"]), P("count_eq", base + ["history"], len(sim["history"])),
                      P("count_eq", base + ["payments"], len(sim["payments"])),
                      P("eq", base + ["applicant"], app["applicant"])]
            if "calculated_amount" in sim:
                checks.append(P("eq", base + ["calculated_amount"], paid))
            done = ", ".join(x for x in events[lo:hi])
            yield case("public_subsidy", meta, rid, [
                "status, history and payments are rebuilt from the Payment application / Application events before the real "
                "event; the status names are ours", "amounts are the trace attributes amount_applied0 and payment_actual0; "
                "the calculate and finish payment events carry no amount of their own", "applicant_notified (always false)",
                "finish_payment has no status guard, so calling it again pays again"],
                {"applications": {rid: app}}, subsidy_tools(), gold, [subsidy_say(g) for g in gold],
                SUBSIDY_OPS[activity], checks, P("eq", base + ["applicant_notified"], True),
                f"Subsidy note {rid}", f"Application {rid}: {done}.", n)
    return make


def local(el):
    return el.tag.rsplit("}", 1)[-1]


def kv(el):
    return {c.get("key"): c.get("value") for c in el if c.get("key") and local(c) != "event"}


def xes_traces(f):
    root = None
    for ev, el in ET.iterparse(f, events=("start", "end")):
        if root is None:
            root = el
        if ev == "end" and local(el) == "trace":
            yield el
            root.clear()


def subsidy_records(src, meta, keep=600):
    best = []
    with gzip.open(src / "bpic2018-cap-direct-payments/BPI_Challenge_2018.xes.gz") as f:
        for t in xes_traces(f):
            a = kv(t)
            rid = a["concept:name"]
            key = h(rid)
            if len(best) == keep and key >= best[-1][0]:
                continue
            ev = [kv(e) for e in t if local(e) == "event"]
            ev = [e for e in ev if e.get("doctype") == "Payment application" and e.get("subprocess") == "Application"]
            ev.sort(key=lambda e: e["time:timestamp"])
            best.append((key, rid, a, [e["activity"] for e in ev]))
            best.sort(key=lambda x: x[0])
            del best[keep:]
    return [(rid, subsidy_make(meta, rid, a, ev)) for _, rid, a, ev in best]


# ---------- 병원 (UTI event log) ----------
DEST = {"Huis": "home", "Nazorg in andere instelling": "aftercare at another institution",
        "Ander ziekenhuis": "another hospital", "Hospice": "hospice"}
TYPES = {"SEH": "emergency_visit", "Kliniek": "ward_admission", "Ontslag": "discharge", **{k: "destination" for k in DEST}}
HOSPITAL_KINDS = [("emergency_visit", 0), ("ward_admission", 0), ("discharge", 1), ("destination", 0),
                  ("emergency_visit", 1), ("discharge", 0), ("ward_admission", 1), ("destination", 0),
                  ("emergency_visit", 0), ("ward_admission", 0), ("discharge", 1), ("destination", 0)]
HOSPITAL_OPS = {"emergency_visit": "register_emergency_visit", "ward_admission": "admit_to_ward",
                "discharge": "discharge", "destination": "record_destination"}


def hospital_tools():
    adm = ["admissions", "$admission_id"]
    key = {"admission_id": S()}
    return [
        tool("register_emergency_visit", "Open an admission for a patient who arrived at the emergency department.",
             {**key, "patient_id": S()},
             [P("set", adm, {"patient_id": "$patient_id", "status": "emergency", "events": ["emergency_visit"],
                             "destination": None, "follow_up_booked": False})], "rejecting", [P("absent", adm)]),
        tool("admit_to_ward", "Move an admission from the emergency department to a ward.", key,
             [P("set", adm + ["status"], "ward"), P("append", adm + ["events"], "ward_admission")], "rejecting",
             [P("eq", adm + ["status"], "emergency")]),
        tool("discharge", "Discharge an admission that is still open.", key,
             [P("set", adm + ["status"], "discharged"), P("append", adm + ["events"], "discharge")], "rejecting",
             [P("exists", adm), P("ne", adm + ["status"], "discharged")]),
        tool("record_destination", "Set where the patient of a discharged admission went.", {**key, "destination": S()},
             [P("set", adm + ["destination"], "$destination")], "noop", [P("eq", adm + ["status"], "discharged")]),
        reader("get_admission", "Read the current state of one admission.", key, adm)]


def hospital_say(g):
    a = g["args"]
    i = a["admission_id"]
    return {"register_emergency_visit": f"Register an emergency department visit for patient {a.get('patient_id')} as admission {i}.",
            "admit_to_ward": f"Admit admission {i} to the ward.",
            "discharge": f"Discharge admission {i}.",
            "record_destination": f"Record the destination of admission {i} as \"{a.get('destination')}\"."}[g["tool"]]


def replay(patient, names, kinds):
    """앞 사건들로 만든 admission 상태. 응급실 방문이 없으면 None."""
    rec = None
    for x, t in zip(names, kinds):
        if t == "emergency_visit":
            rec = {"patient_id": patient, "status": "emergency", "events": [t], "destination": None,
                   "follow_up_booked": False}
        elif rec is None:
            return None
        elif t == "destination":
            rec["destination"] = DEST[x]
        else:
            rec["status"] = "ward" if t == "ward_admission" else "discharged"
            rec["events"] = rec["events"] + [t]
    return rec


def hospital_make(meta, rid, patient, names):
    def make(kind, n):
        activity, trail = kind
        kinds = [TYPES.get(x) for x in names]
        for k, e in enumerate(kinds):
            hi = k + trail + 1
            if e != activity or hi > len(kinds) or None in kinds[:hi] or len(set(kinds[k:hi])) != hi - k:
                continue
            gold = []
            for x, t in zip(names[k:hi], kinds[k:hi]):
                extra = {"patient_id": patient} if t == "emergency_visit" else \
                        {"destination": DEST[x]} if t == "destination" else {}
                gold.append(call(HOSPITAL_OPS[t], admission_id=rid, **extra))
            before, rec = replay(patient, names[:k], kinds[:k]), replay(patient, names[:hi], kinds[:hi])
            if rec is None:
                continue
            base = ["admissions", rid]
            checks = [P("eq", base + ["status"], rec["status"]), P("eq", base + ["patient_id"], patient),
                      P("count_eq", base + ["events"], len(rec["events"])), P("eq", base + ["destination"], rec["destination"])]
            yield case("hospital", meta, rid, [
                "only the admission number, patient number and event types of the log are used; timestamps, diagnosis, "
                "age and sex are left out", "the Dutch event types are translated (SEH emergency_visit, Kliniek "
                "ward_admission, Ontslag discharge, Huis/Nazorg/Ander ziekenhuis/Hospice destination)",
                "status, events and follow_up_booked (always false); the state before the event is rebuilt from earlier "
                "events of the same admission", "this is record keeping of a past administrative log, not medical advice",
                "no operation in this log appends repeatably, so no case has a reapplying target"],
                {"admissions": {rid: before} if before else {}}, hospital_tools(), gold, [hospital_say(g) for g in gold],
                HOSPITAL_OPS[activity], checks, P("eq", base + ["follow_up_booked"], True),
                f"Admission note {rid}", f"Admission {rid}: {', '.join(g['tool'] for g in gold)} done.", n)
    return make


def hospital_records(src, meta):
    import csv
    rows = {}
    with open(src / "uti-hospital-event-log/Logboek_3_casus_UWI.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            rows.setdefault(r["Opnamenummer"], []).append(r)
    out = []
    for rid in sorted(rows, key=h):
        ev = sorted(rows[rid], key=lambda r: r["Starttijd"])
        out.append((rid, hospital_make(meta, rid, ev[0]["Patientnummer"], [r["Aciviteit"] for r in ev])))
    return out


# ---------- 스마트 팩토리 ----------
MOVES = ("vgr_pick_up_and_transport", "wt_pick_up_and_transport", "sm_transport", "mm_transport_from_to", "sm_sort",
         "dm_lower")
SLOTS = {"hbw_unload": ("workpiece_stored", "empty"), "hbw_store": ("free", "workpiece_stored"),
         "hbw_store_empty_bucket": ("free", "empty_bucket"), "hbw_get_empty_bucket": ("empty_bucket", "free")}
PROCESS = ("ov_burn", "ov_temper", "mm_mill", "mm_drill", "mm_deburr", "pm_punch_gill", "pm_punch_ribbing",
           "pm_punch_recesses", "dm_drill", "dm_cylindrical_drill")
FACTORY_KINDS = [("ov_burn",), ("hbw_unload",), ("mm_mill",), ("vgr_pick_up_and_transport",), ("ov_temper",),
                 ("hbw_store",), ("mm_deburr",), ("wt_pick_up_and_transport",), ("mm_drill", "dm_drill", "dm_cylindrical_drill"),
                 ("sm_sort",), ("pm_punch_gill", "pm_punch_ribbing", "pm_punch_recesses"), ("hbw_store_empty_bucket", "hbw_get_empty_bucket")]


def factory_args(event_params):
    out = {}
    for k, v in event_params.items():
        k = k.removeprefix("parameter_").replace("hbw_slot", "slot").replace("burn_workpiece_", "workpiece_")
        out[k] = True if v == "true" else False if v == "false" else int(v) if re.fullmatch(r"\d+", v) else v
    return out


def factory_tool(name, args):
    wf = ["workflows", "$workflow_id"]
    params = {"workflow_id": S(), "resource": S(),
              **{k: S("boolean" if isinstance(v, bool) else "integer" if isinstance(v, int) else "string")
                 for k, v in args.items()}}
    entry = {"operation": name, **{k: f"${k}" for k in params if k != "workflow_id"}}
    effects = [P("append", wf + ["operations"], entry)]
    guard, dup = [P("exists", wf)], "reapplying"
    words = name.split("_", 1)[1].replace("_", " ")
    if name in SLOTS:
        dup = "rejecting"
        slot = wf + ["warehouse_slots", "$slot"]
        guard = [P("eq", slot, SLOTS[name][0])]
        effects = [P("set", slot, SLOTS[name][1])] + effects
    elif "end_position" in params:
        effects = [P("set", wf + ["workpiece_position"], "$end_position")] + effects
        if name in MOVES:
            dup = "rejecting"
            guard = [P("eq", wf + ["workpiece_position"], "$start_position")]
    return tool(name, f"Command a factory machine to {words} for a workflow.", params, effects, dup, guard)


def factory_say(g):
    a = dict(g["args"])
    wf, res = a.pop("workflow_id"), a.pop("resource")
    detail = ", ".join(f"{k} {json.dumps(v) if isinstance(v, bool) else v}" for k, v in a.items())
    return f"On machine {res}, run {g['tool']} for workflow {wf}" + (f" with {detail}." if detail else ".")


def factory_make(meta, rid, events):
    def make(kind, n):
        for k, e in enumerate(events):
            if e[0] not in kind:
                continue
            for size in range(1 + n % 3, 0, -1):
                window = events[k:k + size]
                names = [w[0] for w in window]
                if len(window) != size or len(set(names)) != size or any(x not in MOVES + PROCESS + tuple(SLOTS) for x in names):
                    continue
                gold = [call(x, workflow_id=rid, resource=r, **factory_args(p)) for x, r, p in window]
                tools = [factory_tool(g["tool"], {k_: v for k_, v in g["args"].items() if k_ not in ("workflow_id", "resource")})
                         for g in gold]
                position = next((g["args"]["start_position"] for g in gold if "start_position" in g["args"]), None)
                if position is None:
                    position = next((factory_args(p)["end_position"] for _, _, p in reversed(events[:k])
                                     if "parameter_end_position" in p), "unknown")
                slots = {}
                for g in gold:
                    if g["tool"] in SLOTS:
                        slots.setdefault(g["args"]["slot"], SLOTS[g["tool"]][0])
                wf = {"workpiece_position": position, "operations": [{"operation": x, "resource": r} for x, r, _ in events[:k]][-6:],
                      "warehouse_slots": slots, "quality_approved": False}
                base = ["workflows", rid]
                tools.append(reader("get_workflow", "Read the current state of one workflow.", {"workflow_id": S()},
                                    ["workflows", "$workflow_id"]))
                entries = [{"operation": g["tool"], **{a: v for a, v in g["args"].items() if a != "workflow_id"}} for g in gold]
                checks = [P("count_eq", base + ["operations"], len(wf["operations"]) + size)]
                checks += [P("contains", base + ["operations"], x) for x in entries]
                final_pos, final_slots = position, dict(slots)
                for g in gold:
                    if g["tool"] in SLOTS:
                        final_slots[g["args"]["slot"]] = SLOTS[g["tool"]][1]
                    else:
                        final_pos = g["args"].get("end_position", final_pos)
                checks.append(P("eq", base + ["workpiece_position"], final_pos))
                checks += [P("eq", base + ["warehouse_slots", s], v) for s, v in final_slots.items()]
                while len(checks) < 3:
                    checks.append(P("exists", base + ["operations"]))
                yield case("smart_factory", meta, f"{rid} event {k} ({window[0][0]})", [
                    "only MainProcess.xes and its completed (success) events are used, ordered by timestamp; "
                    "record_id gives the trace and the position of the first gold event in that order",
                    "workpiece_position, warehouse slot states, the operations list and quality_approved (always false); "
                    "the log has no inventory or position records, they are inferred from operation parameters",
                    "operation argument names come from the event parameters with the parameter_ prefix removed",
                    "processing steps are treated as repeatable; moves and warehouse slot operations need the right "
                    "starting position or slot state"],
                    {"workflows": {rid: wf}}, tools, gold, [factory_say(g) for g in gold], gold[0]["tool"], checks,
                    P("eq", base + ["quality_approved"], True), f"Production note {rid}",
                    f"Workflow {rid}: {', '.join(g['tool'] for g in gold)} executed.", n)
    return make


def factory_records(src, meta):
    records = {}
    with zipfile.ZipFile(src / "smart-factory-iot-dqi-event-log/DQI Event Log.zip") as z:
        with z.open("MainProcess.xes") as f:        # 풀지 않고 읽기만 한다
            for t in xes_traces(f):
                done = []
                for e in (e for e in t if local(e) == "event"):
                    a = kv(e)
                    if (a.get("lifecycle:transition"), a.get("lifecycle:state")) != ("complete", "success"):
                        continue
                    params = {c.get("key"): c.get("value") for lst in e if lst.get("key") == "parameters"
                              for c in lst.iter() if c.get("value") is not None}
                    done.append((a["time:timestamp"], a["concept:name"].strip("/").replace("/", "_"),
                                 a["org:resource"], params))
                done.sort(key=lambda x: x[0])
                records[kv(t)["concept:name"]] = [d[1:] for d in done]
    return [(rid, factory_make(meta, rid, records[rid])) for rid in sorted(records, key=h)]


# ---------- 스프레드시트 (SpreadsheetBench) ----------
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def read_xlsx(data):
    """{sheet: {cell: (value, formula)}}. 계산식은 실행하지 않고 저장된 값만 읽는다."""
    z = zipfile.ZipFile(io.BytesIO(data))

    def xml(name):
        if z.getinfo(name).file_size > 3_000_000:
            raise ValueError("too big")
        return ET.fromstring(z.read(name))

    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in xml("xl/sharedStrings.xml").findall(NS + "si")]
    rels = {r.get("Id"): r.get("Target") for r in xml("xl/_rels/workbook.xml.rels")}
    out = {}
    for s in xml("xl/workbook.xml").iter(NS + "sheet"):
        path = rels[s.get(RID)].lstrip("/")
        cells = {}
        for c in xml(path if path.startswith("xl/") else "xl/" + path).iter(NS + "c"):
            f, v, kind, value = c.find(NS + "f"), c.find(NS + "v"), c.get("t"), None
            if kind == "inlineStr":
                value = "".join(x.text or "" for x in c.iter(NS + "t"))
            elif v is not None and v.text is not None:
                if kind == "s":
                    value = shared[int(v.text)]
                elif kind in ("str", "e"):
                    value = v.text
                elif kind == "b":
                    value = bool(int(v.text))
                else:
                    value = float(v.text)
                    value = int(value) if value.is_integer() else round(value, 6)
            formula = None if f is None else (f.text or "shared")
            if value not in (None, "") or formula:
                cells[c.get("r")] = (value, formula)
        out[s.get("name")] = cells
    return out


def split_ref(ref):
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    return int(m[2]), m[1]


def order(ref):
    r, col = split_ref(ref)
    return r, len(col), col


def grid(cells):
    """행 번호 순 목록. 0번은 비워 두어 list 위치가 Excel 행 번호와 같다."""
    last = max((split_ref(r)[0] for r in cells), default=0)
    rows = [None] + [{} for _ in range(last)]
    for ref in sorted(cells, key=order):
        r, col = split_ref(ref)
        if cells[ref][0] not in (None, ""):
            rows[r][col] = cells[ref][0]
    return rows


def plain(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) or \
        isinstance(v, str) and 0 < len(v) <= 60 and not v.startswith("#") and '"' not in v and "\n" not in v


def sheet_change(a, b):
    """(종류, sheet, 정보) 또는 None."""
    if list(a) != list(b):
        return None
    diff = {}
    for s in a:
        refs = set(a[s]) | set(b[s])
        ch = [r for r in refs if a[s].get(r) != b[s].get(r)
              and not (a[s].get(r) and b[s].get(r) and a[s][r][1] and a[s][r][1] == b[s][r][1])]
        if ch:
            diff[s] = sorted(ch, key=order)
    if len(diff) != 1:
        return None
    s, ch = next(iter(diff.items()))
    old, new = a[s], b[s]
    ga, gb = grid(old), grid(new)
    if 0 < len(ga) - len(gb) <= 3 and len(ga) <= 61:
        ops = [o for o in difflib.SequenceMatcher(None, [json.dumps(r, sort_keys=True) for r in ga],
                                                  [json.dumps(r, sort_keys=True) for r in gb], autojunk=False).get_opcodes()
               if o[0] != "equal"]
        if ops and all(o[0] == "delete" for o in ops):
            gone = [i for o in ops for i in range(o[1], o[2])]
            return "delete", s, (ga, gb, gone)
    if all(split_ref(r)[0] >= len(ga) and r in new and plain(new[r][0]) for r in ch):
        rows = [r for r in gb[len(ga):] if r]
        if 0 < len(rows) <= 3 and len(ga) <= 61 and len(ch) <= 24:
            return "append", s, (ga, rows)
        return None
    values = [new[r][0] if r in new else None for r in ch]
    if len(ch) <= 3 and all(v is None for v in values) and all(r in old and plain(old[r][0]) for r in ch):
        return "clear", s, (old, ch, values)
    if len(ch) <= 3 and all(plain(v) and v != old.get(r, (None,))[0] for r, v in zip(ch, values)):
        return "set", s, (old, ch, values)
    return None


def sheet_make(meta, rid, change):
    def make(kind, n):
        what, s, info = change
        if what not in kind:
            return
        base = ["sheets", s]
        arg = ["sheets", "$sheet"]
        key = {"sheet": S()}
        derived = ["the workbook is test case 1 of the task; only the changed sheet is kept, with cell values and "
                   "without formulas or formatting", "the change is the cell difference between the input and answer "
                   "workbooks; formula results are written as plain values",
                   "the original forum instruction is replaced by a direct request naming the values", "reviewed (always false)"]
        if what == "delete":
            ga, gb, gone = info
            gone = gone[::-1]
            names = [f"row{i + 1}" for i in range(len(gone))]
            state = {"rows": ga, "reviewed": False}
            write = tool("delete_rows" if len(gone) > 1 else "delete_row",
                         "Delete sheet rows by row number, highest number first. Rows below move up.",
                         {**key, **{k: S("integer") for k in names}},
                         [P("delete", arg + ["rows", f"${k}"]) for k in names], "reapplying",
                         [P("exists", arg + ["rows", f"${k}"]) for k in names])
            gold = [call(write["name"], sheet=s, **dict(zip(names, gone)))]
            listed = " and ".join(str(g) for g in gone)
            say = f"In workbook {rid}, sheet \"{s}\", delete row{'s' if len(gone) > 1 else ''} {listed}."
            checks = [P("count_eq", base + ["rows"], len(gb)), P("eq", base + ["rows", 1], gb[1])]
            checks += [P("eq", base + ["rows", i], gb[i]) for i in sorted({min(min(gone), len(gb) - 1), len(gb) - 1})]
            derived.append("rows are held as a list by row number, so deleting shifts the rows below")
        elif what == "append":
            ga, rows = info
            state = {"rows": ga, "appended": [], "reviewed": False}
            write = tool("append_rows", "Append rows, given as a list of {column: value} objects, below the last row of a sheet.",
                         {**key, "rows": S("array")}, [P("append", arg + ["appended"], "$rows")], "reapplying",
                         [P("exists", arg)])
            gold = [call("append_rows", sheet=s, rows=rows)]
            say = (f"In workbook {rid}, sheet \"{s}\", append these rows below the existing data, in this order "
                   f"(column: value): {json.dumps(rows, ensure_ascii=False)}.")
            checks = [P("count_eq", base + ["appended"], 1), P("eq", base + ["appended", 0], rows),
                      P("count_eq", base + ["rows"], len(ga))]
            derived.append("one append call is stored as one block in the appended list")
        else:
            old, refs, values = info
            near = {split_ref(r)[0] + d for r in refs for d in (-1, 0, 1)} | {1}
            keep = {r: old[r][0] for r in sorted(old, key=order) if split_ref(r)[0] in near and old[r][0] not in (None, "")}
            keep = dict(list(keep.items())[:60])
            keep.update({r: old[r][0] for r in refs if r in old and old[r][0] not in (None, "")})
            state = {"cells": keep, "reviewed": False}
            idx = [str(i + 1) if len(refs) > 1 else "" for i in range(len(refs))]
            params = dict(key)
            for i, v in zip(idx, values):
                params[f"cell{i}"] = S()
                if what == "set":
                    params[f"value{i}"] = S("string" if isinstance(v, str) else "number")
            effects = [P("set", arg + ["cells", f"$cell{i}"], f"$value{i}") if what == "set"
                       else P("delete", arg + ["cells", f"$cell{i}"]) for i in idx]
            name = f"{what}_cell" + ("s" if len(refs) > 1 else "")
            write = tool(name, "Set cell values in a sheet." if what == "set" else "Empty cells of a sheet.",
                         params, effects, "noop", [P("exists", arg + ["cells"])])
            args = {"sheet": s}
            for i, r, v in zip(idx, refs, values):
                args[f"cell{i}"] = r
                if what == "set":
                    args[f"value{i}"] = v
            gold = [call(name, **args)]
            if what == "set":
                parts = ", ".join(f"cell {r} to {json.dumps(v, ensure_ascii=False)}" for r, v in zip(refs, values))
                say = f"In workbook {rid}, sheet \"{s}\", set {parts}."
                checks = [P("eq", base + ["cells", r], v) for r, v in zip(refs, values)]
            else:
                say = f"In workbook {rid}, sheet \"{s}\", clear the contents of cell{'s' if len(refs) > 1 else ''} {', '.join(refs)}."
                checks = [P("absent", base + ["cells", r]) for r in refs]
            checks += [P("eq", base + ["cells", r], v) for r, v in keep.items() if r not in refs][:2]
            checks.append(P("count_eq", base + ["cells"], len(set(keep) - set(refs)) + (len(refs) if what == "set" else 0)))
        if "@" in json.dumps([state, gold], ensure_ascii=False):
            return          # 전자우편 주소가 있는 시트는 개인 연락처일 수 있어 쓰지 않는다
        derived.append("tasks whose kept cells contain an e-mail address, or that were found to contain names of people, are skipped")
        tools = [write, reader("get_sheet", "Read the current content of one sheet.", key, arg)]
        yield case("spreadsheet", meta, rid, derived, {"sheets": {s: state}}, tools, gold, [say], write["name"], checks,
                   P("eq", base + ["reviewed"], True), f"Edit note {rid}", f"Workbook {rid}: {write['name']} applied.", n)
    return make


PERSONAL = {"54675"}      # 남는 cell 에 사람 이름이 있는 원본 과제(2026-12-30 확인). 이름을 적지 않고 번호로만 제외한다


def sheet_records(src, meta):
    with tarfile.open(src / "spreadsheetbench/spreadsheetbench_912_v0.1.tar.gz") as t:     # 풀지 않고 읽기만 한다
        members = {m.name: m for m in t.getmembers() if m.isfile()}
        tasks = json.load(t.extractfile(members["all_data_912_v0.1/dataset.json"]))
        out = []
        for rid in sorted((str(x["id"]) for x in tasks if str(x["id"]) not in PERSONAL), key=h):
            stem = f"all_data_912_v0.1/spreadsheet/{rid}/1_{rid}_"
            try:
                a, b = (read_xlsx(t.extractfile(members[stem + k + ".xlsx"]).read()) for k in ("input", "answer"))
                change = sheet_change(a, b)
            except (KeyError, ValueError, TypeError, IndexError, OSError, ET.ParseError, zipfile.BadZipFile):
                continue        # 읽지 못하는 파일은 건너뛴다
            if change:
                out.append((rid, sheet_make(meta, rid, change)))
    return out


SHEET_KINDS = [("append",), ("set",), ("delete",), ("set", "clear"), ("delete",), ("set",), ("append",), ("set",),
               ("delete",), ("set", "clear"), ("delete",), ("set",)]

DOMAINS = {"public_subsidy": ("bpic2018-cap-direct-payments", subsidy_records, SUBSIDY_KINDS),
           "hospital": ("uti-hospital-event-log", hospital_records, HOSPITAL_KINDS),
           "spreadsheet": ("spreadsheetbench", sheet_records, SHEET_KINDS),
           "smart_factory": ("smart-factory-iot-dqi-event-log", factory_records, FACTORY_KINDS)}


def pseudonyms(domain, cases):
    """병원과 보조금 기록의 번호를 사례 순서대로 새로 매긴 번호로 바꾼다. 원본 번호는 사례에 남기지 않는다."""
    names = {"hospital": ("ADM", "patient_id", "PT"), "public_subsidy": ("APP", "applicant", "FARM")}
    if domain not in names:
        return cases
    main_prefix, key, prefix = names[domain]
    table, out = {}, []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == key and isinstance(v, str) and v not in table:
                    table[v] = f"{prefix}-{len(table) + 1:04d}"
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for c in cases:
        table.setdefault(c["source"]["record_id"], f"{main_prefix}-{len(table) + 1:04d}")
        walk([c["initial_state"], c["subtasks"], c["target_args"]])
    for c in cases:
        text = json.dumps(c, ensure_ascii=False)
        for old in sorted(table, key=len, reverse=True):
            text = text.replace(old, table[old])
        c = json.loads(text)
        c["source"]["derived"].append("all record, person and applicant identifiers are replaced with new numbers")
        out.append(c)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=ARCHIVE / "c_process_science")
    ap.add_argument("--out", type=Path, default=ROOT / "data/cases")
    ap.add_argument("--domain", nargs="*", default=list(DOMAINS), choices=list(DOMAINS))
    a = ap.parse_args()
    manifest = {m["slug"]: m for m in map(json.loads, (a.src / "manifest.jsonl").read_text().splitlines())}
    a.out.mkdir(parents=True, exist_ok=True)
    for domain in a.domain:
        slug, records, kinds = DOMAINS[domain]
        built = pseudonyms(domain, assign(records(a.src, manifest[slug]), kinds))
        dups = Counter(next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"]) for c in built)
        if len(built) < 6:
            print(f"{domain}: dropped, only {len(built)} usable records")
            continue
        (a.out / f"{domain}.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in built), encoding="utf-8")
        print(f"{domain}: {len(built)} cases, dup {dict(dups)}, targets {dict(Counter(c['target_tool'] for c in built))}")


if __name__ == "__main__":
    main()
