"""scan_cases 검사. 값은 모두 지어낸 것이거나 공개 시험용 번호다."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scan_cases as sc  # noqa: E402

NAMES = {"zorvan"}


def kinds(text, key=None):
    return {k for k, _ in sc.find(text, key, NAMES)}


def test_patterns():
    assert "email" in kinds("write to nobody@example.com now")
    assert "phone" in kinds("call +44 20 7946 0000")
    assert "phone" in kinds("555-010-0199")
    assert "iban" in kinds("GB82 WEST 1234 5698 7654 32")
    assert "card" in kinds("4111 1111 1111 1111")
    assert "street_address" in kinds("12 Example Street")
    assert "national_id" in kinds("000-12-3456")
    assert "person_name" in kinds("ticket from Zorvan Quillfeather today")
    assert "user_id_name" in kinds("zorvan_quillfeather_1234")
    assert "user_id_name" in kinds("zorvan_quillfeather-001")
    assert "name_key" in kinds("Quillfeather", "customer_name")


def test_non_personal_values():
    for text, key in [("2024-01-05 01:47:50", None), ("user_7557", "user"), ("ACC-b684ceae", None),
                      ("4111 1111 1111 1112", None), ("10.196.0.7/32", None), ("17", "agent_id"),
                      ("create_record", None)]:
        assert kinds(text, key) == set(), (text, key)


def test_scan_masks_values_and_keys(tmp_path, capsys):
    case = {"case_id": "c1", "initial_state": {"Zorvan": {"email": "nobody@example.com"}}}
    (tmp_path / "d.jsonl").write_text(json.dumps(case) + "\n", encoding="utf-8")
    names = tmp_path / "names.txt"
    names.write_text("Zorvan\n", encoding="utf-8")
    sc.main(["--cases", str(tmp_path), "--names", str(names)])
    out = capsys.readouterr().out
    assert "## d: 2" in out and "n***(18)" in out and "Z***(6)" in out
    assert "Zorvan" not in out and "nobody@" not in out
