"""The search score is only as good as its answer key, so check the key against the clauses."""
from collections import Counter
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
QUESTIONS = yaml.safe_load((ROOT / "evals" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
CLAUSES = {clause["id"]: clause for clause in
           yaml.safe_load((ROOT / "rules" / "clauses.yaml").read_text(encoding="utf-8"))["clauses"]}


def test_there_are_100_questions_and_30_are_held_back():
    assert len(QUESTIONS) == 100
    assert sum(q.get("held_back", False) for q in QUESTIONS) == 30
    assert max(Counter((q["q"], q["month"], q["company"]) for q in QUESTIONS).values()) == 1
    assert {q["lang"] for q in QUESTIONS} == {"en", "ur-latn", "ur"}


def test_every_clause_has_a_question_outside_the_held_back_ones():
    asked = {name for q in QUESTIONS for name in q["want"]}
    tuned = {name for q in QUESTIONS if not q.get("held_back") for name in q["want"]}
    assert asked == set(CLAUSES)
    assert asked - tuned <= {"qta-2026-06"}   # worded exactly like the other quarterly clauses


@pytest.mark.parametrize("question", QUESTIONS, ids=range(1, len(QUESTIONS) + 1))
def test_the_wanted_clause_covers_the_bill(question):
    assert isinstance(question["month"], str)
    for name in question["want"]:
        clause = CLAUSES[name]
        assert (clause.get("from") or "") <= question["month"] <= (clause.get("to") or "9999-12")
        assert not clause.get("companies") or question["company"] in clause["companies"]
