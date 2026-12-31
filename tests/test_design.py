"""비교 설계의 규칙: 등록 비교는 한 요소만 바꾸고, 예산 안에서 끝나야 한다."""
import ast
from pathlib import Path

from mea import baselines as b
from mea import design as d

SRC = Path(__file__).resolve().parents[1] / "src" / "mea"


def test_registered_contrasts_change_exactly_one_switch():
    for c in d.CONTRASTS:
        assert len(b.differs(c.base, c.treat)) == 1, (c.id, b.differs(c.base, c.treat))


def test_arm_names_and_configurations_are_unique():
    assert len(b.BY_NAME) == len(b.ALL) == len({tuple(a.switches.items()) for a in b.ALL})


def test_executor_ladder_adds_up_to_b3():
    assert b.differs(b.B2, b.B3) == {"op_key", "auto_retry", "receipt"}
    assert b.differs(b.B2, b.X_KEY) | b.differs(b.X_KEY, b.X_KR) | b.differs(b.X_KR, b.B3) == b.differs(b.B2, b.B3)


def test_plan_budget_table_matches_the_code():
    plan = (SRC.parents[1] / "docs/PLAN.md").read_text()
    for n, t, c, h, k in d.budget():
        assert f"| {n} | {t:,} | {c:.1f} | {h:.2f}h | {k} |" in plan
    for c in d.CONTRASTS:
        assert f"| {c.id} | {c.rq} | {c.base.name} → {c.treat.name} |" in plan


def test_only_backends_and_evaluation_may_import_the_oracle():
    """oracle.py 를 만들기 전부터 지키는 규칙이다. 허용 목록을 늘릴 때는 PLAN 2장과 함께 고친다."""
    allowed = {"oracle.py", "metrics.py"}
    for p in SRC.rglob("*.py"):
        if p.name in allowed or p.name.startswith("eval_") or p.parent.name == "domains":
            continue
        for n in ast.walk(ast.parse(p.read_text())):
            names = [a.name for a in n.names] if isinstance(n, (ast.Import, ast.ImportFrom)) else []
            names += [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            assert not any("oracle" in x.split(".") for x in names), p
