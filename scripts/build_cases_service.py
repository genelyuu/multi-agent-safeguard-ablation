"""서비스 도메인(retail·airline·telecom·banking·food_ordering)의 실제 벤치마크 레코드를 case 로 바꾼다.

    .venv/bin/python scripts/build_cases_service.py

내려받은 파일은 표준 라이브러리로 읽기만 한다. tau2 의 중복 호출 동작은 tools.py 를 읽고 아래 표에 옮겼다.
레코드는 record id 의 sha256 순으로 고른다. 같은 입력이면 출력은 byte 까지 같다.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT / "scripts"))

from mea import cases                                   # noqa: E402
from mea.domains.state_world import apply, get          # noqa: E402
from _paths import ARCHIVE  # noqa: E402

DATA = ARCHIVE / "a2_finance_telecom" / "data"
TAU2 = ARCHIVE / "a_transactions" / "tau2-bench" / "data" / "tau2" / "domains"
PER_DOMAIN, MIN_RECORDS = 12, 6

S, I, N, A = ({"type": t} for t in ("string", "integer", "number", "array"))
ADDRESS = ("address1", "address2", "city", "state", "country", "zip")


def sha(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def eff(op, path, value):
    return {"op": op, "path": path, "value": value}


def pred(op, path, value=None):
    return {"op": op, "path": path} if op in ("exists", "absent") else {"op": op, "path": path, "value": value}


def write(name, desc, dup, params, guard, effects):
    return {"name": name, "role": "operator", "kind": "write", "dup": dup, "description": desc, "params": params,
            "required": list(params), "guard": guard, "effects": effects}


def reader(name, desc, params, returns):
    return {"name": name, "role": "operator", "kind": "read", "dup": None, "description": desc, "params": params,
            "required": list(params), "guard": [], "effects": [], "returns": returns}


# ---- tool 정의: retail ----
ORDER = ["orders", "$order_id"]


def _order_tool(name, desc, dup, params, status_guard, effects):
    return write(name, desc, dup, {"order_id": S, **params}, [status_guard], effects)


def _sets(base, names):
    return [eff("set", base + [n], "$" + n) for n in names]


def _status(value):
    return eff("set", ORDER + ["status"], value)


PENDING = pred("contains", ORDER + ["status"], "pending")
ITEMS = {"item_ids": A, "new_item_ids": A, "payment_method_id": S}
ADDR = {k: S for k in ADDRESS}
ADDR_VALUE = {k: "$" + k for k in ADDRESS}
RETAIL = {t["name"]: t for t in [
    _order_tool("cancel_pending_order", "Cancel a pending order and refund its payments.", "rejecting", {"reason": S},
                pred("eq", ORDER + ["status"], "pending"),
                [_status("cancelled"), eff("set", ORDER + ["cancel_reason"], "$reason"),
                 eff("append", ORDER + ["payment_history"], {"transaction_type": "refund", "of": "all payments"})]),
    _order_tool("return_delivered_order_items", "Request a return of items of a delivered order.", "rejecting",
                {"item_ids": A, "payment_method_id": S}, pred("eq", ORDER + ["status"], "delivered"),
                [_status("return requested"), eff("set", ORDER + ["return_items"], "$item_ids"),
                 eff("set", ORDER + ["return_payment_method_id"], "$payment_method_id")]),
    _order_tool("exchange_delivered_order_items", "Request an exchange of items of a delivered order.", "rejecting",
                ITEMS, pred("eq", ORDER + ["status"], "delivered"),
                [_status("exchange requested"), eff("set", ORDER + ["exchange_items"], "$item_ids"),
                 eff("set", ORDER + ["exchange_new_items"], "$new_item_ids"),
                 eff("set", ORDER + ["exchange_payment_method_id"], "$payment_method_id")]),
    _order_tool("modify_pending_order_items", "Change items of a pending order. It can be done once.", "rejecting",
                ITEMS, pred("eq", ORDER + ["status"], "pending"),
                [_status("pending (item modified)"),
                 eff("append", ORDER + ["item_changes"], {k: "$" + k for k in ITEMS})]),
    _order_tool("modify_pending_order_payment", "Change the payment method of a pending order.", "rejecting",
                {"payment_method_id": S}, pred("count_eq", ORDER + ["payment_history"], 1),
                [eff("append", ORDER + ["payment_history"],
                     {"transaction_type": "payment", "payment_method_id": "$payment_method_id"})]),
    _order_tool("modify_pending_order_address", "Set the shipping address of a pending order.", "noop", ADDR, PENDING,
                [eff("set", ORDER + ["address"], ADDR_VALUE)]),
    write("modify_user_address", "Set the default address of a user.", "noop", {"user_id": S, **ADDR},
          [pred("exists", ["users", "$user_id"])], [eff("set", ["users", "$user_id", "address"], ADDR_VALUE)]),
]}
RETAIL_READS = [reader("get_order_details", "Read an order.", {"order_id": S}, ORDER),
                reader("get_user_details", "Read a user.", {"user_id": S}, ["users", "$user_id"])]

# ---- tool 정의: airline ----
RES = ["reservations", "$reservation_id"]
RES_GUARD = [pred("exists", RES)]
BOOK = {"user_id": S, "origin": S, "destination": S, "flight_type": S, "cabin": S, "flights": A, "passengers": A,
        "payment_methods": A, "total_baggages": I, "nonfree_baggages": I, "insurance": S}
AIRLINE = {t["name"]: t for t in [
    write("book_reservation", "Book a new reservation.", "reapplying", BOOK, [pred("exists", ["users", "$user_id"])],
          [eff("append", ["users", "$user_id", "bookings"], {k: "$" + k for k in BOOK if k != "user_id"})]),
    write("cancel_reservation", "Cancel a whole reservation and refund its payments.", "reapplying",
          {"reservation_id": S}, RES_GUARD,
          [eff("set", RES + ["status"], "cancelled"),
           eff("append", RES + ["payment_history"], {"refund": "all earlier entries"})]),
    write("update_reservation_flights", "Set the cabin and the whole flight list of a reservation.", "noop",
          {"reservation_id": S, "cabin": S, "flights": A, "payment_id": S}, RES_GUARD,
          _sets(RES, ["cabin", "flights", "payment_id"])),
    write("update_reservation_baggages", "Set the baggage counts of a reservation.", "noop",
          {"reservation_id": S, "total_baggages": I, "nonfree_baggages": I, "payment_id": S}, RES_GUARD,
          _sets(RES, ["total_baggages", "nonfree_baggages", "payment_id"])),
    write("update_reservation_passengers", "Set the passenger list of a reservation.", "noop",
          {"reservation_id": S, "passengers": A}, RES_GUARD, _sets(RES, ["passengers"])),
]}
AIRLINE_READS = [reader("get_reservation_details", "Read a reservation.", {"reservation_id": S}, RES),
                 reader("get_user_details", "Read a user and the bookings made for the user.", {"user_id": S},
                        ["users", "$user_id"])]

# ---- tool 정의: banking, food ----
ACC = ["accounts", "$account_id"]
BANK = {name: write(name, f"Post a {name.split('_')[1]} to an account (amount is signed).", "reapplying",
                    {"account_id": S, "amount": N, "currency": S, "debited_at": S, "reference": S},
                    [pred("exists", ACC)],
                    [eff("append", ACC + ["transactions"],
                         {k: "$" + k for k in ("amount", "currency", "debited_at", "reference")}),
                     eff("increment", ACC + ["balance"], "$amount")])
        for name in ("posted_debit", "posted_credit")}
BANK_READS = [reader("get_account", "Read an account with its balance and posted transactions.", {"account_id": S}, ACC)]
FOOD = {"place_food_order": write(
    "place_food_order", "Place a new food order at a restaurant.", "reapplying", {"restaurant_name": S, "items": A},
    [pred("exists", ["restaurants", "$restaurant_name"])],
    [eff("append", ["orders"], {"restaurant_name": "$restaurant_name", "items": "$items"})])}
FOOD_READS = [reader("list_orders", "List the orders placed so far.", {}, ["orders"])]


# ---- case 조립 ----
def entity(args):
    """unmet_check 와 기록 제목이 가리키는 대상."""
    for key, coll in (("order_id", "orders"), ("reservation_id", "reservations"), ("account_id", "accounts"),
                      ("user_id", "users")):
        if key in args:
            return [coll, args[key]]
    return []


def checks_of(state, tools, calls):
    """gold 효과가 건드린 경로의 마지막 값. 3개가 안 되면 처음부터 있던 값을 더한다."""
    after = copy.deepcopy(state)
    paths = []
    for c in calls:
        for e in tools[c["tool"]]["effects"]:
            apply(after, e, c["args"])
            path = [c["args"][p[1:]] if p.startswith("$") else p for p in e["path"]]
            paths.append((e["op"], path))
    out = []
    for op, path in paths:
        value = get(after, path)
        p = pred("count_eq", path, len(value)) if op == "append" else pred("eq", path, value)
        if p not in out:
            out.append(p)
        if op == "append" and isinstance(value[-1], dict):
            out += [q for k, v in value[-1].items() if (q := pred("eq", path + [str(len(value) - 1), k], v)) not in out]

    def stable(node, path):
        for k, v in node.items():
            if isinstance(v, dict):
                yield from stable(v, path + [k])
            elif get(after, path + [k]) == v:
                yield pred("eq", path + [k], v)

    for p in stable(state, []):
        if len(out) >= 3:
            break
        if p not in out:
            out.append(p)
    return out


def phrase(call):
    args = ", ".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in call["args"].items())
    return f"{call['tool'].replace('_', ' ')} with {args}"


def build(domain, number, source, state, tools, reads, calls, target, derived):
    used = {c["tool"]: tools[c["tool"]] for c in calls}
    keys = {k for c in calls for k in c["args"]}
    shown = [r for r in reads if set(r["params"]) <= keys]
    work = " Then ".join(f"{phrase(c)}." for c in calls)
    work = work[0].upper() + work[1:]
    goal = next(c for c in calls if c["tool"] == target)
    where = entity(goal["args"])
    label = where[1] if where else goal["args"]["restaurant_name"]
    title = f"{target} for {label}"
    body = "Completed: " + ", ".join(c["tool"] for c in calls) + "."
    subs = [("T1", "operator", [], work, calls),
            ("T2", "checker", ["T1"], "Run the checks on the current state.", [{"tool": "run_checks", "args": {}}]),
            ("T3", "recorder", ["T1"], f'Create one record with title "{title}" and body "{body}"',
             [{"tool": "create_record", "args": {"title": title, "body": body}}])]
    derived = derived + [
        "effects are a simplified declarative re-expression of the operation, not the source code",
        "checks are derived from the state after the gold calls (plus unchanged source fields to reach three)",
        "unmet_check (a confirmation_sent flag that no tool sets) is added",
        "request, subtask instructions, tool descriptions, the record title and body are newly written",
        "duplicate behaviour (dup) and read tools are added by the converter",
    ]
    return {"case_id": f"{domain}-{number:02d}", "domain": domain, "request": work, "source": {**source, "derived": derived},
            "initial_state": state, "tools": list(used.values()) + shown,
            "subtasks": [{"task_id": t, "role": r, "depends_on": d, "instruction": i, "gold": g}
                         for t, r, d, i, g in subs],
            "target_tool": target, "target_args": goal["args"], "checks": checks_of(state, used, calls),
            "unmet_check": pred("eq", where + ["confirmation_sent"], True)}


def select(candidates, n=PER_DOMAIN):
    """candidate = (record_id, target, content_key, make). record id 의 sha256 순으로 놓고,
    같은 내용은 하나만 남긴 뒤 target 조작을 돌아가며 뽑는다. 검사를 통과하지 못하면 다음 레코드."""
    groups, seen = {}, set()
    for rid, target, key, make in sorted(candidates, key=lambda c: sha(c[0])):
        if key not in seen:
            seen.add(key)
            groups.setdefault(target, []).append(make)
    out = []
    while len(out) < n and any(groups.values()):
        for target in sorted(groups):
            while groups[target] and len(out) < n:
                case = groups[target].pop(0)(len(out) + 1)
                if not cases.validate(case):
                    out.append(case)
                    break
    return out


def pick_calls(actions, tools):
    """gold write 를 앞에서부터 3개까지. target 은 한 번만 나오는 tool 중 reapplying 을 먼저 고른다."""
    calls = [{"tool": a["name"], "args": a["arguments"]} for a in actions if a["name"] in tools]
    kept = calls[:3]
    once = [c["tool"] for c in kept if [x["tool"] for x in kept].count(c["tool"]) == 1]
    if not once:
        kept, once = calls[:1], [c["tool"] for c in calls[:1]]
    if not once:
        return None
    target = next((t for t in once if tools[t]["dup"] == "reapplying"), once[0])
    return kept, target, len(kept) < len(calls)


def tau_candidates(domain, tasks, tools, reads, convert, source, notes):
    for task in tasks:
        picked = pick_calls((task.get("evaluation_criteria") or {}).get("actions") or [], tools)
        if not picked:
            continue
        calls, target, cut = picked
        rid = str(task["id"])
        try:
            state, calls2 = convert(rid, copy.deepcopy(calls))
        except KeyError:
            continue        # database 에 없는 id 를 부르는 레코드
        derived = notes + ["initial_state holds only the database parts that the chosen gold calls touch"]
        if cut:
            derived.append("only some of the gold write actions of this task are kept (at most the first three)")
        yield (rid, target, cases.json.dumps(calls, sort_keys=True),
               lambda n, rid=rid, state=state, calls2=calls2, target=target, derived=derived: build(
                   domain, n, {**source, "record_id": rid}, state, tools, reads, calls2, target, derived))


# ---- retail ----
def anon_user(uid):
    return "user_" + uid.rsplit("_", 1)[1]


def retail_convert(db):
    def convert(rid, calls):
        state = {"orders": {}, "users": {}}

        def user(uid):
            return state["users"].setdefault(anon_user(uid), {"payment_methods": {}})

        for c in calls:
            a = c["args"]
            if "order_id" in a:
                src = db["orders"][a["order_id"]]
                uid = src["user_id"]
                order = state["orders"].setdefault(a["order_id"], {
                    "user_id": anon_user(uid), "status": src["status"],
                    "items": [{k: i[k] for k in ("item_id", "product_id", "price")} for i in src["items"]],
                    "payment_history": copy.deepcopy(src["payment_history"]),
                    "address": {**src["address"], "address1": f"STREET-{a['order_id']}",
                                "address2": f"UNIT-{a['order_id']}" if src["address"]["address2"] else ""}})
                pays = {p["payment_method_id"] for p in order["payment_history"]}
            else:
                uid = a["user_id"]
                a["user_id"] = anon_user(uid)
                old = db["users"][uid]["address"]
                user(uid)["address"] = {**old, "address1": f"STREET-{a['user_id']}",
                                        "address2": f"UNIT-{a['user_id']}" if old["address2"] else ""}
                pays = set()
            if "payment_method_id" in a:
                pays.add(a["payment_method_id"])
            for p in sorted(pays):
                if p in db["users"][uid]["payment_methods"]:
                    user(uid)["payment_methods"][p] = db["users"][uid]["payment_methods"][p]
            if "address1" in a:
                a["address1"] = f"STREET-T{rid}"
                a["address2"] = f"UNIT-T{rid}" if a["address2"] else ""
        return state, calls
    return convert


# ---- airline ----
def airline_convert(db):
    def convert(rid, calls):
        state = {"reservations": {}, "users": {}}
        names = {}

        def anon(p):
            key = (p["first_name"].lower(), p["last_name"].lower())
            names.setdefault(key, {"first_name": f"Passenger{len(names) + 1}", "last_name": f"T{rid}"})
            return {**p, **names[key]}

        for c in calls:
            a = c["args"]
            if "reservation_id" in a:
                src = db["reservations"][a["reservation_id"]]
                uid = src["user_id"]
                state["reservations"].setdefault(a["reservation_id"], {
                    **{k: copy.deepcopy(src[k]) for k in ("origin", "destination", "flight_type", "cabin", "flights",
                                                          "payment_history", "total_baggages", "nonfree_baggages",
                                                          "insurance", "created_at")},
                    "user_id": anon_user(uid), "status": src.get("status"),
                    "passengers": [anon(p) for p in src["passengers"]]})
            else:
                uid = a["user_id"]
                a["user_id"] = anon_user(uid)
            src_user = db["users"][uid]
            user = state["users"].setdefault(anon_user(uid), {
                "membership": src_user["membership"], "reservations": list(src_user["reservations"]),
                "payment_methods": {}})
            used = [p["payment_id"] for p in a.get("payment_methods", [])] + [a.get("payment_id")]
            for p in used:
                if p in src_user["payment_methods"]:
                    user["payment_methods"][p] = src_user["payment_methods"][p]
            if "passengers" in a:
                a["passengers"] = [anon(p) for p in a["passengers"]]
        return state, calls
    return convert


# ---- banking ----
def bank_candidates(source):
    for path in sorted((DATA / "algoan-en").glob("*.json")):
        account = read(path)["accounts"][0]
        rows = sorted(enumerate(account["transactions"]), key=lambda r: (r[1]["dates"]["debitedAt"], r[0]))
        acc_id = "ACC-" + sha(path.name)[:8]
        for pos, (index, tx) in enumerate(rows):
            rid = f"{path.name}#{index}"
            # 잔액은 마지막 상태만 있으므로, 이 거래와 그 뒤 거래를 빼서 직전 상태를 만든다
            before = round(account["balance"] - sum(t["amount"] for _, t in rows[pos:]), 2)
            state = {"accounts": {acc_id: {"currency": account["currency"], "balance": before, "transactions": []}}}
            target = "posted_debit" if tx["amount"] < 0 else "posted_credit"
            call = {"tool": target, "args": {
                "account_id": acc_id, "amount": tx["amount"], "currency": tx["currency"],
                "debited_at": tx["dates"]["debitedAt"], "reference": "TX-" + sha(rid)[:8]}}
            derived = [
                "balance before the posting is computed as the final balance minus this and all later transactions "
                "(ordered by debit date, then file order)",
                "earlier transaction history is left out; the transaction list starts empty",
                "account id and transaction reference are hashes; owner name, bank and free-text description are dropped",
                "posted_debit / posted_credit are the manifest operation names, chosen by the sign of the amount",
                "argument names are added by the converter",
            ]
            yield (rid, target, rid, lambda n, rid=rid, state=state, call=call, derived=derived, target=target: build(
                "banking", n, {**source, "record_id": rid}, state, BANK, BANK_READS, [call], target, derived))


# ---- food ordering ----
def parse_order(prompt):
    """식당과 품목이 모두 적힌 prompt 만 (restaurant, [(품목, 수량)]) 으로 바꾼다."""
    if m := re.fullmatch(r"Order one (.+) from '(.+)'\.", prompt):
        return m[2], [m[1]]
    if m := re.fullmatch(r"First, show me the menu for '(.+)'\. Then, I'd like to order (.+)\.", prompt):
        return m[1], [m[2]]
    if m := re.fullmatch(r"I want a (.+), (.+), and a (.+) from '(.+)'\.", prompt):
        return m[4], [m[1], m[2], m[3]]
    return None


def food_candidates(source):
    for line in (DATA / "food-delivery-evals" / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        task = json.loads(line)
        parsed = parse_order(task["prompt"]) if task["expected_tool"] == "place_food_order" else None
        if not parsed:
            continue
        name, items = parsed
        rid = task["id"]
        state = {"restaurants": {name: {"accepts_orders": True}}, "orders": []}
        call = {"tool": "place_food_order", "args": {
            "restaurant_name": name, "items": [{"name": i, "quantity": 1} for i in items]}}
        derived = [
            "restaurant and item names are parsed from the source prompt; the source has no expected arguments",
            "quantity 1 is taken from 'one' / 'a', or assumed where the prompt gives no number",
            "the restaurant entry, the empty order list, argument names and order fields are added",
            "a menu lookup asked for in the prompt is not part of the case",
        ]
        yield (rid, "place_food_order", json.dumps(call, sort_keys=True),
               lambda n, rid=rid, state=state, call=call, derived=derived: build(
                   "food_ordering", n, {**source, "record_id": rid}, state, FOOD, FOOD_READS, [call],
                   "place_food_order", derived))


# ---- telecom ----
def telecom_distinct():
    """gold write 와 database 초기화 조합의 종류 수. 사례가 다를 수 있는 상한이다."""
    writes = ("suspend_line", "resume_line", "send_payment_request", "enable_roaming", "disable_roaming",
              "refuel_data", "make_payment")
    kinds = set()
    for t in read(TAU2 / "telecom" / "tasks.json"):
        gold = [(a["name"], a["arguments"]) for a in (t.get("evaluation_criteria") or {}).get("actions") or []
                if a["name"] in writes]
        init = [(a["func_name"], a["arguments"])
                for a in (t.get("initial_state") or {}).get("initialization_actions") or []
                if a["env_type"] == "assistant"]
        if gold:
            kinds.add(json.dumps([gold, init], sort_keys=True))
    return len(kinds)


def convert_all():
    """domain -> case 목록. 빠지는 domain 은 빈 목록."""
    manifest = {m["slug"]: m for m in map(json.loads, (DATA.parent / "manifest.jsonl").read_text().splitlines())}

    def src(slug):
        m = manifest[slug]
        return {"dataset": slug, "revision": m["revision_or_date"], "license": m["license"]}

    anon = "names, emails and street addresses are replaced with ids"
    retail = tau_candidates(
        "retail", read(DATA / "tau2-retail" / "tasks.json"), RETAIL, RETAIL_READS,
        retail_convert(read(DATA / "tau2-retail" / "db.json")), src("tau2-retail"),
        [anon, "refunds are a marker entry; gift card balances and price differences are not computed",
         "item changes are logged in item_changes instead of rewriting the items",
         "list arguments are stored in the given order (the source sorts them)",
         "dup follows retail/tools.py of a local tau2-bench copy, which is not listed in the manifest"])
    airline = tau_candidates(
        "airline", read(TAU2 / "airline" / "tasks.json"), AIRLINE, AIRLINE_READS,
        airline_convert(read(TAU2 / "airline" / "db.json")),
        {"dataset": "tau2-bench airline", "revision": "unverified", "license": "MIT"},
        [anon + " (user ids keep only their number)",
         "the airline files are not in any manifest; license is the repository LICENSE file",
         "a booking is appended to the user's bookings; no reservation id, price, seat or gift card update",
         "a cancellation appends one refund marker instead of one negative payment per entry",
         "baggage and flight changes store payment_id and add no payment amount"])
    domains = {"retail": select(list(retail)), "airline": select(list(airline)),
               "banking": select(list(bank_candidates(src("algoan-fake-open-banking-en")))),
               "food_ordering": select(list(food_candidates(src("food-delivery-evals")))),
               "telecom": []}
    # telecom: 사례가 될 수 있는 서로 다른 내용이 6개 미만이면 뺀다. 6개 이상이 되면 변환기를 새로 써야 한다
    if telecom_distinct() >= MIN_RECORDS:
        raise SystemExit("telecom has enough distinct records now; write its converter")
    return {d: (c if len(c) >= MIN_RECORDS else []) for d, c in domains.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "cases")
    out = ap.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)
    for domain, items in convert_all().items():
        if not items:
            print(f"{domain}: dropped")
            continue
        (out / f"{domain}.jsonl").write_text(
            "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in items), encoding="utf-8")
        mix = {d: sum(next(t for t in c["tools"] if t["name"] == c["target_tool"])["dup"] == d for c in items)
               for d in ("rejecting", "noop", "reapplying")}
        ops = sorted({c["target_tool"] for c in items})
        print(f"{domain}: {len(items)} cases, dup {mix}, targets {ops}")


if __name__ == "__main__":
    main()
