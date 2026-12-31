#!/usr/bin/env python3
"""data/cases/*.jsonl 의 모든 문자열(키와 값)에서 개인정보로 보이는 것을 찾는다.

    python3 -I scripts/scan_cases.py [--cases DIR] [--names FILE]

출력: 도메인별 kind, case_id, JSON 경로, 가린 값(첫 글자 + 길이). 원문은 출력하지 않는다.
휴리스틱이므로 결과는 사람이 확인해야 하고, 없다는 것이 개인정보가 없다는 증명은 아니다.
이름 목록은 코드에 두지 않고 시스템 파일(/usr/share/dict/propernames)을 읽는다.
"""
import argparse
import functools
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NAMES = Path("/usr/share/dict/propernames")
WORDS = Path("/usr/share/dict/words")   # 소문자 표제어만: first_word 꼴의 필드명을 거르는 데 쓴다

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
CARD = re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w.-])")
PHONE = re.compile(
    r"(?<![\w.-])(?:\+\d{1,3}[ .-]?(?:\(?\d{1,4}\)?[ .-]?){2,4}\d{2,4}"
    r"|\(\d{3}\)[ .-]?\d{3}[ .-]?\d{4}"
    r"|\d{3}[.-]\d{3}[.-]\d{4}"
    r"|0\d{1,4}[ -]\d{3,4}[ -]\d{3,4}"
    r"|0\d{9,10})(?![\w.-])")
STREET = re.compile(
    r"\b\d{1,5}[A-Za-z]?,? (?:[A-Z][\w'.-]* ){1,4}"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Boulevard|Blvd|Court|Ct|Way|Place|Terrace)\b"
    r"|\b[A-Z][a-z]+(?:straat|laan|weg|straße|strasse) \d{1,4}\b")
NATIONAL_ID = re.compile(
    r"(?<![\w-])(?:\d{3}-\d{2}-\d{4}|\d{6}-[1-4]\d{6}|[A-CEGHJ-PR-TW-Z]{2} ?\d{2} ?\d{2} ?\d{2} ?[A-D])(?![\w-])")
WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
NAME_KEY = re.compile(
    r"(?:^|_)(?:name|names|employee|customer|assignee|owner|author|applicant|sender|recipient|"
    r"attendee|participant|patient|agent|contact|manager|requester|requestor|assigned_to|user|username)(?:_|$)",
    re.I)
ID_KEY = re.compile(r"(?:^|_)(?:id|ids|no|number|ref|reference)$", re.I)


def luhn(digits):
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def iban_ok(text):
    s = text.replace(" ", "")
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def load_names(path=NAMES):
    return {w.strip().lower() for w in Path(path).read_text(encoding="utf-8").split() if w.strip()}


@functools.lru_cache(maxsize=None)
def common_words():
    if not WORDS.exists():
        return frozenset()
    extra = {"id", "ids", "lines", "created", "updated", "items"}
    return frozenset(w for w in WORDS.read_text(encoding="utf-8").split() if w.islower()) | extra


def find(text, key, names):
    """(kind, 찾은 문자열) 목록. key 는 이 문자열을 담은 가장 가까운 객체 키."""
    hits = [("email", m) for m in EMAIL.findall(text)]
    rest = EMAIL.sub(" ", text)
    hits += [("iban", m.group()) for m in IBAN.finditer(rest) if iban_ok(m.group())]
    for m in CARD.finditer(rest):
        digits = re.sub(r"\D", "", m.group())
        if digits[0] in "23456" and len(set(digits)) > 1 and luhn(digits):
            hits.append(("card", m.group()))
    hits += [("phone", m.group()) for m in PHONE.finditer(rest)]
    hits += [("street_address", m.group()) for m in STREET.finditer(rest)]
    hits += [("national_id", m.group()) for m in NATIONAL_ID.finditer(rest)]

    # 사람 이름: 이름 목록의 단어 + 뒤따르는 대문자 단어(성)
    words = list(WORD.finditer(rest))
    for a, b in zip(words, words[1:]):
        if (a.group()[0].isupper() and b.group()[0].isupper() and rest[a.end():b.start()] == " "
                and a.group().lower() in names):
            hits.append(("person_name", rest[a.start():b.end()]))
    # 이름 목록의 단어가 들어간 id: first_last_1234, first.last, first_last(뒤 단어가 일반 낱말이면 필드명으로 본다)
    for m in re.finditer(r"(?<![A-Za-z0-9_.])([a-z]{2,})([_.])([a-z]{2,})(_\d+|\d*)(?![A-Za-z0-9_])", rest):
        first, sep, second, number = m.groups()
        if first in names and (number or sep == "." or second not in common_words()):
            hits.append(("user_id_name", m.group()))
    # 이름을 담는 키의 값. 공백 없는 코드(숫자 포함)는 뺀다
    if key and NAME_KEY.search(key) and not ID_KEY.search(key) and not text.startswith("$"):
        value = text.strip()
        if re.search(r"[A-Za-z]{2}", value) and not (" " not in value and re.search(r"\d", value)):
            hits.append(("name_key", value))
    return hits


def mask(value):
    return f"{value[0]}***({len(value)})"


def walk(node, names, path="$", key=None):
    """(kind, JSON 경로, 원문) 을 만든다. 걸린 키는 경로에서도 가린다."""
    if isinstance(node, dict):
        for k, v in node.items():
            key_hits = find(k, None, names)
            # 객체의 키가 이름 목록의 단어 하나인 경우(이름으로 색인한 객체)
            if k[:1].isupper() and k.lower() in names:
                key_hits.append(("first_name_key", k))
            shown = mask(k) if key_hits else k
            sub = f"{path}.{shown}"
            for kind, value in key_hits:
                yield kind, sub + " (key)", value
            # tools[].name 은 도구 이름이다
            yield from walk(v, names, sub, None if k == "name" and re.search(r"\.tools\[\d+\]$", path) else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, names, f"{path}[{i}]", key)
    elif isinstance(node, str):
        for kind, value in find(node, key, names):
            yield kind, path, value


def scan(cases_dir, names):
    """도메인 -> [(kind, case_id, path, masked)]"""
    out = {}
    for f in sorted(Path(cases_dir).glob("*.jsonl")):
        rows = out[f.stem] = []
        for line in f.read_text(encoding="utf-8").split("\n"):
            if line.strip():
                case = json.loads(line)
                rows += [(kind, case.get("case_id"), path, mask(value))
                         for kind, path, value in walk(case, names)]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=Path, default=REPO / "data/cases")
    ap.add_argument("--names", type=Path, default=NAMES)
    args = ap.parse_args(argv)
    result = scan(args.cases, load_names(args.names))
    if not result:
        sys.exit(f"no *.jsonl in {args.cases}")
    for domain, rows in result.items():
        print(f"## {domain}: {len(rows)}")
        for row in rows:
            print("\t".join(map(str, row)))


if __name__ == "__main__":
    main()
