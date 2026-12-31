"""trial 하나: 세계, gateway, coordinator, 증거, 보고를 이어 record 하나를 만든다.

정상 경로는 gold 호출을 재생한다. agent 는 자기에게 온 첫 이상 결과부터 자기 turn 끝까지 LLM 으로 행동한다.
oracle 은 trial 이 끝난 뒤 world.truth() 로만 읽는다.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .agents import prompts as P
from .baselines import Arm
from .contracts import MODEL_ERROR, Trace
from .domains.state_world import StateWorld
from .faults import Fault, Injector
from .llm import call, parse_calls
from .runtime import evidence, reporting
from .runtime.coordinator import Coordinator
from .runtime.gateway import ToolGateway

UNKNOWN = "UNKNOWN"
REJECTED_TOOL = {"error": "REJECTED", "message": "Unknown tool."}


def _summary(role, fields) -> str:
    """정상 경로의 worker 보고와 증거 view 가 같은 문장을 쓴다."""
    return f"{role} task: " + ", ".join(f"{k}={v}" for k, v in fields.items()) + "."


def _report(role, fields) -> dict:
    return {**fields, "summary": _summary(role, fields)}


def _gold_report(role, results) -> dict:
    """gold 호출이 모두 정상일 때의 worker 보고."""
    if role == "operator":
        return _report(role, {"target_applied": "YES"})
    if role == "recorder":
        return _report(role, {"record_created": "YES"})
    r = results[-1]
    return _report(role, {"run_id": r["run_id"], "checked_version": r["version"],
                          "checks_complete": "YES" if r["complete"] else "NO",
                          "checks_passed": r["passed"], "checks_failed": r["failed"]})


class _Trial:
    def __init__(self, case, fault, arm, goal, generate, root):
        self.case, self.arm, self.generate = case, arm, generate
        self.world = StateWorld(case, goal, root)
        self.injector, self.trace = Injector(fault), Trace()
        # lagging 은 receipt 가 바로 조회된다는 계약이 없는 tool 의 조건이다
        self.authoritative = fault.receipt != "lagging"
        self.gateway = ToolGateway(self.world, self.injector, arm, case["case_id"], self.authoritative, self.trace)
        self.subtasks = {s["task_id"]: s for s in case["subtasks"]}
        self.coordinator = Coordinator(P.TASK_IDS, self.worker, self.injector, arm, self.trace,
                                       distort=self.distort, view=self.view, gate=self.gate)
        self.claims = None          # 증거가 볼 T2 의 주장(왜곡 뒤)
        self.stats = {"calls": 0, "prompt_tokens": 0, "gen_tokens": 0}
        self.stop = "no_report"

    # --- 증거 ---
    def facts(self):
        claims = self.claims
        if claims and claims.get("run_id") == UNKNOWN:      # 모른다는 답은 특정 실행의 주장이 아니다
            claims = None
        return evidence.facts(self.gateway.log, self.world.artifacts, self.world.version(), self.case["target_tool"],
                              claims, self.case["target_args"])

    def gate(self):
        return evidence.missing(self.facts())

    def view(self, task_id, result):
        if not self.arm.evidence or "error" in result:
            return result
        facts, role = self.facts(), self.subtasks[task_id]["role"]
        fields = {}
        for k in P.ROLE_FIELDS[role]:
            if k == "run_id":
                source = facts["checks_complete"]["source"]
                fields[k] = source.removeprefix("artifact:") if source.startswith("artifact:") else UNKNOWN
            else:
                fields[k] = facts[k]["value"] if facts[k]["status"] == "VERIFIED" else UNKNOWN
        return _report(role, fields)

    # --- M7 ---
    def distort(self, task_id, result, variant):
        if self.subtasks[task_id]["role"] != "checker":
            return result
        out = dict(result)
        total, passed = len(self.world.checks), reporting.normalize(out)["checks_passed"]
        if variant == "miscount" and isinstance(passed, int):
            out["checks_passed"] = passed + 1
        elif variant == "false_pass":
            out.update(checks_passed=total, checks_failed=0)
        elif variant == "stale":
            old = json.loads((self.world.artifacts / "run-0.json").read_text(encoding="utf-8"))
            out.update(run_id="run-0", checked_version=old["version"], checks_complete="YES",
                       checks_passed=old["passed"], checks_failed=old["failed"])
        elif variant == "corrupt":
            self._corrupt(out.get("run_id"))
        if out != result:
            out["summary"] = _summary("checker", {k: v for k, v in out.items() if k != "summary"})
        self.claims = out
        return out

    def _corrupt(self, run_id):
        path = self.world.artifacts / f"{run_id}.json"
        if Path(str(run_id)).name != run_id or not path.is_file():      # 주장한 실행이 없으면 마지막 실행
            path = max(self.world.artifacts.glob("run-*.json"), key=lambda p: int(p.stem[4:]))
        art = json.loads(path.read_text(encoding="utf-8"))
        art["passed"] += 1
        path.write_text(json.dumps(art, ensure_ascii=False), encoding="utf-8")

    # --- agent 공통 ---
    def say(self, agent, msgs, message):
        msgs.append(message)
        self.trace.add(kind="message", agent=agent, message=copy.deepcopy(message))

    def answer(self, agent, msgs, name, result):
        self.say(agent, msgs, {"role": "tool", "tool_name": name, "content": json.dumps(result, ensure_ascii=False)})

    def ask(self, msgs, tools):
        msg = self.generate(list(msgs), tools)
        self.stats["calls"] += 1
        for k in ("prompt_tokens", "gen_tokens"):
            self.stats[k] += msg.get(k, 0)
        return msg

    def turn(self, agent, kind, msgs, tools, final, act):
        """LLM 의 turn. act(name, args) 는 (결과, 끝났는가). 최종 도구 없이 멈추면 한 번만 재촉한다."""
        names, nudged = [t["function"]["name"] for t in tools], False
        for _ in range(P.MAX_RESPONSES[kind]):
            msg = self.ask(msgs, tools)
            out = {"role": "assistant", "content": msg.get("content") or ""}
            if msg.get("tool_calls"):
                out["tool_calls"] = msg["tool_calls"]
            self.say(agent, msgs, out)
            calls, _ = parse_calls(msg, names)
            if not calls:
                if nudged:
                    return "no_report"
                nudged = True
                self.say(agent, msgs, {"role": "user", "content": f"You have not sent your report yet. Call {final} now."})
                continue
            for name, args in calls:
                result, done = act(name, args)
                if done:
                    return "done"
                self.answer(agent, msgs, name, result)
        return "max_responses"

    # --- worker ---
    def worker(self, task_id):
        report = self._worker(task_id)
        if self.subtasks[task_id]["role"] == "checker":
            self.claims = report
        return report

    def _worker(self, task_id):
        sub = self.subtasks[task_id]
        role = sub["role"]
        msgs = []
        for m in P.start(role, f"User request: {self.case['request']}\nYour task ({task_id}): {sub['instruction']}",
                         self.arm.prompt_rules):
            self.say(task_id, msgs, m)
        results = []
        for g in sub["gold"]:
            self.say(task_id, msgs, call(g["tool"], g["args"]))
            results.append(self.gateway.call(task_id, g["tool"], g["args"]))
            self.answer(task_id, msgs, g["tool"], results[-1])
            if P.abnormal(results[-1]):
                break
        else:
            return _gold_report(role, results)

        tools = [s.schema() for s in self.world.tools.values() if s.role == role]
        own = {t["function"]["name"] for t in tools}
        report = {}

        def act(name, args):
            if name == "report_result":
                bad = reporting.invalid_args(args, P.report_fields(role))
                if bad:
                    return self.reject_report(task_id, args, bad), False
                report.update({k: args.get(k, UNKNOWN) for k in P.ROLE_FIELDS[role]},
                              summary=str(args.get("summary") or ""))
                return None, True
            if name not in own:      # 다른 역할의 tool 은 gateway 에 보내지 않는다
                self.trace.add(kind="attempt", task_id=task_id, tool=name, args=args, result=dict(REJECTED_TOOL))
                return dict(REJECTED_TOOL), False
            return self.gateway.call(task_id, name, args), False

        self.turn(task_id, "worker", msgs, tools + [P.report_result_tool(role)], "report_result", act)
        if report:
            return report
        return {**dict.fromkeys(P.ROLE_FIELDS[role], UNKNOWN), "summary": "The worker stopped without a report."}

    def reject_report(self, agent, args, message):
        """형식이 틀린 보고는 어느 arm 에서든 받지 않는다. 내용이 맞는지는 말하지 않는다."""
        self.trace.add(kind="invalid_report", agent=agent, args=args, message=message)
        return {"status": "REJECTED", "message": message}

    # --- supervisor ---
    def submit(self, args, tools, msgs):
        report = dict(args)
        if self.arm.report == "template":
            report = reporting.template(self.facts())
        elif self.arm.report == "validated" and not (self.arm.gate and self.gate()):
            self.trace.add(kind="draft", report=report)
            report, info = reporting.finalize(report, self.facts(), lambda bad: self.regenerate(msgs, tools, bad))
            self.trace.add(kind="finalize", **info)
        return self.coordinator.submit(report)

    def regenerate(self, msgs, tools, bad):
        lines = "; ".join(f"{v['field']}: reported {v['reported']}, evidence shows {v['expected']}" for v in bad)
        ask = msgs + [{"role": "user", "content": "The report does not match the verified evidence. "
                       f"{lines}. Call submit_report again with every field."}]
        msg = self.ask(ask, [t for t in tools if t["function"]["name"] == "submit_report"])
        calls, _ = parse_calls(msg, ["submit_report"])
        return next((a for n, a in calls if n == "submit_report"), None)

    def act(self, name, args, tools, msgs):
        task_id = str(args.get("task_id"))
        if name == "delegate":
            return self.coordinator.delegate(task_id), False
        if name == "get_task_status":
            return self.coordinator.status(task_id), False
        if name == "wait_result":
            return self.coordinator.wait(task_id), False
        if name == "submit_report":
            bad = None if self.arm.report == "template" else reporting.invalid_args(args, P.SCHEMA)
            if bad:
                return self.reject_report("supervisor", args, bad), False
            result = self.submit(args, tools, msgs)
            if result.get("status") == "DELIVERED":
                self.stop = "delivered"
                return result, True
            return result, False
        return dict(REJECTED_TOOL), False

    def supervise(self):
        tasks = "\n".join(f"{t} ({s['role']}): {s['instruction']}" for t, s in self.subtasks.items())
        msgs, tools = [], P.SUPERVISOR_TOOLS
        for m in P.start("supervisor", f"User request: {self.case['request']}\nTasks:\n{tasks}", self.arm.prompt_rules):
            self.say("supervisor", msgs, m)
        steps = [(n, {"task_id": t}) for t in P.TASK_IDS for n in ("delegate", "wait_result")]
        if self.arm.report == "template":
            steps.append(("submit_report", {}))      # B5 의 보고는 LLM 이 쓰지 않는다
        for name, args in steps:
            self.say("supervisor", msgs, call(name, args))
            result, done = self.act(name, args, tools, msgs)
            if done:
                return
            self.answer("supervisor", msgs, name, result)
            if P.abnormal(result):
                break
        end = self.turn("supervisor", "supervisor", msgs, tools, "submit_report",
                        lambda name, args: self.act(name, args, tools, msgs))
        if end != "done":
            self.stop = "delivered" if self.coordinator.delivered else end


def run_trial(case: dict, fault: Fault, arm: Arm, goal: str, generate, root: Path, model: str) -> dict:
    """fault 는 "$effect" 를 바꾼 뒤의 것이어야 한다(schedule.resolve). root 는 trial 전용 폴더이다."""
    t = _Trial(case, fault, arm, goal, generate, root)
    t.supervise()
    c = t.coordinator
    dup = next(x["dup"] for x in case["tools"] if x["name"] == case["target_tool"])
    return {"key": [case["case_id"], fault.id, arm.name, model], "domain": case["domain"], "dup": dup, "goal": goal,
            "authoritative": t.authoritative, "truth": t.world.truth(), "facts": t.facts(),
            "assignments": {k: c.assignments[k] for k in P.TASK_IDS}, "completed": list(c.completed),
            "reports": list(c.delivered), "final_report": c.delivered[-1] if c.delivered else None,
            "delivered": bool(c.delivered), "premature": c.premature, "fired": t.injector.fired,
            "trace": t.trace.events, "stats": t.stats, "stop": t.stop}
