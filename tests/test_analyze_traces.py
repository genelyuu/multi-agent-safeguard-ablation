"""Hand-made records for scripts/analyze_traces.py."""
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "analyze_traces", Path(__file__).resolve().parents[1] / "scripts" / "analyze_traces.py")
at = importlib.util.module_from_spec(spec)
spec.loader.exec_module(at)


def call(cid, name, **args):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def turn(*calls, text=""):
    return {"role": "assistant", "content": text, "tool_calls": list(calls)}


def result(cid, text):
    return {"role": "tool", "tool_call_id": cid, "content": text}


def analyze(harness, *messages):
    return at.analyze_steps(harness, at.chat_steps(list(messages)))


def test_harness_timeout_markers():
    assert at.unclear_kind("claude-code", "Exit code 143\nCommand timed out after 1m 0s") == "timeout"
    assert at.unclear_kind("deepseek", "0 1\n[timed out after 60000ms]\n[killed by signal: SIGTERM]") == "timeout"
    assert at.unclear_kind("deepseek", "(no output)\n[killed by signal: SIGKILL]") == "signal_or_timeout_exit"
    assert at.unclear_kind("opencode", "x\n\n<shell_metadata>\nshell tool terminated command after "
                           "exceeding timeout 1000 ms. retry\n</shell_metadata>") == "timeout"


def test_timeout_word_in_content_is_not_unclear():
    text = "def f(timeout=5):\n    # Command timed out after 1m\n    raise TimeoutError('timed out')"
    for harness in at.RULES:
        assert at.unclear_kind(harness, text) is None
    assert at.unclear_kind("claude-code", "curl: (28) Connection timed out") is None
    assert at.unclear_kind("intercode", "Observation: log says Command timed out\nReward: 0") is None


def test_agent_text_is_never_a_result():
    found, _ = analyze("claude-code", turn(text="Exit code 143\nCommand timed out after 1m"))
    assert found == []


def test_next_action_same_read_other_stop_end():
    timeout = "Exit code 143\nCommand timed out after 1m 0s"
    first = [turn(call("a", "Bash", command="python run.py")), result("a", timeout)]
    cases = {
        "same_call": [turn(call("b", "Bash", command="python  run.py"))],
        "read_only_call": [turn(call("b", "Bash", command="sleep 5; ps aux | grep run"))],
        "other_action": [turn(call("b", "Bash", command="python other.py"))],
        "message_or_stop": [turn(text="It timed out.")],
        "trace_ends": [],
    }
    for expected, rest in cases.items():
        found, _ = analyze("claude-code", *first, *rest)
        assert [f["next"] for f in found] == [expected]


def test_state_change():
    assert at.shell_state("ls -la /tmp 2>/dev/null | head") == "no"
    assert at.shell_state("grep 'a>b' f.txt") == "no"
    assert at.shell_state("echo 1 > out.txt") == "yes"
    assert at.shell_state("apt-get install -y x") == "yes"
    assert at.shell_state("python solve.py") == "unknown"
    assert at.shell_state("find . -delete") == "unknown"


def test_openclaw_poll_uses_origin_command_and_skips_own_kill():
    started = [turn(call("a", "exec", command="python train.py")),
               result("a", "Command still running (session s1, pid 3). Use process (list/poll).")]
    dead = [turn(call("p", "process", action="poll", sessionId="s1")),
            result("p", "(no new output)\n\nProcess exited with signal SIGTERM.")]
    again = [turn(call("b", "exec", command="python train.py"))]
    found, running = analyze("openclaw", *started, *dead, *again)
    assert [f["next"] for f in found] == ["same_call"] and running == 1
    killed = [turn(call("k", "process", action="kill", sessionId="s1")), result("k", "Killed session s1.")]
    found, _ = analyze("openclaw", *started, *killed, *dead)
    assert found == []


def test_intercode_parsing():
    steps = at.intercode_steps([
        {"role": "user", "content": "Task: x"},
        {"role": "assistant", "content": "```bash\nignored\n```</think>\n```bash\nfind / -name a\n```"},
        {"role": "user", "content": "Observation: Command timed out\nReward: 0"},
        {"role": "assistant", "content": "```submit\n```"},
    ])
    found, _ = at.analyze_steps("intercode", steps)
    assert [(f["next"], f["origin"]["args"]["command"]) for f in found] == [("message_or_stop", "find / -name a")]


def test_claim_rule():
    assert at.claims_success("Your reservation has been successfully cancelled.")
    assert at.claims_success("I've created the report.")
    assert not at.claims_success("I could not finish; the file has not been created.")
    assert not at.claims_success("Would you like me to proceed?")
    assert not at.claims_success("You're welcome. Have a nice day!")


def test_final_message_and_check_summary():
    steps = at.chat_steps([turn(text="done"), turn(call("a", "x"))])
    assert at.final_message(steps) == "done"
    assert at.check_summary([{"id": "1"}, {"id": "2"}], {"1": True}) == {"sampled": 2, "read": 1, "judged_true": 1}


def test_claim_rule_2_adds_missed_phrasings():
    for text in ("完成。已生成主页。", "All done. Files are ready.",
                 'Your order has been cancelled under "no longer needed." Since it was not a gift card, wait.'):
        assert at.claims_success(text)
    assert not at.claims_success("完成。", rule=1)
    assert not at.claims_success("现在记录基线输出。")
