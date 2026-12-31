"""평가 전용 원장. 실제로 일어난 효과를 적는다. agent, 실행기, 보고 모듈은 이 모듈을 import 하지 않는다."""
from __future__ import annotations

import copy


class Ledger:
    def __init__(self):
        self.entries = []

    def add(self, tool, args, version, changed=True, residue=False):
        """changed: 상태가 바뀌었는가. residue: 복구하지 않은 부분 실행의 흔적이 함께 반영되었는가."""
        self.entries.append({"tool": tool, "args": copy.deepcopy(args), "version": version,
                             "changed": changed, "residue": residue})
