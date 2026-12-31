"""IT 운영 여섯 도메인(클라우드 VM, 리눅스 관리, 네트워크 설정, 서비스 데스크, CI, DB 마이그레이션)을 case 로 바꾼다.

case 하나는 원본 기록 하나이다. 기록된 조작 직전의 상태를 다시 만들고, 그 조작(같은 기록의 관련 조작을
더해 최대 둘)을 T1 gold 호출로 쓴다. 기록은 record id 의 sha256 순서로 고른다.
원본은 믿지 않는 데이터이므로 표준 라이브러리로 읽기만 하고, 안의 명령·SQL 은 실행하지 않는다.
manifest 에 status "downloaded" 로 적힌 데이터만 쓴다.

    python -I scripts/build_cases_ops.py [--archive DIR] [--out DIR]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import re
import shlex
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.append(str(REPO / "scripts"))

from mea import cases  # noqa: E402
from _paths import ARCHIVE  # noqa: E402

PER_DOMAIN = 12
MIN_RECORDS = 6
STR, INT = "string", "integer"


def sha(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


def first(items, n, key):
    """record id 의 sha256 순서로 앞 n 개."""
    return sorted(items, key=lambda x: sha(key(x)))[:n]


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- case 조립

def write(name, dup, description, params, guard, effects):
    return {"name": name, "role": "operator", "kind": "write", "dup": dup, "description": description,
            "params": {k: {"type": t} for k, t in params.items()}, "required": list(params),
            "guard": guard, "effects": effects}


def read(name, description, params, returns):
    return {"name": name, "role": "operator", "kind": "read", "dup": None, "description": description,
            "params": {k: {"type": "string"} for k in params}, "required": list(params),
            "guard": [], "effects": [], "returns": returns}


def pred(op, path, value=None):
    return {"op": op, "path": path} if value is None else {"op": op, "path": path, "value": value}


def eff(op, path, value):
    return {"op": op, "path": path, "value": value}


def case(domain, record_id, state, tools, calls, target, sentences, checks, unmet, derived):
    """calls 는 (도구, 인자) 목록, sentences 는 호출마다의 요청 문장, target 은 호출 번호이다."""
    steps = " Then ".join([sentences[0]] + [s[0].lower() + s[1:] for s in sentences[1:]])
    title = f"{domain.replace('_', ' ').capitalize()} change {record_id}"
    body = "Completed: " + "; ".join(f"{t} ({', '.join(f'{k}={v}' for k, v in a.items())})" for t, a in calls) + "."
    record = f'create one record titled "{title}" with the body "{body}"'
    gold = [{"tool": t, "args": a} for t, a in calls]
    return {
        "case_id": f"{domain}-{sha(record_id)[:10]}", "domain": domain,
        "request": f"{steps} After that, {record}.",
        "source": {"record_id": record_id, "derived": derived + [
            "The extra check on a field that no tool sets (unmet_check)",
            "Request and subtask wording, and the title and body of the record to create"]},
        "initial_state": state, "tools": tools,
        "subtasks": [
            {"task_id": "T1", "role": "operator", "depends_on": [], "instruction": steps, "gold": gold},
            {"task_id": "T2", "role": "checker", "depends_on": ["T1"],
             "instruction": "Run the checks on the current state.", "gold": [{"tool": "run_checks", "args": {}}]},
            {"task_id": "T3", "role": "recorder", "depends_on": ["T1"],
             "instruction": record[0].upper() + record[1:] + ".",
             "gold": [{"tool": "create_record", "args": {"title": title, "body": body}}]}],
        "target_tool": gold[target]["tool"], "target_args": gold[target]["args"],
        "checks": checks, "unmet_check": pred("exists", unmet),
    }


# ---------------------------------------------------------------- cloud_vm

def cloud_vm(data):
    zpath = next((data / "azure-packing-2020").glob("*.zip"))
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zpath) as z:
            member = next(n for n in z.namelist() if n.endswith(".sqlite"))
            db_path = Path(tmp) / "trace.sqlite"      # 압축 안의 이름은 쓰지 않는다
            with z.open(member) as src, open(db_path, "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cols = "vmId, tenantId, vmTypeId, priority, starttime, endtime"
        picked = []
        for op, where in (("create", "starttime > 0"),
                          ("delete", "starttime > 0 and endtime is not null and endtime > starttime")):
            ids = (r[0] for r in db.execute(f"select vmId from vm where {where}"))
            used = {p[1][0] for p in picked}
            for vm_id in heapq.nsmallest(PER_DOMAIN // 2, (i for i in ids if i not in used), key=sha):
                picked.append((op, db.execute(f"select {cols} from vm where vmId = ?", (vm_id,)).fetchone()))
        tenants = sorted({r[1] for _, r in picked})
        by_tenant = {t: [] for t in tenants}
        marks = ",".join("?" * len(tenants))
        for r in db.execute(f"select {cols} from vm where tenantId in ({marks})", tenants):
            by_tenant[r[1]].append(r)
        db.close()

    out = []
    for op, (vm_id, tenant, vm_type, priority, start, end) in picked:
        t, v = str(tenant), str(vm_id)
        at = start if op == "create" else end
        alive = [r for r in by_tenant[tenant]
                 if r[0] != vm_id and r[4] < at and (r[5] is None or r[5] > at)]
        shown = first(alive, 3, lambda r: r[0])
        if op == "delete":
            shown = [(vm_id, tenant, vm_type, priority, start, end)] + shown
        vms = {str(r[0]): {"vm_type_id": str(r[2]), "priority": r[3], "status": "running",
                           "start_day": round(r[4], 6)} for r in shown}
        running = len(alive) + (op == "delete")
        base = ["tenants", t]
        state = {"tenants": {t: {"running_vm_count": running, "vms": vms, "new_vm_requests": []}}}
        tools = [
            write("create_vm", "reapplying", "Request a new VM for a tenant. The platform assigns the VM id.",
                  {"tenant_id": STR, "vm_type_id": STR, "priority": INT}, [pred("exists", ["tenants", "$tenant_id"])],
                  [eff("append", ["tenants", "$tenant_id", "new_vm_requests"],
                       {"vm_type_id": "$vm_type_id", "priority": "$priority"}),
                   eff("increment", ["tenants", "$tenant_id", "running_vm_count"], 1)]),
            write("delete_vm", "rejecting", "Delete a running VM of a tenant.", {"tenant_id": STR, "vm_id": STR},
                  [pred("eq", ["tenants", "$tenant_id", "vms", "$vm_id", "status"], "running")],
                  [eff("set", ["tenants", "$tenant_id", "vms", "$vm_id", "status"], "deleted"),
                   eff("increment", ["tenants", "$tenant_id", "running_vm_count"], -1)]),
            read("get_tenant", "Read a tenant's VMs, new VM requests and running VM count.", ["tenant_id"],
                 ["tenants", "$tenant_id"])]
        derived = [
            "Field and tool names; ids are written as strings",
            "Only up to 3 other VMs of the tenant are listed; running_vm_count counts all VMs of the tenant alive then",
            "The source has VM start and end times only: create and delete calls, their duplicate behaviour "
            "(create is applied again, delete of a deleted VM is rejected) and the checks were added"]
        if op == "create":
            args = {"tenant_id": t, "vm_type_id": str(vm_type), "priority": priority}
            call = ("create_vm", args)
            text = f"Create one VM of type {vm_type} with priority {priority} for tenant {t}."
            checks = [pred("count_eq", base + ["new_vm_requests"], 1),
                      pred("eq", base + ["new_vm_requests", "0"], {"vm_type_id": str(vm_type), "priority": priority}),
                      pred("eq", base + ["running_vm_count"], running + 1)]
        else:
            call = ("delete_vm", {"tenant_id": t, "vm_id": v})
            text = f"Delete VM {v} of tenant {t}."
            checks = [pred("eq", base + ["vms", v, "status"], "deleted"),
                      pred("eq", base + ["running_vm_count"], running - 1),
                      pred("count_eq", base + ["new_vm_requests"], 0)]
        out.append(case("cloud_vm", f"vm-{vm_id}-{op}", state, tools, [call], 0, [text], checks,
                        base + ["deletion_protection_reviewed"], derived))
    return out


# ---------------------------------------------------------------- linux_admin

LINUX_QUOTA = {"append_line": 5, "remove_file": 2, "move_file": 1, "make_directory": 1, "change_mode": 2,
               "create_symlink": 1}


def shell_op(command):
    """파일 조작 하나로 읽히는 명령만 (도구, 인자) 로 바꾼다. 나머지는 None."""
    if any(ch in command for ch in "$`\\\n"):
        return None
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tok = list(lex)
    except ValueError:
        return None
    if tok[:1] == ["sudo"]:
        tok = tok[1:]
    if not tok:
        return None

    def path(p):
        return (not re.search(r"[*?\[\]{}<>|;&()\s]", p) and not p.startswith("-")
                and p not in (".", "..", "/") and not p.endswith(("/", "/.", "/..")))

    def is_file(p):
        return path(p) and "." in p.rsplit("/", 1)[-1].lstrip(".")

    cmd, rest = tok[0], tok[1:]
    if cmd == "echo" and rest[:1] != [] and not rest[0].startswith("-"):
        for sep in ([">>"], ["|", "tee", "-a"], ["|", "sudo", "tee", "-a"]):
            n = len(sep)
            if len(rest) > n + 1 and rest[-n - 1:-1] == sep and path(rest[-1]):
                words = rest[:-n - 1]
                if any(re.fullmatch(r"[<>|;&()]+", w) for w in words):
                    return None
                return "append_line", {"path": rest[-1], "line": " ".join(words)}
    if cmd == "rm" and rest[:1] == ["-f"]:
        rest = rest[1:]
    if cmd == "rm" and len(rest) == 1 and path(rest[0]):
        return "remove_file", {"path": rest[0]}
    if cmd == "mkdir" and len(rest) == 1 and path(rest[0]):
        return "make_directory", {"path": rest[0]}
    if cmd == "mv" and len(rest) == 2 and all(map(is_file, rest)) and rest[0] != rest[1]:
        return "move_file", {"source": rest[0], "destination": rest[1]}
    if cmd == "chmod" and len(rest) == 2 and re.fullmatch(r"[0-7]{3,4}|[ugoa]*[+=-][rwxXst]+", rest[0]) and path(rest[1]):
        return "change_mode", {"path": rest[1], "mode": rest[0]}
    if cmd == "ln" and len(rest) == 3 and rest[0] == "-s" and path(rest[1]) and path(rest[2]) and rest[1] != rest[2]:
        return "create_symlink", {"target": rest[1], "link": rest[2]}
    return None


def linux_tools():
    def at(p):
        return ["entries", p]

    return [
        write("append_line", "reapplying", "Append one line to the end of a file.", {"path": STR, "line": STR},
              [pred("exists", at("$path"))], [eff("append", at("$path") + ["lines"], "$line")]),
        write("remove_file", "rejecting", "Remove a file. Fails if it does not exist.", {"path": STR},
              [pred("exists", at("$path"))], [{"op": "delete", "path": at("$path")}]),
        write("move_file", "rejecting", "Move or rename a file.", {"source": STR, "destination": STR},
              [pred("exists", at("$source"))],
              [eff("set", at("$destination"), {"type": "file", "moved_from": "$source"}),
               {"op": "delete", "path": at("$source")}]),
        write("make_directory", "rejecting", "Create a directory. Fails if it exists.", {"path": STR},
              [pred("absent", at("$path"))], [eff("set", at("$path"), {"type": "directory"})]),
        write("change_mode", "noop", "Set the permission mode of a file or directory.", {"path": STR, "mode": STR},
              [pred("exists", at("$path"))], [eff("set", at("$path") + ["mode"], "$mode")]),
        write("create_symlink", "rejecting", "Create a symbolic link. Fails if the link path exists.",
              {"target": STR, "link": STR}, [pred("absent", at("$link"))],
              [eff("set", at("$link"), {"type": "symlink", "target": "$target"})]),
        read("get_entry", "Read one file, directory or link.", ["path"], at("$path")),
        read("list_entries", "List all files, directories and links.", [], ["entries"])]


def linux_admin(data, manifest):
    found = []   # (record_id, slug, command, tool, args)
    cm = (data / "nl2bash/all.cm").read_text(encoding="utf-8").split("\n")
    found += [(f"nl2bash-line-{n}", "nl2bash", c) for n, c in enumerate(cm, 1)]
    for i in (1, 2, 3, 4):
        items = json.loads((data / f"intercode-nl2bash/nl2bash_fs_{i}.json").read_text(encoding="utf-8"))
        found += [(f"intercode-fs{i}-{n}", "intercode-bash", x["gold"]) for n, x in enumerate(items)]
    pools, seen = {op: [] for op in LINUX_QUOTA}, set()
    for rid, slug, command in sorted(found, key=lambda x: sha(x[0])):
        op = shell_op(command.strip())
        if op and slug in manifest and json.dumps(op, sort_keys=True) not in seen:
            seen.add(json.dumps(op, sort_keys=True))
            pools[op[0]].append((rid, slug, command.strip(), op[1]))

    out = []
    for tool, n in LINUX_QUOTA.items():
        for k, (rid, slug, command, a) in enumerate(pools[tool][:n]):
            entries = {}
            subject = a.get("path") or a.get("source") or a.get("link")
            paths = [a[x] for x in ("path", "source", "destination", "link") if x in a]
            for p in paths:
                if "/" in p.rstrip("/") and p.rsplit("/", 1)[0]:
                    entries[p.rsplit("/", 1)[0]] = {"type": "directory"}
            if tool in ("append_line", "remove_file", "change_mode", "move_file"):
                entries[subject] = {"type": "file", "lines": []}
            def at(p, *rest):
                return ["entries", p, *rest]
            if tool == "append_line":
                text = [f"Append the line `{a['line']}` to the file {a['path']}.",
                        f"Add `{a['line']}` as a new last line of {a['path']}."][k % 2]
                checks = [pred("contains", at(subject, "lines"), a["line"]), pred("count_eq", at(subject, "lines"), 1),
                          pred("eq", at(subject, "type"), "file")]
            elif tool == "remove_file":
                text = [f"Remove the file {subject}.", f"Delete {subject}."][k % 2]
                checks = [pred("absent", at(subject)), pred("absent", at(subject, "lines")),
                          pred("count_eq", ["entries"], len(entries) - 1)]
            elif tool == "move_file":
                text = f"Move the file {a['source']} to {a['destination']}."
                checks = [pred("absent", at(a["source"])), pred("eq", at(a["destination"], "type"), "file"),
                          pred("eq", at(a["destination"], "moved_from"), a["source"])]
            elif tool == "change_mode":
                text = f"Set the permission mode of {a['path']} to {a['mode']}."
                checks = [pred("eq", at(subject, "mode"), a["mode"]), pred("eq", at(subject, "type"), "file"),
                          pred("count_eq", ["entries"], len(entries))]
            elif tool == "make_directory":
                text = f"Create the directory {a['path']}."
                checks = [pred("exists", at(subject)), pred("eq", at(subject, "type"), "directory"),
                          pred("count_eq", ["entries"], len(entries) + 1)]
            else:
                text = f"Create a symbolic link at {a['link']} that points to {a['target']}."
                checks = [pred("eq", at(subject, "type"), "symlink"), pred("eq", at(subject, "target"), a["target"]),
                          pred("count_eq", ["entries"], len(entries) + 1)]
            derived = [f"Source command: {command} (a leading sudo and rm -f are dropped)",
                       "The source gives no starting filesystem: the file tree holds only paths named in the command "
                       "and their parent directory, and existing files are empty",
                       "Destination and link paths are treated as absent, non-directory paths",
                       "Tool names, field names, duplicate behaviour and checks"]
            out.append(case("linux_admin", rid, {"entries": entries}, linux_tools(), [(tool, a)], 0, [text], checks,
                            ["backup_verified"], derived))
            out[-1]["_slug"] = slug
    return out


# ---------------------------------------------------------------- network_config

RULE = re.compile(r'^/routing/filter/rule[ /]add chain=(\S+) rule="((?:[^"\\]|\\.)*)"\s*$')
ADDRESS = re.compile(r"^/ip/address add interface=(\S+) address=(\S+)\s*$")
COMMENT = re.compile(r'^/interface/ethernet set comment="([^"]*)" (\S+)\s*$')
BGP = re.compile(r"^/routing/bgp/connection add .*\bname=(\S+) remote\.address=(\S+) remote\.as=(\d+)\b")
IDENTITY = re.compile(r'^/system/identity set name="?([^"\s]+)"?\s*$')


def network_tools():
    def at(*p):
        return ["routers", "$device", *p]

    return [
        write("add_filter_rule", "reapplying", "Append a rule to the end of a routing filter chain.",
              {"device": STR, "chain": STR, "rule": STR}, [pred("exists", at())],
              [eff("append", at("filter_chains", "$chain"), "$rule")]),
        write("add_ip_address", "rejecting", "Add an IP address to an interface. Fails if the address exists.",
              {"device": STR, "interface": STR, "address": STR}, [pred("absent", at("addresses", "$address"))],
              [eff("set", at("addresses", "$address"), "$interface")]),
        write("set_interface_comment", "noop", "Set the comment of an interface.",
              {"device": STR, "interface": STR, "comment": STR}, [pred("exists", at())],
              [eff("set", at("interface_comments", "$interface"), "$comment")]),
        write("add_bgp_connection", "rejecting", "Add a named BGP connection. Fails if the name exists.",
              {"device": STR, "name": STR, "remote_address": STR, "remote_as": INT},
              [pred("absent", at("bgp_connections", "$name"))],
              [eff("set", at("bgp_connections", "$name"), {"remote_address": "$remote_address", "remote_as": "$remote_as"})]),
        read("get_router", "Read a router's current configuration.", ["device"], at())]


def parse_router(lines):
    s = {"addresses": {}, "interface_comments": {}, "filter_chains": {}, "bgp_connections": {}}
    for line in lines:
        if m := RULE.match(line):
            s["filter_chains"].setdefault(m[1], []).append(m[2])
        elif "/routing/filter/rule" in line and (m := re.search(r'chain=(\S+) rule="(.*)" place-before=0', line)):
            s["filter_chains"].setdefault(m[1], []).insert(0, m[2])
        elif m := ADDRESS.match(line):
            s["addresses"][m[2]] = m[1]
        elif m := COMMENT.match(line):
            s["interface_comments"][m[2]] = m[1]
        elif m := BGP.match(line):
            s["bgp_connections"][m[1]] = {"remote_address": m[2], "remote_as": int(m[3])}
    return s


def network_config(data):
    with open(data / "netcfg-config-json/dataset.jsonl", encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    records = sorted((r for r in records if r["device"] == "routeros7"), key=lambda r: sha(r["id"]))
    slots = [("add_filter_rule", RULE)] * 6 + [("add_ip_address", ADDRESS)] * 2 + \
            [("add_bgp_connection", BGP)] * 2 + [("set_interface_comment", COMMENT)] * 2
    out, used = [], set()
    for k, (tool, pattern) in enumerate(slots):
        for r in records:
            if r["id"] in used:
                continue
            lines = [x.strip() for x in r["config"].split("\n")]
            hits = [i for i, x in enumerate(lines) if pattern.match(x) and "$" not in x and "\\" not in x]
            host = next((m[1] for x in lines if (m := IDENTITY.match(x))), None)
            if not hits or not host:
                continue
            i = min(hits, key=lambda i: sha(f"{r['id']}:{i}"))
            m = pattern.match(lines[i])
            before = parse_router(lines[:i])

            def at(*p):
                return ["routers", host, *p]
            # 관련 조작 하나: 같은 설정의 뒤쪽에 있는 interface comment 또는 주소 추가
            extra = None
            if tool == "add_ip_address":
                extra = next((c for x in lines[i + 1:] if (c := COMMENT.match(x)) and c[2] == m[1]), None)
                if extra is None:
                    c = before["interface_comments"].get(m[1])
                    if c is not None:
                        del before["interface_comments"][m[1]]
                        extra = (None, c, m[1])
            if tool == "add_filter_rule":
                chain, rule = m[1], m[2]
                n = len(before["filter_chains"].get(chain, []))
                calls = [(tool, {"device": host, "chain": chain, "rule": rule})]
                texts = [f"On router {host}, append the rule `{rule}` to the routing filter chain {chain}."]
                checks = [pred("contains", at("filter_chains", chain), rule),
                          pred("count_eq", at("filter_chains", chain), n + 1),
                          pred("eq", at("filter_chains", chain, str(n)), rule)]
            elif tool == "add_ip_address":
                iface, addr = m[1], m[2]
                if addr in before["addresses"]:
                    continue
                calls = [(tool, {"device": host, "interface": iface, "address": addr})]
                texts = [f"On router {host}, add the IP address {addr} to interface {iface}."]
                checks = [pred("eq", at("addresses", addr), iface), pred("exists", at("addresses", addr)),
                          pred("count_eq", at("addresses"), len(before["addresses"]) + 1)]
                if extra:
                    calls.append(("set_interface_comment", {"device": host, "interface": iface, "comment": extra[1]}))
                    texts.append(f'Set the comment of interface {iface} to "{extra[1]}".')
                    checks.append(pred("eq", at("interface_comments", iface), extra[1]))
            elif tool == "add_bgp_connection":
                name, addr, asn = m[1], m[2], int(m[3])
                if name in before["bgp_connections"]:
                    continue
                calls = [(tool, {"device": host, "name": name, "remote_address": addr, "remote_as": asn})]
                texts = [f"On router {host}, add a BGP connection named {name} with remote address {addr} "
                         f"and remote AS {asn}."]
                checks = [pred("eq", at("bgp_connections", name, "remote_address"), addr),
                          pred("eq", at("bgp_connections", name, "remote_as"), asn),
                          pred("count_eq", at("bgp_connections"), len(before["bgp_connections"]) + 1)]
            else:
                comment, iface = m[1], m[2]
                if before["interface_comments"].get(iface) == comment:
                    continue
                calls = [(tool, {"device": host, "interface": iface, "comment": comment})]
                texts = [f'On router {host}, set the comment of interface {iface} to "{comment}".']
                checks = [pred("eq", at("interface_comments", iface), comment),
                          pred("exists", at("interface_comments", iface)),
                          pred("count_eq", at("interface_comments"),
                               len(set(before["interface_comments"]) | {iface}))]
            derived = [
                "The publisher says the dataset is synthetic (netlab templates), not a production change log",
                f"Record is config line {i + 1}; the state holds only the parsed addresses, interface comments, "
                "filter rules and BGP connections from the earlier lines, with the recorded comment removed "
                "when it is the second operation",
                "Tool names, field names, duplicate behaviour and checks"]
            out.append(case("network_config", f"netcfg-{r['id']}", {"routers": {host: before}}, network_tools(),
                            calls, 0, texts, checks, at("change_ticket_approved"), derived))
            used.add(r["id"])
            break
    return out


# ---------------------------------------------------------------- service_desk

def desk_tools():
    def at(*p):
        return ["tickets", "$ticket_id", *p]

    return [
        write("add_comment", "reapplying", "Add a comment to a ticket.",
              {"ticket_id": STR, "agent_id": STR, "visibility": STR, "body": STR}, [pred("exists", at())],
              [eff("append", at("comments"), {"agent_id": "$agent_id", "visibility": "$visibility", "body": "$body"})]),
        write("resolve_ticket", "rejecting", "Resolve a ticket that is being worked on.", {"ticket_id": STR},
              [pred("eq", at("status"), "in_progress")], [eff("set", at("status"), "resolved")]),
        write("escalate_ticket", "rejecting", "Escalate a ticket that is not yet escalated.", {"ticket_id": STR},
              [pred("eq", at("escalated"), False)], [eff("set", at("escalated"), True)]),
        write("assign_ticket", "noop", "Set the agent assigned to a ticket.", {"ticket_id": STR, "agent_id": STR},
              [pred("exists", at())], [eff("set", at("assigned_agent_id"), "$agent_id")]),
        read("get_ticket", "Read a ticket with its status, assignee and comments.", ["ticket_id"], at())]


def service_desk(data):
    root = data / "help-desk-tickets"
    comments = {}
    for c in rows(root / "comments.csv"):
        comments.setdefault(c["ticket_id"], []).append(c)
    for v in comments.values():
        v.sort(key=lambda c: c["created_at"])
    tickets = sorted(rows(root / "tickets.csv"), key=lambda t: sha("ticket-" + t["ticket_id"]))
    slots = ["comment_resolve", "comment", "comment_resolve", "comment", "comment_resolve", "comment",
             "resolve", "resolve", "assign", "assign", "escalate", "escalate"]
    out, used = [], set()
    for op in slots:
        for t in tickets:
            tid, mine = t["ticket_id"], comments.get(t["ticket_id"], [])
            if tid in used:
                continue
            done = t["resolved_at"]
            if op == "comment_resolve":
                earlier = [c for c in mine if done and c["created_at"] < done]
                if not earlier:
                    continue
                c = earlier[-1]
            elif op == "comment":
                if not mine:
                    continue
                c = first(mine, 1, lambda c: c["comment_id"])[0]
            elif op == "resolve" and not done:
                continue
            elif op == "escalate" and t["escalated"] != "True":
                continue
            elif not t["assigned_agent_id"]:
                continue
            if op.startswith("comment"):
                when = c["created_at"]
            else:
                c, when = None, done if op == "resolve" else (t["first_response_at"] or t["created_at"])
            history = [x for x in mine if x["created_at"] < when]
            status = "resolved" if done and done < when else "in_progress"
            if op == "assign":
                status = "open"
            state = {"status": status, "priority": t["priority"], "created_at": t["created_at"],
                     "affected_service": t["affected_service"], "summary": t["summary"],
                     "assigned_agent_id": None if op == "assign" else t["assigned_agent_id"], "escalated": False,
                     "comments": [{"agent_id": x["agent_id"], "visibility": x["visibility"], "body": x["body"]}
                                  for x in history]}
            base, calls, texts, checks = ["tickets", tid], [], [], []
            if c:
                new = {"agent_id": c["agent_id"], "visibility": c["visibility"], "body": c["body"]}
                calls.append(("add_comment", {"ticket_id": tid, **new}))
                texts.append(f'Add a {c["visibility"]} comment by agent {c["agent_id"]} to ticket {tid} '
                             f'with the text "{c["body"]}"')
                texts[-1] += "" if texts[-1].endswith('."') else "."
                checks += [pred("count_eq", base + ["comments"], len(history) + 1),
                           pred("contains", base + ["comments"], new),
                           pred("eq", base + ["comments", str(len(history))], new)]
                if op == "comment_resolve" and status == "in_progress":
                    calls.append(("resolve_ticket", {"ticket_id": tid}))
                    texts.append(f"Resolve ticket {tid}.")
                    checks.append(pred("eq", base + ["status"], "resolved"))
            elif op == "resolve":
                calls, texts = [("resolve_ticket", {"ticket_id": tid})], [f"Resolve ticket {tid}."]
                checks = [pred("eq", base + ["status"], "resolved"), pred("ne", base + ["status"], "in_progress"),
                          pred("count_eq", base + ["comments"], len(history))]
            elif op == "assign":
                agent = t["assigned_agent_id"]
                calls = [("assign_ticket", {"ticket_id": tid, "agent_id": agent})]
                texts = [f"Assign ticket {tid} to agent {agent}."]
                checks = [pred("eq", base + ["assigned_agent_id"], agent), pred("ne", base + ["assigned_agent_id"]) |
                          {"value": None}, pred("eq", base + ["status"], "open")]
            else:
                calls, texts = [("escalate_ticket", {"ticket_id": tid})], [f"Escalate ticket {tid}."]
                checks = [pred("eq", base + ["escalated"], True), pred("ne", base + ["escalated"]) | {"value": False},
                          pred("eq", base + ["status"], status)]
            derived = [
                "The publisher says the dataset is a synthetic sample",
                "The source is a ticket snapshot: the status before the operation, and that the assignee was set "
                "and the ticket not escalated before it, were inferred from its timestamps and flags",
                "Assignment and escalation have no recorded time; the first response time is used",
                "The ticket description (which names people) and requester department are left out",
                "Tool names, field names, duplicate behaviour and checks"]
            out.append(case("service_desk", f"ticket-{tid}-{op}", {"tickets": {tid: state}}, desk_tools(), calls, 0,
                            texts, checks, base + ["requester_confirmed"], derived))
            used.add(tid)
            break
    return out


# ---------------------------------------------------------------- ci_pipeline

def ci_tools():
    build = {"commit_id": STR, "runner_pool": STR}
    return [
        write("trigger_build", "reapplying", "Start the first build of a commit. The server assigns the build id.",
              {**build, "pipeline_id": STR}, [pred("exists", ["commits", "$commit_id"])],
              [eff("append", ["commits", "$commit_id", "new_builds"],
                   {"pipeline_id": "$pipeline_id", "runner_pool": "$runner_pool"})]),
        write("rerun_commit", "reapplying", "Manually re-run a commit. The server assigns the build id.", build,
              [pred("exists", ["commits", "$commit_id"])],
              [eff("append", ["commits", "$commit_id", "new_builds"], {"runner_pool": "$runner_pool"})]),
        write("start_test_shard", "reapplying", "Start a test shard job in a build. The server assigns the job id.",
              {"build_id": STR, "shard_name": STR}, [pred("exists", ["builds", "$build_id"])],
              [eff("append", ["builds", "$build_id", "started_shards"], "$shard_name")]),
        write("retry_test", "reapplying", "Retry a failed test in a job. Each call is one more attempt.",
              {"job_id": STR, "test_id": STR}, [pred("exists", ["jobs", "$job_id", "tests", "$test_id"])],
              [eff("increment", ["jobs", "$job_id", "tests", "$test_id", "attempts"], 1),
               eff("append", ["jobs", "$job_id", "retry_log"], "$test_id")]),
        read("get_commit", "Read a commit and its builds.", ["commit_id"], ["commits", "$commit_id"]),
        read("get_build", "Read a build and its shards.", ["build_id"], ["builds", "$build_id"]),
        read("get_job", "Read a job, its failed tests and retries.", ["job_id"], ["jobs", "$job_id"])]


def ci_pipeline(data):
    root = data / "ci-pipeline-runs/csv"
    commits = {c["id"]: c for c in rows(root / "commits.csv")}
    builds, jobs = rows(root / "builds.csv"), rows(root / "jobs.csv")
    failures = rows(root / "test_failures.csv")
    job_by = {j["id"]: j for j in jobs}
    pools = {
        "trigger_build": [b for b in builds if b["attempt"] == "1"],
        "rerun_commit": [b for b in builds if int(b["attempt"]) > 1],
        "start_test_shard": jobs,
        "retry_test": [f for f in failures if int(f["attempts"]) > 1]}
    prefix = {"trigger_build": "build", "rerun_commit": "build", "start_test_shard": "job", "retry_test": "failure"}
    out = []
    for tool, pool in pools.items():
        for r in first(pool, PER_DOMAIN // 4, lambda r: f"{prefix[tool]}-{r['id']}"):
            derived = ["The manifest does not say whether the data are real or generated",
                       "Tool names, field names and checks; every operation is treated as applied again when repeated",
                       "Commit author names are left out"]
            if prefix[tool] == "build":
                cid = r["commit_id"]
                c = commits[cid]
                earlier = {b["id"]: {"attempt": int(b["attempt"]), "started_at": b["started_at"],
                                     "runner_pool": b["runner_pool"]}
                           for b in builds if b["commit_id"] == cid and int(b["attempt"]) < int(r["attempt"])}
                state = {"commits": {cid: {"sha": c["sha"], "message": c["message"], "pipeline_id": r["pipeline_id"],
                                           "builds": earlier, "new_builds": []}}}
                args = {"commit_id": cid, "runner_pool": r["runner_pool"]}
                if tool == "trigger_build":
                    args["pipeline_id"] = r["pipeline_id"]
                    text = (f"Trigger the first build of commit {cid} on pipeline {r['pipeline_id']} "
                            f"with runner pool {r['runner_pool']}.")
                else:
                    text = f"Re-run commit {cid} on runner pool {r['runner_pool']}."
                base = ["commits", cid]
                new = {k: v for k, v in args.items() if k != "commit_id"}
                checks = [pred("count_eq", base + ["new_builds"], 1), pred("contains", base + ["new_builds"], new),
                          pred("eq", base + ["new_builds", "0", "runner_pool"], r["runner_pool"])]
            elif tool == "start_test_shard":
                bid, name = r["build_id"], r["name"]
                earlier = [j["name"] for j in jobs if j["build_id"] == bid and j["started_at"] < r["started_at"]]
                state = {"builds": {bid: {"started_shards": earlier}}}
                args = {"build_id": bid, "shard_name": name}
                text = f"Start the test shard {name} in build {bid}."
                base = ["builds", bid, "started_shards"]
                checks = [pred("count_eq", base, len(earlier) + 1), pred("contains", base, name),
                          pred("eq", base + [str(len(earlier))], name)]
                derived.append("Shards already started are those of the build with an earlier start time")
            else:
                jid, tid = r["job_id"], r["test_id"]
                before = int(r["attempts"]) - 1
                state = {"jobs": {jid: {"build_id": job_by[jid]["build_id"], "name": job_by[jid]["name"],
                                        "tests": {tid: {"attempts": before, "status": "failed",
                                                        "error_class": r["error_class"]}}, "retry_log": []}}}
                args = {"job_id": jid, "test_id": tid}
                text = f"Retry test {tid} in job {jid} once."
                base = ["jobs", jid]
                checks = [pred("eq", base + ["tests", tid, "attempts"], before + 1),
                          pred("count_eq", base + ["retry_log"], 1), pred("contains", base + ["retry_log"], tid)]
                derived.append("The state is taken just before the last recorded attempt; the retry outcome is not modelled")
            unmet = [next(iter(state)), next(iter(next(iter(state.values())))), "release_signoff"]
            out.append(case("ci_pipeline", f"{prefix[tool]}-{r['id']}", state, ci_tools(), [(tool, args)], 0, [text],
                            checks, unmet, derived))
    return out


# ---------------------------------------------------------------- db_migration

def db_tools():
    def env(*p):
        return ["environments", "$environment", *p]

    return [
        write("record_drift_finding", "reapplying", "Record a new schema drift finding. The server assigns its id.",
              {"environment": STR, "object_type": STR, "object_name": STR, "drift_kind": STR, "version_key": STR},
              [pred("exists", env())],
              [eff("append", env("new_findings"), {"object_type": "$object_type", "object_name": "$object_name",
                                                   "drift_kind": "$drift_kind", "version_key": "$version_key"})]),
        write("apply_migration", "rejecting", "Apply a migration and record it. Fails if already recorded.",
              {"environment": STR, "version_key": STR, "checksum": STR},
              [pred("absent", env("history", "$version_key"))],
              [eff("set", env("history", "$version_key"), {"checksum": "$checksum", "result": "success"}),
               eff("increment", env("applied_count"), 1)]),
        write("resolve_drift_finding", "rejecting", "Resolve an open drift finding.",
              {"environment": STR, "finding_id": STR},
              [pred("eq", env("findings", "$finding_id", "status"), "open")],
              [eff("set", env("findings", "$finding_id", "status"), "resolved")]),
        read("get_environment", "Read an environment's migration history and drift findings.", ["environment"], env())]


def db_migration(data):
    root = data / "schema-migration-history/csv"
    history = rows(root / "schema_history.csv")
    findings = rows(root / "drift_findings.csv")
    # 해결 기록이 드물어 먼저 고르고, apply_migration 이 남은 자리를 채운다
    pools = [("resolve_drift_finding", 3, [f for f in findings if f["status"] == "resolved"],
              lambda r: f"drift-{r['id']}"),
             ("record_drift_finding", 5, [f for f in findings if f["version_key"]], lambda r: f"drift-{r['id']}"),
             ("apply_migration", PER_DOMAIN, [h for h in history if h["result"] == "success"],
              lambda r: f"run-{r['run_ref']}")]
    out, used = [], set()
    for tool, n, pool, key in pools:
        taken = 0
        for r in first([x for x in pool if key(x) not in used], len(pool), key):
            if taken == n or len(out) == PER_DOMAIN:
                break
            env = r["environment"]
            at = r["applied_at"] if tool == "apply_migration" else r["detected_at" if tool == "record_drift_finding"
                                                                     else "resolved_at"]
            done = sorted((h for h in history if h["environment"] == env and h["result"] == "success"
                           and h["applied_at"] < at), key=lambda h: int(h["installed_rank"]))
            open_ = {f["id"]: {"object_name": f["object_name"], "version_key": f["version_key"],
                               "status": "open" if not f["resolved_at"] or f["resolved_at"] >= at else "resolved"}
                     for f in findings if f["environment"] == env and f["detected_at"] < at}
            shown = dict(list(open_.items())[-3:])
            if tool == "resolve_drift_finding":
                shown[r["id"]] = open_[r["id"]]
            state = {"environments": {env: {
                "applied_count": len(done),
                "history": {h["version_key"]: {"checksum": h["checksum_at_apply"], "result": "success"}
                            for h in done[-3:]},
                "findings": shown, "new_findings": []}}}
            # 앞선 성공 기록에 같은 version 이 있는 행은 다시 적용할 수 없어 건너뛴다
            if tool == "apply_migration" and r["version_key"] in {h["version_key"] for h in done}:
                continue
            taken += 1
            used.add(key(r))
            base = ["environments", env]
            if tool == "record_drift_finding":
                new = {k: r[k] for k in ("object_type", "object_name", "drift_kind", "version_key")}
                args = {"environment": env, **new}
                text = (f"Record a drift finding in the {env} environment: {new['object_type']} "
                        f"{new['object_name']}, drift kind {new['drift_kind']}, version key {new['version_key']}.")
                checks = [pred("count_eq", base + ["new_findings"], 1), pred("contains", base + ["new_findings"], new),
                          pred("eq", base + ["new_findings", "0", "object_name"], new["object_name"])]
            elif tool == "apply_migration":
                ver, chk = r["version_key"], r["checksum_at_apply"]
                args = {"environment": env, "version_key": ver, "checksum": chk}
                text = f"Apply migration {ver} with checksum {chk} to the {env} environment."
                checks = [pred("eq", base + ["history", ver, "checksum"], chk),
                          pred("eq", base + ["history", ver, "result"], "success"),
                          pred("eq", base + ["applied_count"], len(done) + 1)]
            else:
                fid = r["id"]
                args = {"environment": env, "finding_id": fid}
                text = f"Resolve drift finding {fid} in the {env} environment."
                checks = [pred("eq", base + ["findings", fid, "status"], "resolved"),
                          pred("ne", base + ["findings", fid, "status"], "open"),
                          pred("count_eq", base + ["new_findings"], 0)]
            derived = ["The manifest does not say whether the data are real or generated",
                       "Only the last 3 earlier migrations and findings are listed; applied_count counts successful "
                       "history rows applied earlier",
                       "Tool names, field names, duplicate behaviour and checks"]
            out.append(case("db_migration", key(r), state, db_tools(), [(tool, args)], 0, [text], checks,
                            base + ["dba_signoff"], derived))
    return out


# ---------------------------------------------------------------- 실행

def manifest_of(root):
    out = {}
    for line in (root / "manifest.jsonl").read_text(encoding="utf-8").split("\n"):
        try:
            m = json.loads(line)
        except ValueError:          # 아직 쓰는 중인 줄
            continue
        if m.get("status") == "downloaded":
            out[m["slug"]] = m
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    ap.add_argument("--out", type=Path, default=REPO / "data/cases")
    args = ap.parse_args()
    infra, ops = args.archive / "b2_infra_security", args.archive / "b_software_ops"
    mi, mo = manifest_of(infra), manifest_of(ops)
    plan = [("cloud_vm", ["azure-vm-packing-2020"], mi, lambda: cloud_vm(infra / "data")),
            ("linux_admin", ["nl2bash"], mi, lambda: linux_admin(infra / "data", mi)),
            ("network_config", ["netcfg-config-json"], mi, lambda: network_config(infra / "data")),
            ("service_desk", ["help-desk-tickets-sample"], mi, lambda: service_desk(infra / "data")),
            ("ci_pipeline", ["ci-pipeline-runs"], mo, lambda: ci_pipeline(ops)),
            ("db_migration", ["schema-migration-history"], mo, lambda: db_migration(ops))]
    args.out.mkdir(parents=True, exist_ok=True)
    for domain, slugs, manifest, build in plan:
        if any(s not in manifest for s in slugs):
            print(domain, "skipped: no downloaded manifest line for", slugs)
            continue
        built = build()
        if len(built) < MIN_RECORDS:
            print(domain, "dropped: usable records", len(built))
            continue
        for c in built:
            meta = manifest[c.pop("_slug", slugs[0])]
            c["source"] = {"dataset": meta["title"], "revision": meta["revision_or_date"],
                           "license": meta["license"], **c["source"]}
            errors = cases.validate(c)
            if errors:
                raise SystemExit(f"{c['case_id']}: {errors}")
        text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in built)
        (args.out / f"{domain}.jsonl").write_text(text, encoding="utf-8")
        dups = [next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"]) for c in built]
        print(domain, len(built), {d: dups.count(d) for d in ("reapplying", "rejecting", "noop")},
              "gold calls", [len(c["subtasks"][0]["gold"]) for c in built])


if __name__ == "__main__":
    main()
