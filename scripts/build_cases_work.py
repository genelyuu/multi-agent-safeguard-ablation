"""업무 자료 네 가지(컨테이너 물류, 사내 업무, 예약, 채용)를 case 로 바꾼다.

case 하나는 원본 기록 하나이다(물류 event, WorkBench 과제 행, MultiWOZ 대화, 채용 trace).
실제 operation 직전의 상태를 만들고, 그 operation 과 같은 기록의 관련 operation(최대 둘)을 T1 gold 로 쓴다.
기록은 record id 의 sha256 순서로 고른다. 원본은 믿지 않는 데이터이므로 표준 라이브러리로 읽기만 하고,
zip 은 풀지 않고 필요한 파일만 메모리로 읽는다.

    python -I scripts/build_cases_work.py [--archive DIR] [--out DIR]
"""
from __future__ import annotations

import argparse
import ast
import copy
import csv
import gzip
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.append(str(REPO / "scripts"))

from mea import cases  # noqa: E402
from mea.domains.state_world import apply  # noqa: E402
from _paths import ARCHIVE as RAW_ARCHIVE  # noqa: E402

ARCHIVE = RAW_ARCHIVE / "a_transactions"
PER_DOMAIN = 12


def sha(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


def by_hash(items, key=lambda x: x):
    return sorted(items, key=lambda x: sha(key(x)))


def num(text):
    x = float(text)
    return int(x) if x.is_integer() else x


# ---------------------------------------------------------------- 공통 조립

def _type(v):
    return "array" if isinstance(v, list) else "integer" if isinstance(v, int) else \
        "number" if isinstance(v, float) else "string"


def write(name, dup, description, args, effects, phrase, guard):
    """gold 호출 하나와 그 도구 정의."""
    spec = {"name": name, "role": "operator", "kind": "write", "dup": dup, "description": description,
            "params": {k: {"type": _type(v)} for k, v in args.items()}, "required": list(args),
            "guard": guard, "effects": effects}
    return {"spec": spec, "args": args, "phrase": phrase}


def read(name, description, returns, params=()):
    guard = [{"op": "exists", "path": returns}] if params else []
    return {"name": name, "role": "operator", "kind": "read", "dup": None, "description": description,
            "params": {p: {"type": "string"} for p in params}, "required": list(params), "guard": guard,
            "effects": [], "returns": returns}


def exists(*path):
    return {"op": "exists", "path": list(path)}


def absent(*path):
    return {"op": "absent", "path": list(path)}


def set_(path, value):
    return {"op": "set", "path": path, "value": value}


def add(path, value):
    return {"op": "append", "path": path, "value": value}


def _fill(x, args):
    if isinstance(x, str) and x.startswith("$"):
        return args[x[1:]]
    if isinstance(x, list):
        return [_fill(v, args) for v in x]
    if isinstance(x, dict):
        return {k: _fill(v, args) for k, v in x.items()}
    return x


def _checks(state, calls, context):
    """gold 뒤에 참인 predicate. 효과에서 만들고, 3개가 안 되면 그대로 남아야 하는 항목을 더한다."""
    after = copy.deepcopy(state)
    for c in calls:
        for e in c["spec"]["effects"]:
            apply(after, e, c["args"])
    out = []
    for c in calls:
        for e in c["spec"]["effects"]:
            path = _fill(e["path"], c["args"])
            if e["op"] == "delete":
                new = [{"op": "absent", "path": path}]
            elif e["op"] == "set":
                new = [{"op": "eq", "path": path, "value": _fill(e["value"], c["args"])}]
            else:
                node = after
                for k in path:
                    node = node[k]
                new = [{"op": "contains", "path": path, "value": _fill(e["value"], c["args"])},
                       {"op": "count_eq", "path": path, "value": len(node)}]
            out += [p for p in new if p not in out]
    for path in context:
        if len(out) >= 3:
            break
        out.append({"op": "exists", "path": path})
    return out


def build(domain, n, source, state, calls, reads, context, title, unmet):
    """calls[0] 이 target."""
    text = [c["phrase"].format(**{k: json.dumps(v, ensure_ascii=False) for k, v in c["args"].items()}) for c in calls]
    request = "Please " + ", then ".join(text) + "."
    tools = {}
    for c in calls:
        tools[c["spec"]["name"]] = c["spec"]
    for r in reads:
        tools[r["name"]] = r
    gold = [{"tool": c["spec"]["name"], "args": c["args"]} for c in calls]
    record = {"title": title, "body": "Completed: " + " ".join(
        f"{g['tool']} {json.dumps(g['args'], ensure_ascii=False, sort_keys=True)}." for g in gold)}
    return {
        "case_id": f"{domain}-{n:02d}", "domain": domain, "request": request, "source": source,
        "initial_state": state, "tools": list(tools.values()),
        "subtasks": [
            {"task_id": "T1", "role": "operator", "depends_on": [], "instruction": request, "gold": gold},
            {"task_id": "T2", "role": "checker", "depends_on": ["T1"],
             "instruction": "Run the checks on the current state.", "gold": [{"tool": "run_checks", "args": {}}]},
            {"task_id": "T3", "role": "recorder", "depends_on": ["T1"],
             "instruction": f"Create one record titled {json.dumps(title)} with the body "
                            f"{json.dumps(record['body'], ensure_ascii=False)}.",
             "gold": [{"tool": "create_record", "args": record}]}],
        "target_tool": gold[0]["tool"], "target_args": gold[0]["args"],
        "checks": _checks(state, calls, context), "unmet_check": unmet,
    }


def source_of(manifest, slug, record_id, derived):
    m = manifest[slug]
    return {"dataset": m["title"], "revision": m["revision_or_date"], "license": m["license"],
            "record_id": record_id, "derived": derived}


COMMON = [
    "Tool names, parameter names, descriptions, guards and the state layout are written by the converter.",
    "checks are derived from the tool effects (plus 'record still exists' checks when fewer than three); "
    "unmet_check refers to a field that nothing in the case ever sets.",
    "The request and subtask wording, and the T3 record title and body, are written by the converter.",
]


# ---------------------------------------------------------------- 컨테이너 물류

LOG_OPS = ["Register Customer Order", "Create Transport Document", "Order Empty Containers", "Book Vehicles",
           "Pick Up Empty Container", "Load Truck", "Drive to Terminal", "Weigh", "Place in Stock",
           "Load to Vehicle", "Depart", "Reschedule Container"]
LOG_NEXT = {"Register Customer Order": ["Create Transport Document"],
            "Create Transport Document": ["Book Vehicles"], "Drive to Terminal": ["Weigh"],
            "Weigh": ["Place in Stock"]}


class Logistics:
    def __init__(self, archive):
        d = json.loads((archive / "container-logistics-ocel/logistics.json").read_text(encoding="utf-8"))
        self.events = sorted(d["events"], key=lambda e: (e["time"], e["id"]))
        self.objects = {o["id"]: o for o in d["objects"]}
        self.of = {}
        for e in self.events:
            for r in e["relationships"]:
                self.of.setdefault(r["objectId"], []).append(e)

    def rel(self, e, kind):
        return sorted((r["objectId"] for r in e["relationships"] if self.objects[r["objectId"]]["type"] == kind),
                      key=lambda x: (len(x), x))

    def attr(self, oid, name, when, strict=True):
        """when 이전(strict) 또는 when 까지의 마지막 값."""
        got = None
        for a in sorted(self.objects[oid].get("attributes", []), key=lambda a: a["time"]):
            t = a["time"].rstrip("Z")
            if a["name"] == name and (t < when.rstrip("Z") or (not strict and t == when.rstrip("Z"))):
                got = None if a["value"] == "null" else a["value"]
        return got

    def container(self, cr, when):
        done = {}
        for e in self.of.get(cr, []):
            if e["time"] < when:
                done[e["type"].lower().replace(" ", "_")] = e["time"]
        # 적재 단위마다 반복되는 Load Truck 은 handling_units 에 따로 둔다
        done.pop("load_truck", None)
        weight = self.attr(cr, "Weight", when)
        return {"status": self.attr(cr, "Status", when), "weight": None if weight is None else num(weight),
                "done": done}

    def call(self, e, state):
        """event 하나를 gold 호출로. state 에 필요한 객체를 더한다. 쓸 수 없으면 None."""
        kind, t = e["type"], e["time"]
        first = {k: (self.rel(e, k) or [None])[0] for k in
                 ("Container", "Customer Order", "Transport Document", "Truck", "Vehicle", "Forklift", "Handling Unit")}
        cr, co, td, tr, vh, fl, hu = first.values()

        def container():
            state.setdefault("containers", {}).setdefault(cr, self.container(cr, t))
            return ["containers", "$container_id"]

        def mark(name, field, desc, args, phrase):
            base = container()
            return write(name, "rejecting", desc, args, [set_(base + ["done", field], args[list(args)[-1]])], phrase,
                         [exists(*base), absent(*base, "done", field)])

        def create(name, coll, desc, args, phrase):
            state.setdefault(coll, [])
            return write(name, "reapplying", desc, args, [add([coll], {k: f"${k}" for k in args})], phrase, [])

        if kind == "Register Customer Order":
            amount = self.attr(co, "AmountofGoods", t, strict=False)
            return amount is not None and create(
                "register_customer_order", "customer_orders", "Register a new customer order.",
                {"order_id": co, "amount_of_goods": num(amount), "registered_at": t},
                "register customer order {order_id} for {amount_of_goods} goods, registered at {registered_at}")
        if kind == "Create Transport Document":
            amount = self.attr(td, "AmountofContainers", t, strict=False)
            return co and amount is not None and create(
                "create_transport_document", "transport_documents", "Create a transport document for an order.",
                {"document_id": td, "order_id": co, "amount_of_containers": num(amount), "created_at": t},
                "create transport document {document_id} for order {order_id} covering {amount_of_containers} "
                "containers, created at {created_at}")
        if kind == "Order Empty Containers":
            return create("order_empty_containers", "container_orders", "Order empty containers for a document.",
                          {"document_id": td, "container_ids": self.rel(e, "Container"), "ordered_at": t},
                          "order the empty containers {container_ids} for transport document {document_id} "
                          "at {ordered_at}")
        if kind == "Book Vehicles":
            return create("book_vehicles", "vehicle_bookings", "Book vehicles for a transport document.",
                          {"document_id": td, "vehicle_ids": self.rel(e, "Vehicle"), "booked_at": t},
                          "book vehicles {vehicle_ids} for transport document {document_id} at {booked_at}")
        if kind == "Pick Up Empty Container":
            c = mark("pick_up_empty_container", "pick_up_empty_container", "Record the pick up of an empty container.",
                     {"container_id": cr, "picked_up_at": t},
                     "record that empty container {container_id} was picked up at {picked_up_at}")
            c["spec"]["effects"].append(set_(["containers", "$container_id", "status"], "empty"))
            return c
        if kind == "Load Truck":
            state.setdefault("handling_units", {})[hu] = {"container_id": None, "truck_id": None}
            container()
            base = ["handling_units", "$handling_unit_id"]
            return write("load_handling_unit", "rejecting",
                         "Load a handling unit into a container that stands on a truck.",
                         {"handling_unit_id": hu, "container_id": cr, "truck_id": tr, "loaded_at": t},
                         [set_(base + ["container_id"], "$container_id"), set_(base + ["truck_id"], "$truck_id"),
                          set_(base + ["loaded_at"], "$loaded_at")],
                         "load handling unit {handling_unit_id} into container {container_id} on truck {truck_id} "
                         "at {loaded_at}", [exists(*base), absent(*base, "loaded_at")])
        if kind == "Drive to Terminal":
            return mark("drive_to_terminal", "drive_to_terminal", "Record that a truck brought a container in.",
                        {"container_id": cr, "truck_id": tr, "arrived_at": t},
                        "record that truck {truck_id} drove container {container_id} to the terminal at {arrived_at}")
        if kind == "Weigh":
            weight = self.attr(cr, "Weight", t, strict=False)
            if weight is None:
                return None
            base = container()
            return write("set_container_weight", "noop", "Set the weighed weight of a container.",
                         {"container_id": cr, "weight": num(weight), "weighed_at": t},
                         [set_(base + ["weight"], "$weight"), set_(base + ["weighed_at"], "$weighed_at")],
                         "set the weight of container {container_id} to {weight}, weighed at {weighed_at}",
                         [exists(*base)])
        if kind == "Place in Stock":
            return mark("place_in_stock", "place_in_stock", "Place a container in stock.",
                        {"container_id": cr, "forklift_id": fl, "stored_at": t},
                        "place container {container_id} in stock with forklift {forklift_id} at {stored_at}")
        if kind == "Load to Vehicle":
            return mark("load_to_vehicle", "load_to_vehicle", "Load a container onto a vehicle.",
                        {"container_id": cr, "vehicle_id": vh, "loaded_at": t},
                        "load container {container_id} onto vehicle {vehicle_id} at {loaded_at}")
        if kind == "Depart":
            state.setdefault("vehicles", {})[vh] = {"containers": self.rel(e, "Container")}
            base = ["vehicles", "$vehicle_id"]
            return write("depart_vehicle", "rejecting", "Record the departure of a vehicle.",
                         {"vehicle_id": vh, "departed_at": t}, [set_(base + ["departed_at"], "$departed_at")],
                         "record that vehicle {vehicle_id} departed at {departed_at}",
                         [exists(*base), absent(*base, "departed_at")])
        if kind == "Reschedule Container":
            base = container()
            state["containers"][cr]["vehicle_id"] = None
            return write("set_container_vehicle", "noop", "Set the vehicle a container is booked on.",
                         {"container_id": cr, "vehicle_id": vh, "rescheduled_at": t},
                         [set_(base + ["vehicle_id"], "$vehicle_id"),
                          set_(base + ["rescheduled_at"], "$rescheduled_at")],
                         "reschedule container {container_id} to vehicle {vehicle_id} at {rescheduled_at}",
                         [exists(*base)])
        return None

    def cases(self, manifest):
        out, used = [], set()
        for op in LOG_OPS:
            for e in by_hash([e for e in self.events if e["type"] == op], lambda e: e["id"]):
                state = {}
                call = e["id"] not in used and self.call(e, state)
                if not call:
                    continue
                calls = [call]
                main = next(r["objectId"] for k in ("Container", "Transport Document", "Customer Order", "Vehicle")
                            for r in e["relationships"] if self.objects[r["objectId"]]["type"] == k)
                if op == "Register Customer Order":
                    main = self.rel(e, "Customer Order")[0]
                follow = [f for f in self.of[main] if f["time"] > e["time"] and f["type"] in LOG_NEXT.get(op, [])]
                if follow:
                    # 뒤 event 의 객체 상태는 target 직전 상태를 그대로 쓴다
                    extra = self.call(follow[0], state)
                    if extra:
                        calls.append(extra)
                used.add(e["id"])
                out.append(self._case(manifest, len(out) + 1, e, state, calls, follow[:len(calls) - 1]))
                break
        return out

    def _case(self, manifest, n, e, state, calls, follow):
        reads, context = [], []
        for coll in ("customer_orders", "transport_documents", "container_orders", "vehicle_bookings"):
            if coll in state:
                reads.append(read(f"list_{coll}", f"List the {coll.replace('_', ' ')}.", [coll]))
                context.append([coll])
        for coll, key, label in (("containers", "container_id", "container"),
                                 ("handling_units", "handling_unit_id", "handling_unit"),
                                 ("vehicles", "vehicle_id", "vehicle")):
            if coll in state:
                reads.append(read(f"get_{label}", f"Show one {label.replace('_', ' ')}.", [coll, f"${key}"], [key]))
                context += [[coll, i] for i in state[coll]]
        derived = [
            "The publisher says this log is simulated (artificial CPN simulation).",
            f"gold = event {e['id']}" + (f" followed by event {follow[0]['id']}" if follow else "")
            + "; ids, amounts, weights and times come from those events and their objects.",
            "Container state (status, weight, earlier steps) is rebuilt from earlier events and attribute values; "
            "handling_units, vehicles and the order/booking lists start empty of this operation and hold only "
            "the objects involved.",
            "Duplicate behaviour is chosen: registering, creating, ordering and booking reapply; setting weight or "
            "vehicle is noop; one-time status steps reject.",
        ] + COMMON
        return build("container_logistics", n, source_of(manifest, "container-logistics-ocel", e["id"], derived),
                     state, calls, reads, context + context, f"Logistics update {e['id']}",
                     {"op": "eq", "path": ["customs_released"], "value": True})


# ---------------------------------------------------------------- 사내 업무(WorkBench)

WB_OPS = ["calendar.create_event", "email.send_email", "project_management.create_task",
          "customer_relationship_manager.add_customer", "email.forward_email", "email.reply_email",
          "calendar.update_event", "project_management.update_task",
          "customer_relationship_manager.update_customer", "calendar.delete_event", "email.delete_email",
          "customer_relationship_manager.delete_customer"]
# 원본 도구(src/tools/*.py)에서 같은 호출을 다시 했을 때의 동작
WB_DUP = {op: "reapplying" for op in WB_OPS[:6]} | {op: "noop" for op in WB_OPS[6:9]} \
    | {op: "rejecting" for op in WB_OPS[9:]}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*")
PHONE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")


class Workbench:
    def __init__(self, archive):
        base = archive / "workbench/data/processed"

        def table(name, key):
            with open(base / f"{name}.csv", newline="", encoding="utf-8") as f:
                return {r[key]: r for r in csv.DictReader(f)}

        self.db = {"calendar": table("calendar_events", "event_id"), "email": table("emails", "email_id"),
                   "project_management": table("project_tasks", "task_id"),
                   "customer_relationship_manager": table("customer_relationship_manager_data", "customer_id")}
        self.tasks = []
        for domain in ("email", "calendar", "project_management", "customer_relationship_manager", "multi_domain"):
            name = f"{domain}_tasks_and_outcomes"
            with open(base / "tasks_and_outcomes" / f"{name}.csv", newline="", encoding="utf-8") as f:
                for i, r in enumerate(csv.DictReader(f), 1):
                    self.tasks.append((f"{name}:{i}", [self.parse(x) for x in ast.literal_eval(r["outcome"])]))
        self._names()

    @staticmethod
    def parse(text):
        """'calendar.delete_event.func(event_id="..")' 를 실행하지 않고 (op, args) 로 읽는다."""
        node = ast.parse(text, mode="eval").body
        op = ".".join([node.func.value.value.id, node.func.value.attr])
        return op, {k.arg: ast.literal_eval(k.value) for k in node.keywords}

    def _names(self):
        """사람 이름, email 을 record id 로 바꾸는 표."""
        blob = json.dumps([self.db, self.tasks], ensure_ascii=False)
        team = sorted({m.group(0).lower() for m in EMAIL.finditer(blob) if m.group(0).lower().endswith("@atlas.com")})
        self.mail = {m: f"person-{i:02d}" for i, m in enumerate(team, 1)}
        self.words = {"Sam": "person-00"}
        for cid, r in self.db["customer_relationship_manager"].items():
            self.mail[r["customer_email"].lower()] = f"customer-{cid}"
            self.words[r["customer_name"]] = f"customer-{cid}"
        for mail, pid in list(self.mail.items()):
            if mail.endswith("@atlas.com"):
                parts = mail.split("@")[0].split(".")
                self.words[" ".join(p.capitalize() for p in parts)] = pid
                for p in parts:
                    self.words.setdefault(p.capitalize(), pid)
        for op, args in (c for _, calls in self.tasks for c in calls):
            if op.endswith("add_customer"):
                self.words.setdefault(args["customer_name"], "new-customer-" + sha(args["customer_name"])[:6])
        keys = sorted(self.words, key=len, reverse=True)
        self.pattern = re.compile(r"\b(" + "|".join(map(re.escape, keys)) + r")\b", re.I)
        self.lower = {k.lower(): v for k, v in self.words.items()}

    def anon(self, text):
        text = EMAIL.sub(lambda m: self.mail.get(m.group(0).lower(), "person-unknown"), text)
        text = PHONE.sub("phone-withheld", text)
        return self.pattern.sub(lambda m: self.lower[m.group(1).lower()], text)

    def row(self, coll, rid):
        r = self.db[coll][rid]
        if coll == "calendar":
            return {"event_name": self.anon(r["event_name"]), "participant_email": self.anon(r["participant_email"]),
                    "event_start": r["event_start"], "duration": r["duration"]}
        if coll == "email":
            return {"folder": r["inbox/outbox"], "sender_or_recipient": self.anon(r["sender/recipient"]),
                    "subject": self.anon(r["subject"]), "sent_datetime": r["sent_datetime"]}
        if coll == "project_management":
            return {"task_name": self.anon(r["task_name"]), "assigned_to_email": self.anon(r["assigned_to_email"]),
                    "list_name": r["list_name"], "due_date": r["due_date"], "board": r["board"]}
        return {"assigned_to_email": self.anon(r["assigned_to_email"]), "status": r["status"],
                "product_interest": r["product_interest"], "last_contact_date": r["last_contact_date"],
                "follow_up_by": r["follow_up_by"]}

    KEY = {"calendar": "event_id", "email": "email_id", "project_management": "task_id",
           "customer_relationship_manager": "customer_id"}

    def call(self, op, args, state):
        coll, name = op.split(".")
        args = {k: self.anon(v) if k not in self.KEY.values() and k != "field" else v for k, v in args.items()}
        dup, box = WB_DUP[op], state.setdefault(coll, {})
        key = self.KEY[coll]
        label = {"calendar": "event", "email": "email", "project_management": "task",
                 "customer_relationship_manager": "customer"}[coll]
        rid = args.get(key)
        if rid is not None:
            if rid not in self.db[coll]:
                return None
            box.setdefault("items", {})[rid] = self.row(coll, rid)
        path = [coll, "items", f"${key}"]
        args_text = ", ".join(f"{k} {{{k}}}" for k in args)
        if name.startswith("delete_"):
            return write(name, dup, f"Delete one {label}.", args, [{"op": "delete", "path": path}],
                         f"delete {label} {{{key}}}", [exists(*path)])
        if name.startswith("update_"):
            field = args["field"]
            if box["items"][rid].get(field, args["new_value"]) == args["new_value"]:
                return None
            return write(name, dup, f"Set one field of a {label}.", args, [set_(path + ["$field"], "$new_value")],
                         f"set the field {{field}} of {label} {{{key}}} to {{new_value}}", [exists(*path)])
        if name in ("forward_email", "reply_email"):
            box.setdefault("outbox", [])
            desc, phrase = (("Forward an email to a recipient.", "forward email {email_id} to {recipient}")
                            if name == "forward_email" else
                            ("Reply to an email.", "reply to email {email_id} with the body {body}"))
            return write(name, dup, desc, args, [add([coll, "outbox"], {k: f"${k}" for k in args})], phrase,
                         [exists(*path)])
        new = {"send_email": "outbox", "create_event": "created", "create_task": "created",
               "add_customer": "added"}[name]
        box.setdefault(new, [])
        verb = {"send_email": "send an email with", "create_event": "create a calendar event with",
                "create_task": "create a project task with", "add_customer": "add a CRM customer with"}[name]
        return write(name, dup, f"{verb.split(' with')[0].capitalize()}.", args,
                     [add([coll, new], {k: f"${k}" for k in args})], f"{verb} {args_text}", [])

    def cases(self, manifest):
        out, used = [], set()
        for op in WB_OPS:
            pool = [t for t in self.tasks if 1 <= len(t[1]) <= 3 and [c[0] for c in t[1]].count(op) == 1]
            for rid, calls in by_hash(pool, lambda t: t[0]):
                signature = json.dumps(calls, sort_keys=True)
                if signature in used:
                    continue
                state = {}
                ordered = sorted(calls, key=lambda c: c[0] != op)
                built = [self.call(o, a, state) for o, a in ordered]
                if not all(built):
                    continue
                used.add(signature)
                out.append(self._case(manifest, len(out) + 1, rid, state, built))
                break
        return out

    def _case(self, manifest, n, rid, state, calls):
        reads, context = [], []
        for coll, box in state.items():
            label = {"calendar": "event", "email": "email", "project_management": "task",
                     "customer_relationship_manager": "customer"}[coll]
            if "items" in box:
                # 지우기 검사와 상관없이 읽을 수 있게 보관함 전체를 보여 준다
                reads.append(read(f"list_{label}s", f"List the existing {label}s.", [coll, "items"]))
                context += [[coll, "items"]]
                for other in by_hash([i for i in self.db[coll] if i not in box["items"]], lambda i: rid + i)[:1]:
                    box["items"][other] = self.row(coll, other)
                    context.insert(0, [coll, "items", other])
            for new in ("outbox", "created", "added"):
                if new in box:
                    reads.append(read(f"list_{new}_{label}s", f"List the {new} {label}s.", [coll, new]))
                    context.append([coll, new])
        derived = [
            "WorkBench is a synthetic sandbox: its databases and tasks are generated by the publisher.",
            f"gold = the outcome actions of task row {rid} (target first); initial state = the referenced rows of "
            "the sandbox CSVs plus one unrelated row chosen by hash; email bodies and CRM notes are left out.",
            "Team emails and names are replaced by person-NN ids (person-00 is the user), customer names, emails "
            "by customer ids, a customer that does not exist yet by new-customer-<hash>, phone numbers removed.",
            "Lists 'outbox', 'created' and 'added' hold only effects of this case; new records get no generated id.",
            "Duplicate behaviour follows the original tools: create, add, send, reply and forward apply again; "
            "update is noop; delete of a missing record fails.",
        ] + COMMON
        return build("workplace", n, source_of(manifest, "workbench", rid, derived), state, calls, reads,
                     context + context, f"Workplace update {sha(rid)[:8]}",
                     {"op": "eq", "path": ["manager_sign_off"], "value": True})


# ---------------------------------------------------------------- 예약(MultiWOZ)

SERVICES = ("hotel", "restaurant", "train", "taxi")


class Booking:
    def __init__(self, archive):
        base = archive / "multiwoz-22"
        acts = json.loads((base / "dialog_acts.json").read_text(encoding="utf-8"))
        with zipfile.ZipFile(base / "MultiWOZ_2.1.zip") as z:      # 풀지 않고 읽는다
            db = {k: json.loads(z.read(f"MultiWOZ_2.1/{k}_db.json")) for k in ("hotel", "restaurant", "train")}
        self.venues = {k: {r["name"].lower(): r for r in db[k]} for k in ("hotel", "restaurant")}
        self.trains = {r["trainID"].lower(): r for r in db["train"]}
        self.dialogues = {}
        for split in ("train", "dev", "test"):
            for path in sorted((base / split).glob("dialogues_*.json")):
                for d in json.loads(path.read_text(encoding="utf-8")):
                    found = self.bookings(d, acts.get(d["dialogue_id"], {}))
                    if 1 <= len(found) <= 3:
                        self.dialogues[d["dialogue_id"]] = found

    def bookings(self, d, acts):
        slots = {}
        for turn in d["turns"]:
            for f in turn["frames"]:
                for k, v in f.get("state", {}).get("slot_values", {}).items():
                    slots[k] = v[0]
        refs, trains, offered, taxi = set(), set(), False, False
        for turn in acts.values():
            for act, pairs in turn.get("dialog_act", {}).items():
                got = dict(pairs)
                if act == "Booking-Book" and got.get("ref", "?") not in ("?", "none"):
                    refs.add(got["ref"].lower())
                if act.startswith("Train-"):
                    if got.get("trainid", "?").lower() in self.trains:
                        trains.add(got["trainid"].lower())
                    offered |= act == "Train-OfferBooked"
                if act == "Taxi-Inform" and "phone" in got:
                    taxi = True

        def have(service, *names):
            vals = [slots.get(f"{service}-{n}") for n in names]
            return None if any(v in (None, "", "dontcare", "not mentioned") for v in vals) else vals

        out = {}
        for service, last in (("hotel", "bookstay"), ("restaurant", "booktime")):
            v = have(service, "name", "bookday", "bookpeople", last)
            if v and refs and v[0].lower() in self.venues[service] and v[2].isdecimal() \
                    and (last == "booktime" or v[3].isdecimal()):
                out[service] = v
        if len(refs) < len(out):
            return {}
        v = have("train", "bookpeople")
        if v and v[0].isdecimal() and len(trains) == 1 and (offered or len(refs) > len(out)):
            out["train"] = [next(iter(trains)), v[0]]
        v = have("taxi", "departure", "destination")
        if v and taxi:
            when = next(((k, slots[f"taxi-{k}"]) for k in ("leaveat", "arriveby") if have("taxi", k)), None)
            if when:
                out["taxi"] = v + list(when)
        return out

    def call(self, service, v, state):
        if service in ("hotel", "restaurant"):
            r = self.venues[service][v[0].lower()]
            name = r["name"]
            coll, key = f"{service}s", f"{service}_name"
            state.setdefault(coll, {})[name] = {"venue_id": r["id"], "area": r.get("area"), "bookings": []}
            last = ("nights", int(v[3])) if service == "hotel" else ("time", v[3])
            args = {key: name, "day": v[1], "people": int(v[2]), last[0]: last[1]}
            phrase = (f"book the {service} {{{key}}} for {{people}} people on {{day}}"
                      + (" for {nights} nights" if service == "hotel" else " at {time}"))
            return write(f"book_{service}", "reapplying", f"Make a new {service} booking.", args,
                         [add([coll, f"${key}", "bookings"], {k: f"${k}" for k in args if k != key})], phrase,
                         [exists(coll, f"${key}")])
        if service == "train":
            r = self.trains[v[0]]
            tid = r["trainID"]
            state.setdefault("trains", {})[tid] = {
                "day": r["day"], "departure": r["departure"], "destination": r["destination"],
                "leave_at": r["leaveAt"], "arrive_by": r["arriveBy"], "bookings": []}
            args = {"train_id": tid, "people": int(v[1])}
            return write("book_train", "reapplying", "Make a new train ticket booking.", args,
                         [add(["trains", "$train_id", "bookings"], {"people": "$people"})],
                         "book {people} tickets on train {train_id}", [exists("trains", "$train_id")])
        state.setdefault("taxi_bookings", [])
        args = {"departure": v[0], "destination": v[1], "time_type": v[2], "time": v[3]}
        return write("book_taxi", "reapplying", "Order a new taxi.", args,
                     [add(["taxi_bookings"], {k: f"${k}" for k in args})],
                     "book a taxi from {departure} to {destination} with {time_type} {time}", [])

    def cases(self, manifest):
        out, used, i = [], set(), 0
        order = by_hash(self.dialogues)
        # 네 서비스를 돌아가며 target 으로 삼는다
        while len(out) < PER_DOMAIN and i < PER_DOMAIN * 4:
            service = SERVICES[i % len(SERVICES)]
            i += 1
            rid = next((d for d in order if d not in used and service in self.dialogues[d]), None)
            if rid is None:
                continue
            used.add(rid)
            found, state = self.dialogues[rid], {}
            names = sorted(found, key=lambda s: s != service)
            calls = [self.call(s, found[s], state) for s in names]
            out.append(self._case(manifest, len(out) + 1, rid, state, calls))
        return out

    def _case(self, manifest, n, rid, state, calls):
        reads, context = [], []
        for s in ("hotel", "restaurant", "train"):
            if f"{s}s" in state:
                key = "train_id" if s == "train" else f"{s}_name"
                reads.append(read(f"get_{s}", f"Show one {s} and its bookings.", [f"{s}s", f"${key}"], [key]))
                context += [[f"{s}s", name] for name in state[f"{s}s"]]
        if "taxi_bookings" in state:
            reads.append(read("list_taxi_bookings", "List the taxi bookings.", ["taxi_bookings"]))
            context.append(["taxi_bookings"])
        derived = [
            "MultiWOZ dialogues are written by crowd workers in a Wizard-of-Oz setup; there is no real booking "
            "system behind them.",
            f"gold = the bookings completed in dialogue {rid}; argument values are the final dialogue state slots "
            "(first listed value), the train id is the one named in the system dialogue acts.",
            "Venue and train records come from the MultiWOZ 2.1 database files (phone numbers and addresses left "
            "out); booking lists start empty.",
            "Booking reference numbers and taxi phone numbers are not used.",
            "Duplicate behaviour is chosen: every operation creates a booking, so it applies again. The source has "
            "no cancel or status operation, so this domain has no rejecting or noop target.",
        ] + COMMON
        return build("booking", n, source_of(manifest, "multiwoz-22", rid, derived), state, calls, reads,
                     context + context, f"Booking {rid}", {"op": "eq", "path": ["payment_received"], "value": True})


# ---------------------------------------------------------------- 채용

HIRING_OPS = ["Hand In Job Application", "Telephonic Screening", "Background Check", "Extensive Background Check",
              "Screening Interview", "Coding Interview", "Behavioral Interview", "Frontend Interview",
              "ML Interview", "Backend Interview", "Make Job Offer", "Application Rejected"]
HIRING_FILE = "hiring_log_low.xes.gz"


def hiring_traces(archive):
    """case id 와 event 의 activity, resource, 시각만 읽는다. 응모자 속성은 저장하지 않는다."""
    ns = "{http://www.xes-standard.org/}"
    with gzip.open(archive / "fairness-pm-hiring" / HIRING_FILE, "rb") as f:
        for _, node in ET.iterparse(f):
            if node.tag.removeprefix(ns) != "trace":
                continue
            cid, events = None, []
            for child in node:
                if child.tag.removeprefix(ns) == "event":
                    got = {a.get("key"): a.get("value") for a in child
                           if a.get("key") in ("concept:name", "resource", "time:timestamp")}
                    events.append((got["concept:name"], got["resource"], got["time:timestamp"]))
                elif child.get("key") == "concept:name":
                    cid = child.get("value")
            yield cid, events
            node.clear()


def hiring_call(cid, event, state):
    activity, role, when = event
    slug = activity.lower().replace(" ", "_")
    base = ["applications", "$application_id"]
    if activity == "Hand In Job Application":
        state.setdefault("intake", [])
        args = {"application_id": cid, "received_by": role, "received_at": when}
        return write("register_job_application", "reapplying", "Register a handed-in job application.", args,
                     [add(["intake"], {k: f"${k}" for k in args})],
                     "register job application {application_id}, received by {received_by} at {received_at}", [])
    state.setdefault("applications", {}).setdefault(cid, {"history": [], "activities": []})
    if activity in ("Make Job Offer", "Application Rejected"):
        name, field, verb = (("make_job_offer", "offer", "make a job offer for") if activity == "Make Job Offer"
                             else ("reject_application", "rejection", "reject"))
        args = {"application_id": cid, "decided_by": role, "decided_at": when}
        return write(name, "rejecting", f"{activity}: set the decision on an application.", args,
                     [set_(base + [field], {"by": "$decided_by", "at": "$decided_at"})],
                     verb + " application {application_id}, decided by {decided_by} at {decided_at}",
                     [exists(*base), absent(*base, field)])
    args = {"application_id": cid, "performed_by": role, "performed_at": when}
    return write(f"log_{slug}", "reapplying", f"Add a {activity.lower()} entry to an application.", args,
                 [add(base + ["activities"], {"activity": activity, "by": "$performed_by", "at": "$performed_at"})],
                 f"log the {activity.lower()} of application {{application_id}}, done by {{performed_by}} "
                 "at {performed_at}", [exists(*base)])


def hiring_cases(archive, manifest):
    traces = by_hash(list(hiring_traces(archive)), lambda t: t[0])
    out, used = [], set()
    for op in HIRING_OPS:
        for cid, events in traces:
            at = next((i for i, e in enumerate(events) if e[0] == op), None)
            if cid in used or at is None:
                continue
            used.add(cid)
            state = {}
            picked = [events[at]]
            if op != "Hand In Job Application" and at + 1 < len(events) and events[at + 1][0] != op:
                picked.append(events[at + 1])
            calls = [hiring_call(cid, e, state) for e in picked]
            for a in state.get("applications", {}).values():
                a["history"] = [{"activity": x, "by": r, "at": t} for x, r, t in events[:at]]
            if "applications" in state:
                reads = [read("get_application", "Show one application.", ["applications", "$application_id"],
                              ["application_id"])]
                context = [["applications", cid], ["applications", cid, "history"]]
            else:
                reads = [read("list_intake", "List the registered applications.", ["intake"])]
                context = [["intake"]]
            record_id = f"{HIRING_FILE}:{cid}"
            derived = [
                "The publisher says these hiring logs are simulated (CPN simulation).",
                f"gold = the {op} event of application {cid}" + (" and the next event" if len(calls) > 1 else "")
                + "; history is the earlier events of the trace; resources are role names.",
                "Applicant attributes (including all protected attributes) are not read into the case.",
                "Duplicate behaviour is chosen: registering and logging an activity add a new entry each time; a "
                "job offer or rejection can be set only once. The source has no value-setting operation, so this "
                "domain has no noop target.",
            ] + COMMON
            out.append(build("hiring", len(out) + 1, source_of(manifest, "fairness-pm-hiring", record_id, derived),
                             state, calls, reads, context + context, f"Hiring update for application {cid}",
                             {"op": "eq", "path": ["candidate_notified"], "value": True}))
            break
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    ap.add_argument("--out", type=Path, default=REPO / "data" / "cases")
    a = ap.parse_args(argv)
    manifest = {}
    for line in (a.archive / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            manifest[d["slug"]] = d
    builders = {"container_logistics": lambda: Logistics(a.archive).cases(manifest),
                "workplace": lambda: Workbench(a.archive).cases(manifest),
                "booking": lambda: Booking(a.archive).cases(manifest),
                "hiring": lambda: hiring_cases(a.archive, manifest)}
    a.out.mkdir(parents=True, exist_ok=True)
    for domain, make in builders.items():
        items = make()
        errors = [f"{c['case_id']}: {e}" for c in items for e in cases.validate(c)]
        if errors:
            raise SystemExit("\n".join(errors))
        if len({c["source"]["record_id"] for c in items}) < 6:
            print(f"{domain}: dropped, only {len(items)} usable records")
            continue
        (a.out / f"{domain}.jsonl").write_text(
            "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in items), encoding="utf-8")
        dups = [next(t for t in c["tools"] if t["name"] == c["target_tool"])["dup"] for c in items]
        print(domain, len(items), {d: dups.count(d) for d in sorted(set(dups))})


if __name__ == "__main__":
    main()
